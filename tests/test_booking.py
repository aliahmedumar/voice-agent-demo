from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web

from agent.booking import BookingDesk, BookingError
from agent.prompt import system_prompt

MONDAY = datetime(2027, 1, 4, 0, 0, tzinfo=UTC)
DETAILS = {"name": "Sam", "topic": "A voice AI role"}


def desk_in(timezone: str, url: str = "http://unused") -> BookingDesk:
    return BookingDesk(url, ZoneInfo(timezone), "203.0.113.7", now=lambda: MONDAY)


@pytest.fixture
async def endpoint():
    """Stands in for the booking endpoint on aliahmed.work."""
    received = []
    state = {"status": 200, "received": received}

    async def book(request):
        received.append(await request.json() | {"from": request.headers.get("X-Forwarded-For")})
        return web.json_response({"ok": True}, status=state["status"])

    app = web.Application()
    app.router.add_post("/api/book", book)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    state["url"] = f"http://127.0.0.1:{port}/api/book"
    yield state
    await runner.cleanup()


@pytest.mark.parametrize(
    "timezone, hours",
    [
        ("Europe/London", [9, 10, 11, 12, 13, 14, 15, 16]),
        ("America/New_York", [4, 5, 6, 7, 8, 9, 10, 11]),
        ("Asia/Karachi", [14, 15, 16, 17, 18, 19, 20, 21]),
        # Auckland's Wednesday covers the end of UTC Tuesday and the start of UTC Wednesday.
        ("Pacific/Auckland", [0, 1, 2, 3, 4, 5, 22, 23]),
    ],
)
def test_times_are_shown_in_the_visitors_time_zone(timezone, hours):
    times = desk_in(timezone).open_times("2027-01-06")
    assert [t.hour for t in times] == hours
    assert all(t.date().isoformat() == "2027-01-06" for t in times)


def test_weekends_and_short_notice_are_closed():
    desk = desk_in("UTC")
    assert desk.open_times("2027-01-09") == []
    # It is midnight on Monday, so twelve hours' notice leaves the afternoon.
    assert [t.hour for t in desk.open_times("2027-01-04")] == [12, 13, 14, 15, 16]


@pytest.mark.parametrize("day", ["2027-01-01", "2027-03-01", "tomorrow"])
def test_bad_dates_are_refused(day):
    with pytest.raises(BookingError):
        desk_in("UTC").open_times(day)


@pytest.mark.parametrize("email", ["", "sam", "sam at x.com", "a@b", "a@b.co\nBcc: c@d.co"])
def test_bad_emails_are_refused(email):
    desk = desk_in("UTC")
    assert not desk.set_email(email)
    assert desk.email is None


async def test_a_booking_reaches_the_website(endpoint):
    desk = desk_in("Europe/London", endpoint["url"])
    assert desk.set_email(" sam@example.com ")
    start = desk.open_times("2027-01-05")[0]
    await desk.book("2027-01-05", start.strftime("%H:%M"), **DETAILS)
    [sent] = endpoint["received"]
    assert sent["email"] == "sam@example.com"
    assert datetime.fromisoformat(sent["slot"]) == start
    assert sent["from"] == "203.0.113.7"
    assert "Europe/London" in sent["slot_label"]
    assert "A voice AI role" in sent["message"]


async def test_nothing_is_sent_without_an_email_or_for_a_closed_time(endpoint):
    desk = desk_in("UTC", endpoint["url"])
    free = desk.open_times("2027-01-05")[0].strftime("%H:%M")
    with pytest.raises(BookingError, match="email is missing"):
        await desk.book("2027-01-05", free, **DETAILS)
    desk.set_email("sam@example.com")
    with pytest.raises(BookingError, match="not open"):
        await desk.book("2027-01-05", time(12, 15).isoformat("minutes"), **DETAILS)
    assert endpoint["received"] == []


async def test_a_failed_request_is_not_reported_as_booked(endpoint):
    endpoint["status"] = 502
    desk = desk_in("UTC", endpoint["url"])
    desk.set_email("sam@example.com")
    free = desk.open_times("2027-01-05")[0].strftime("%H:%M")
    with pytest.raises(BookingError, match="could not be sent"):
        await desk.book("2027-01-05", free, **DETAILS)
    assert desk.booking is None


async def test_moving_a_booking_says_what_it_replaces(endpoint):
    desk = desk_in("UTC", endpoint["url"])
    desk.set_email("sam@example.com")
    first, second, third = (t.strftime("%H:%M") for t in desk.open_times("2027-01-05")[:3])
    await desk.book("2027-01-05", first, **DETAILS)
    await desk.book("2027-01-05", second, **DETAILS)
    assert "Replaces the request" in endpoint["received"][1]["message"]
    with pytest.raises(BookingError, match="Only two"):
        await desk.book("2027-01-05", third, **DETAILS)


def test_the_prompt_never_contains_the_email():
    desk = desk_in("Asia/Karachi")
    desk.set_email("sam@example.com")
    assert "sam@example.com" not in system_prompt(desk)
