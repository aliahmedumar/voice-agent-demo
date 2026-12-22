from datetime import datetime, time, timedelta

import pytest

from agent.calendar import SERVICES, BookingError, Calendar

MONDAY = datetime(2027, 1, 4, 8, 0)


@pytest.fixture
def calendar():
    return Calendar("America/New_York", now=lambda: MONDAY)


def test_open_times_fit_inside_opening_hours(calendar):
    for service, (_, minutes) in SERVICES.items():
        for day in ("2027-01-04", "2027-01-05", "2027-01-09"):
            for start in calendar.open_times(service, day):
                assert start.time() >= time(9)
                assert start + timedelta(minutes=minutes) <= datetime.combine(start, time(17))


def test_an_hour_long_service_needs_two_free_half_hours(calendar):
    half_hours = calendar.open_times("brakes", "2027-01-05")
    for start in calendar.open_times("tune_up", "2027-01-05"):
        assert start in half_hours
        assert start + timedelta(minutes=30) in half_hours


def test_availability_is_the_same_on_every_call(calendar):
    other = Calendar("America/New_York", now=lambda: MONDAY)
    assert calendar.open_times("brakes", "2027-01-06") == other.open_times("brakes", "2027-01-06")


def test_times_already_gone_today_are_not_offered():
    afternoon = Calendar("America/New_York", now=lambda: MONDAY.replace(hour=13))
    assert all(t.hour >= 13 for t in afternoon.open_times("brakes", "2027-01-04"))


def test_booking_and_moving_keeps_one_booking(calendar):
    first, second = calendar.open_times("brakes", "2027-01-05")[:2]
    calendar.book("brakes", "2027-01-05", first.strftime("%H:%M"), " Sam  Lee ")
    assert calendar.booking.name == "Sam Lee"
    calendar.book("brakes", "2027-01-05", second.strftime("%H:%M"), "Sam Lee")
    assert calendar.booking.starts_at == second


def test_a_taken_time_is_refused_with_alternatives(calendar):
    free = {t.time() for t in calendar.open_times("brakes", "2027-01-05")}
    taken = next(time(h, m) for h in range(9, 17) for m in (0, 30) if time(h, m) not in free)
    with pytest.raises(BookingError, match="Closest open times"):
        calendar.book("brakes", "2027-01-05", taken.isoformat("minutes"), "Sam")
    assert calendar.booking is None


@pytest.mark.parametrize(
    "service, day, at, name",
    [
        ("oil_change", "2027-01-05", "10:00", "Sam"),
        ("brakes", "2027-01-10", "10:00", "Sam"),  # Sunday
        ("brakes", "2027-01-01", "10:00", "Sam"),  # past
        ("brakes", "2027-03-01", "10:00", "Sam"),  # too far ahead
        ("brakes", "tomorrow", "10:00", "Sam"),
        ("brakes", "2027-01-05", "ten", "Sam"),
        ("brakes", "2027-01-05", "10:00", "  "),
    ],
)
def test_bad_requests_are_refused(calendar, service, day, at, name):
    with pytest.raises(BookingError):
        calendar.book(service, day, at, name)


def test_cancelling(calendar):
    with pytest.raises(BookingError):
        calendar.cancel()
    start = calendar.open_times("brakes", "2027-01-05")[0]
    calendar.book("brakes", "2027-01-05", start.strftime("%H:%M"), "Sam")
    calendar.cancel()
    assert calendar.booking is None
