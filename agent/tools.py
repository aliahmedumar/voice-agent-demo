"""The functions the LLM can call. Pipecat reads their schema from the docstrings."""

from pipecat.frames.frames import EndWorkerFrame, FunctionCallResultProperties, TTSSpeakFrame
from pipecat.services.llm_service import FunctionCallParams

from agent.calendar import BookingError, Calendar, speak_time
from agent.prompt import FAREWELL

MAX_TIMES = 6


def build_tools(calendar: Calendar) -> list:
    async def check_availability(params: FunctionCallParams, service: str, date: str):
        """Look up the open appointment times on one day.

        Args:
            service: One of tune_up, brakes, flat_tire.
            date: The day, as YYYY-MM-DD.
        """
        try:
            times = calendar.open_times(service, date)
        except BookingError as error:
            await params.result_callback({"error": str(error)})
            return
        await params.result_callback(
            {"date": date, "open_times": [speak_time(t) for t in _spread(times)]}
        )

    async def book_appointment(
        params: FunctionCallParams, service: str, date: str, time: str, name: str
    ):
        """Book an appointment, or move the one made earlier in this call.

        Args:
            service: One of tune_up, brakes, flat_tire.
            date: The day, as YYYY-MM-DD.
            time: The start time in 24-hour form, as HH:MM.
            name: The caller's name.
        """
        try:
            booking = calendar.book(service, date, time, name)
        except BookingError as error:
            await params.result_callback({"error": str(error)})
            return
        await params.result_callback({"status": "booked", **booking.as_dict()})

    async def cancel_appointment(params: FunctionCallParams):
        """Cancel the appointment made earlier in this call."""
        try:
            booking = calendar.cancel()
        except BookingError as error:
            await params.result_callback({"error": str(error)})
            return
        await params.result_callback({"status": "cancelled", **booking.as_dict()})

    async def end_call(params: FunctionCallParams):
        """Say goodbye and hang up. Use it when the caller is finished."""
        await params.result_callback(
            {"status": "ended"}, properties=FunctionCallResultProperties(run_llm=False)
        )
        await params.llm.push_frame(TTSSpeakFrame(FAREWELL))
        await params.llm.push_frame(EndWorkerFrame(reason="caller_finished"))

    return [check_availability, book_appointment, cancel_appointment, end_call]


def _spread(times: list) -> list:
    """At most MAX_TIMES, spread across the day so mornings and afternoons both show."""
    if len(times) <= MAX_TIMES:
        return times
    step = (len(times) - 1) / (MAX_TIMES - 1)
    return [times[round(i * step)] for i in range(MAX_TIMES)]
