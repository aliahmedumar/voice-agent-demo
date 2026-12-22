"""The booking calendar of a fictional bike repair shop.

Each call gets its own calendar. The busy slots are derived from the date, so
every caller sees the same opening hours, and nothing a caller says is stored
after the call ends.

The LLM never decides what is free. It asks, and this module answers.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

SERVICES = {
    "tune_up": ("Full tune-up", 60),
    "brakes": ("Brake service", 30),
    "flat_tire": ("Flat tire repair", 30),
}
OPEN, CLOSE = time(9), time(17)
CLOSED_WEEKDAY = 6  # Sunday
STEP = timedelta(minutes=30)
DAYS_AHEAD = 14
BUSY_PERCENT = 45


class BookingError(ValueError):
    """Why a request was refused, worded so the agent can explain it."""


@dataclass(frozen=True)
class Booking:
    service: str
    starts_at: datetime
    name: str

    def as_dict(self) -> dict:
        label, minutes = SERVICES[self.service]
        return {
            "service": label,
            "date": speak_date(self.starts_at.date()),
            "time": speak_time(self.starts_at),
            "minutes": minutes,
            "name": self.name,
        }


def speak_time(moment: datetime | time) -> str:
    return moment.strftime("%I:%M %p").lstrip("0")


def speak_date(day: date) -> str:
    return f"{day:%A}, {day:%B} {day.day}"


class Calendar:
    def __init__(self, timezone: str, now: Callable[[], datetime] | None = None):
        tz = ZoneInfo(timezone)
        self._now = now or (lambda: datetime.now(tz).replace(tzinfo=None))
        self.booking: Booking | None = None

    def today(self) -> date:
        return self._now().date()

    def open_times(self, service: str, day: str) -> list[datetime]:
        """Every start time on a day with enough free time for the service."""
        _, minutes = self._service(service)
        parsed = self._day(day)
        needed = minutes // 30
        times = []
        moment = datetime.combine(parsed, OPEN)
        while moment + timedelta(minutes=minutes) <= datetime.combine(parsed, CLOSE):
            blocks = [moment + STEP * i for i in range(needed)]
            if moment > self._now() and not any(self._is_busy(b) for b in blocks):
                times.append(moment)
            moment += STEP
        return times

    def book(self, service: str, day: str, at: str, name: str) -> Booking:
        """Book a slot. A call holds one booking, so booking again moves it."""
        name = " ".join(name.split())[:60]
        if not name:
            raise BookingError("The customer's name is missing. Ask for it.")
        try:
            wanted = time.fromisoformat(at)
        except ValueError:
            raise BookingError("The time must look like 14:30.") from None
        free = self.open_times(service, day)
        match = next((m for m in free if m.time() == wanted), None)
        if match is None:
            closest = sorted(free, key=lambda m: abs(m - datetime.combine(m.date(), wanted)))[:3]
            options = ", ".join(speak_time(m) for m in sorted(closest)) or "none that day"
            raise BookingError(
                f"{speak_time(wanted)} is not available. Closest open times: {options}."
            )
        self.booking = Booking(service, match, name)
        return self.booking

    def cancel(self) -> Booking:
        if self.booking is None:
            raise BookingError("There is no booking on this call to cancel.")
        cancelled, self.booking = self.booking, None
        return cancelled

    @staticmethod
    def _service(service: str) -> tuple[str, int]:
        if service not in SERVICES:
            raise BookingError(f"Unknown service. Choose one of: {', '.join(SERVICES)}.")
        return SERVICES[service]

    def _day(self, day: str) -> date:
        try:
            parsed = date.fromisoformat(day)
        except ValueError:
            raise BookingError("The date must look like 2027-01-31.") from None
        if parsed < self.today():
            raise BookingError("That date is in the past.")
        if parsed > self.today() + timedelta(days=DAYS_AHEAD):
            raise BookingError(f"Bookings open only {DAYS_AHEAD} days ahead.")
        if parsed.weekday() == CLOSED_WEEKDAY:
            raise BookingError("The shop is closed on Sundays.")
        return parsed

    @staticmethod
    def _is_busy(block: datetime) -> bool:
        digest = hashlib.sha256(block.isoformat().encode()).digest()
        return digest[0] % 100 < BUSY_PERCENT
