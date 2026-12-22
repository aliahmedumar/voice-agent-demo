"""The functions the LLM can call. Pipecat reads their schema from the docstrings.

The prompt asks the model to wait for the visitor, but models do not always
listen, so booking and hanging up are also checked here.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime

from pipecat.frames.frames import EndWorkerFrame, FunctionCallResultProperties, TTSSpeakFrame
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.llm_service import FunctionCallParams

from agent.booking import CALL_MINUTES, BookingDesk, BookingError, speak_date, speak_time
from agent.prompt import FAREWELL

NOT_ANSWERED = "The visitor has not answered yet. Ask, then wait for their reply."
NOT_THEIR_NAME = "The visitor has not said that name. Ask for their name."


def visitor_messages(context: LLMContext) -> list[str]:
    return [
        str(m.get("content"))
        for m in context.get_messages()
        if isinstance(m, dict) and m.get("role") == "user"
    ]


def was_said(name: str, messages: list[str]) -> bool:
    """Whether any part of the name was said, or spelled out letter by letter."""
    said = _letters(" ".join(messages))
    return any(_letters(part) in said for part in name.split() if _letters(part))


def _letters(text: str) -> str:
    return "".join(c for c in text.casefold() if c.isalnum())


def suggest(times: list[datetime]) -> list[datetime]:
    """Three times spread over the day, in waking hours where possible."""
    pool = [t for t in times if 8 <= t.hour <= 20] or times
    if len(pool) <= 3:
        return pool
    return [pool[0], pool[len(pool) // 2], pool[-1]]


def build_tools(desk: BookingDesk, ask_for_email: Callable[[], Awaitable[None]]) -> list:
    messages_at_last_call = 0

    def visitor_spoke(params: FunctionCallParams) -> bool:
        """Whether the visitor has said anything since the last function call."""
        nonlocal messages_at_last_call
        before, messages_at_last_call = (
            messages_at_last_call,
            len(visitor_messages(params.context)),
        )
        return messages_at_last_call > before

    async def check_availability(params: FunctionCallParams, date: str, time: str | None = None):
        """Look up open call times with Ali on one day. Returns a few to offer.

        Args:
            date: The day, as YYYY-MM-DD.
            time: A start time the visitor asked for, in 24-hour form, as HH:MM.
        """
        visitor_spoke(params)
        try:
            times = desk.open_times(date)
        except BookingError as error:
            await params.result_callback({"error": str(error)})
            return
        # Worded for speech, or the model reads out "2027-01-05".
        day = speak_date(times[0].date()) if times else date
        result = {"day": day, "offer": [speak_time(t) for t in suggest(times)]}
        if time:
            result["requested_time_is_open"] = time in [t.strftime("%H:%M") for t in times]
        await params.result_callback(result)

    async def book_call(params: FunctionCallParams, date: str, time: str, name: str, topic: str):
        """Send Ali a request for a call, or replace the one sent earlier.

        Args:
            date: The day, as YYYY-MM-DD.
            time: The start time in 24-hour form, as HH:MM.
            name: The visitor's name.
            topic: What the call is about, in one sentence.
        """
        if not visitor_spoke(params):
            await params.result_callback({"error": NOT_ANSWERED})
            return
        if not was_said(name, visitor_messages(params.context)):
            await params.result_callback({"error": NOT_THEIR_NAME})
            return
        try:
            booking = await desk.book(date, time, name, topic)
        except BookingError as error:
            if not desk.email:
                await ask_for_email()
            await params.result_callback({"error": str(error)})
            return
        await params.result_callback(
            {
                "status": "sent",
                "date": speak_date(booking.starts_at.date()),
                "time": speak_time(booking.starts_at),
                "minutes": CALL_MINUTES,
                "name": booking.name,
                "topic": booking.topic,
            }
        )

    async def end_call(params: FunctionCallParams):
        """Say goodbye and hang up. Use it when the visitor is finished."""
        if not visitor_spoke(params):
            await params.result_callback({"error": NOT_ANSWERED})
            return
        await params.result_callback(
            {"status": "ended"}, properties=FunctionCallResultProperties(run_llm=False)
        )
        await params.llm.push_frame(TTSSpeakFrame(FAREWELL))
        await params.llm.push_frame(EndWorkerFrame(reason="visitor_finished"))

    return [check_availability, book_call, end_call]
