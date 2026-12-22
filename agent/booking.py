"""Call times with Ali, and the request that books one.

Bookings go to the same endpoint as the form on aliahmed.work, which emails the
request to Ali. He confirms by email, so a booking here is a request, and the
agent is told to say so.

The LLM never decides what is free. It asks, and this module answers.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import aiohttp

# The hours offered by the booking form on aliahmed.work.
ALI_TIMEZONE = ZoneInfo("Australia/Sydney")
ALI_HOURS = (9, 10, 11, 12, 14, 15, 16, 17)
CALL_MINUTES = 30
NOTICE = timedelta(hours=12)
DAYS_AHEAD = 30
MAX_REQUESTS = 2
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class BookingError(ValueError):
    """Why a request was refused, worded so the agent can explain it."""


@dataclass(frozen=True)
class Booking:
    starts_at: datetime
    name: str
    topic: str


def speak_time(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0")


def speak_date(day: date) -> str:
    return f"{day:%A}, {day:%B} {day.day}"


class BookingDesk:
    """One visitor's view of Ali's calendar, in the visitor's own time zone."""

    def __init__(
        self,
        url: str,
        timezone: ZoneInfo,
        visitor: str,
        now: Callable[[], datetime] | None = None,
    ):
        self._url = url
        self._visitor = visitor
        self._now = now or (lambda: datetime.now(UTC))
        self._sent = 0
        self.timezone = timezone
        self.email: str | None = None
        self.booking: Booking | None = None

    def today(self) -> date:
        return self._now().astimezone(self.timezone).date()

    def set_email(self, value: str) -> bool:
        value = value.strip()
        if len(value) > 200 or not EMAIL.fullmatch(value):
            return False
        self.email = value
        return True

    def open_times(self, day: str) -> list[datetime]:
        """Every start time on one of the visitor's days, in the visitor's time zone."""
        wanted = self._day(day)
        times = []
        # A day here can overlap two of Ali's days, so look on either side of it.
        for offset in (-1, 0, 1):
            ali_day = wanted + timedelta(days=offset)
            if ali_day.weekday() >= 5:
                continue
            for hour in ALI_HOURS:
                start = datetime.combine(ali_day, time(hour), ALI_TIMEZONE)
                local = start.astimezone(self.timezone)
                if local.date() == wanted and start >= self._now() + NOTICE:
                    times.append(local)
        return times

    async def book(self, day: str, at: str, name: str, topic: str) -> Booking:
        """Send Ali a request. Asking again in the same call sends a replacement."""
        name = " ".join(name.split())[:60]
        topic = " ".join(topic.split())[:500]
        if not name:
            raise BookingError("The visitor's name is missing. Ask for it.")
        if not topic:
            raise BookingError("Ask what the call is about.")
        start = self._start(day, at)
        if not self.email:
            raise BookingError(
                "The visitor's email is missing. The page is showing an email box now. "
                "Ask them to type their email there. You will be told when they have."
            )
        if self._sent >= MAX_REQUESTS:
            raise BookingError("Only two requests per call. They can email Ali for changes.")

        booking = Booking(start, name, topic)
        await self._send(booking)
        self._sent += 1
        self.booking = booking
        return booking

    def _day(self, day: str) -> date:
        try:
            parsed = date.fromisoformat(day)
        except ValueError:
            raise BookingError("The date must look like 2027-01-31.") from None
        if parsed < self.today():
            raise BookingError("That date is in the past.")
        if parsed > self.today() + timedelta(days=DAYS_AHEAD):
            raise BookingError(f"Calls can be booked up to {DAYS_AHEAD} days ahead.")
        return parsed

    def _start(self, day: str, at: str) -> datetime:
        try:
            wanted = time.fromisoformat(at)
        except ValueError:
            raise BookingError("The time must look like 14:30.") from None
        free = self.open_times(day)
        for start in free:
            if start.time() == wanted:
                return start
        options = ", ".join(speak_time(t) for t in free) or "none that day"
        raise BookingError(f"That time is not open. Open times: {options}.")

    async def _send(self, booking: Booking) -> None:
        label = f"{booking.starts_at:%a %d %b %Y %H:%M} ({self.timezone.key})"
        note = "Booked by voice with the assistant."
        if self.booking:
            note += f" Replaces the request for {self.booking.starts_at:%a %d %b %H:%M}."
        payload = {
            "name": booking.name,
            "email": self.email,
            "message": f"{booking.topic}\n\n{note}",
            "slot": booking.starts_at.astimezone(UTC).isoformat(),
            "slot_label": label,
        }
        # The endpoint limits bookings per address, so it needs the visitor's, not ours.
        headers = {"X-Forwarded-For": self._visitor}
        failed = BookingError(
            "The request could not be sent. Apologise and give them Ali's email address instead."
        )
        try:
            timeout = aiohttp.ClientTimeout(total=20)
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.post(self._url, json=payload, headers=headers) as response,
            ):
                if response.status != 200:
                    raise failed
        except (aiohttp.ClientError, TimeoutError):
            raise failed from None
