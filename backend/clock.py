"""Injectable IST clock and re-attempt date/slot validation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), name="IST")

# Cutoff hours (IST) after which a slot is considered already over for TODAY.
SLOT_END_HOURS: dict[str, int] = {
    "morning": 12,    # 09:00–12:00 IST
    "afternoon": 17,  # 12:00–17:00 IST
    "evening": 21,    # 17:00–21:00 IST
}
ALL_SLOTS: tuple[str, ...] = ("morning", "afternoon", "evening")


class Clock:
    """Base injectable clock returning timezone-aware IST datetimes."""

    def now_ist(self) -> datetime:
        return datetime.now(tz=IST)

    def now_utc(self) -> datetime:
        return self.now_ist().astimezone(timezone.utc)

    def today_ist(self) -> date:
        return self.now_ist().date()


class FixedClock(Clock):
    """Frozen clock for deterministic tests and evaluation."""

    def __init__(self, dt: datetime) -> None:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        self._dt = dt.astimezone(IST)

    def now_ist(self) -> datetime:
        return self._dt

    def advance(self, **kwargs: float) -> None:
        self._dt = self._dt + timedelta(**kwargs)


@dataclass(frozen=True)
class SlotOption:
    day_offset: int
    date_iso: str
    weekday: str
    slots: tuple[str, ...]


def is_slot_available(target_date: date, slot: str, clock: Clock) -> tuple[bool, str | None]:
    """Validate target_date + slot against IST today..+3, no Sundays, no past slots."""
    if slot not in SLOT_END_HOURS:
        return False, "invalid_slot"
    now = clock.now_ist()
    today = now.date()
    delta = (target_date - today).days
    if delta < 0:
        return False, "past_date"
    if delta > 3:
        return False, "too_far"
    if target_date.weekday() == 6:  # Sunday
        return False, "sunday"
    if delta == 0 and now.hour >= SLOT_END_HOURS[slot]:
        return False, "slot_over"
    return True, None


def valid_day_options(clock: Clock) -> list[SlotOption]:
    """Return valid (non-Sunday, non-empty-slot) delivery options from today to +3 IST."""
    now = clock.now_ist()
    today = now.date()
    options: list[SlotOption] = []
    for offset in range(0, 4):
        d = today + timedelta(days=offset)
        if d.weekday() == 6:
            continue
        slots = tuple(
            s for s in ALL_SLOTS if offset > 0 or now.hour < SLOT_END_HOURS[s]
        )
        if slots:
            options.append(
                SlotOption(
                    day_offset=offset,
                    date_iso=d.isoformat(),
                    weekday=d.strftime("%a"),
                    slots=slots,
                )
            )
    return options


def format_options_text(options: list[SlotOption], lang: str) -> str:
    """Format valid dates cleanly in the target language."""
    parts = [f"{o.weekday} {o.date_iso} ({'/'.join(o.slots)})" for o in options[:3]]
    joined = "; ".join(parts)
    if lang == "hi":
        return joined
    if lang == "ta":
        return joined
    return joined
