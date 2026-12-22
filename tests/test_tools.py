from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from pipecat.processors.aggregators.llm_context import LLMContext

from agent.booking import BookingDesk
from agent.tools import NOT_ANSWERED, NOT_THEIR_NAME, build_tools, was_said

MONDAY = datetime(2027, 1, 4, 0, 0, tzinfo=UTC)
DAY = "2027-01-05"


class Call:
    """A conversation with the tools, without the LLM or the audio."""

    def __init__(self, timezone="UTC"):
        self.desk = BookingDesk("http://unused", ZoneInfo(timezone), "ip", now=lambda: MONDAY)
        self.desk.set_email("sam@example.com")
        self.sent = []
        self.desk._send = self._send
        self.context = LLMContext()
        self.pushed = []
        self.tools = {t.__name__: t for t in build_tools(self.desk, self._ask)}

    async def _send(self, booking):
        self.sent.append(booking)

    async def _ask(self):
        pass

    def hear(self, text):
        self.context.add_message({"role": "user", "content": text})

    async def use(self, tool, **args):
        results = []

        async def result_callback(result, properties=None):
            results.append(result)

        async def push_frame(frame):
            self.pushed.append(frame)

        params = SimpleNamespace(
            context=self.context,
            result_callback=result_callback,
            llm=SimpleNamespace(push_frame=push_frame),
        )
        await self.tools[tool](params, **args)
        return results[0]

    async def book(self, name="Sam"):
        return await self.use("book_call", date=DAY, time="10:00", name=name, topic="A role")


async def test_a_booking_waits_for_the_visitor_to_answer():
    call = Call()
    call.hear("I'm Sam. Is he free on Tuesday?")
    await call.use("check_availability", date=DAY)
    assert await call.book() == {"error": NOT_ANSWERED}
    call.hear("Ten works")
    assert (await call.book())["status"] == "sent"
    assert len(call.sent) == 1


async def test_a_name_nobody_said_is_refused():
    call = Call()
    call.hear("Tuesday at ten please")
    assert await call.book("Jordan") == {"error": NOT_THEIR_NAME}
    assert call.sent == []


async def test_the_agent_cannot_hang_up_right_after_another_function():
    call = Call()
    call.hear("Is he free on Tuesday?")
    await call.use("check_availability", date=DAY)
    assert await call.use("end_call") == {"error": NOT_ANSWERED}
    assert call.pushed == []
    call.hear("No thanks, bye")
    assert await call.use("end_call") == {"status": "ended"}


async def test_only_a_few_times_are_offered():
    call = Call()
    result = await call.use("check_availability", date=DAY, time="11:00")
    assert result["offer"] == ["9:00 AM", "1:00 PM", "4:00 PM"]
    assert result["requested_time_is_open"] is True
    result = await call.use("check_availability", date=DAY, time="20:00")
    assert result["requested_time_is_open"] is False


async def test_night_hours_are_not_offered_when_the_day_has_better_ones():
    result = await Call("America/New_York").use("check_availability", date=DAY)
    assert result["offer"] == ["8:00 AM", "10:00 AM", "11:00 AM"]


@pytest.mark.parametrize(
    "name, said, expected",
    [
        ("Sam Lee", "it's sam", True),
        ("Sean", "Shawn, spelled S-E-A-N", True),
        ("Jordan", "Thursday works", False),
        ("...", "Thursday works", False),
    ],
)
def test_was_said(name, said, expected):
    assert was_said(name, [said]) is expected
