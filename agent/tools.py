"""The functions the LLM can call. Pipecat reads their schema from the docstrings."""

from collections.abc import Awaitable, Callable

from pipecat.frames.frames import EndWorkerFrame, FunctionCallResultProperties, TTSSpeakFrame
from pipecat.services.llm_service import FunctionCallParams

from agent.booking import CALL_MINUTES, BookingDesk, BookingError, speak_date, speak_time
from agent.prompt import FAREWELL


def build_tools(desk: BookingDesk, ask_for_email: Callable[[], Awaitable[None]]) -> list:
    async def check_availability(params: FunctionCallParams, date: str):
        """Look up the open call times with Ali on one day.

        Args:
            date: The day, as YYYY-MM-DD.
        """
        try:
            times = desk.open_times(date)
        except BookingError as error:
            await params.result_callback({"error": str(error)})
            return
        # Worded for speech, or the model reads out "2027-01-05".
        day = speak_date(times[0].date()) if times else date
        await params.result_callback({"day": day, "open_times": [speak_time(t) for t in times]})

    async def book_call(params: FunctionCallParams, date: str, time: str, name: str, topic: str):
        """Send Ali a request for a call, or replace the one sent earlier.

        Args:
            date: The day, as YYYY-MM-DD.
            time: The start time in 24-hour form, as HH:MM.
            name: The visitor's name.
            topic: What the call is about, in one sentence.
        """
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
        await params.result_callback(
            {"status": "ended"}, properties=FunctionCallResultProperties(run_llm=False)
        )
        await params.llm.push_frame(TTSSpeakFrame(FAREWELL))
        await params.llm.push_frame(EndWorkerFrame(reason="visitor_finished"))

    return [check_availability, book_call, end_call]
