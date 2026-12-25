"""Test IST clock rules across EVERY weekday, Sunday trap, and past slot cutoff."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from backend.clock import IST, FixedClock, is_slot_available, valid_day_options


def test_every_weekday_valid_window_and_no_sunday():
    # 2026-12-21 is a Monday.
    base_monday = datetime(2026, 12, 21, 10, 0, tzinfo=IST)
    for wd_offset in range(7):
        now = base_monday + timedelta(days=wd_offset)
        clock = FixedClock(now)
        opts = valid_day_options(clock)
        assert opts, f"Should have valid options on {now.strftime('%A')}"
        for opt in opts:
            d = date.fromisoformat(opt.date_iso)
            assert d.weekday() != 6, f"Sunday slipped into options on {now.strftime('%A')}"
            assert 0 <= (d - now.date()).days <= 3
        # Explicit Sunday check within the valid window (0..3 days) must fail with reason 'sunday'
        for delta in range(0, 4):
            cand = now.date() + timedelta(days=delta)
            if cand.weekday() == 6:
                ok, reason = is_slot_available(cand, "morning", clock)
                assert not ok and reason == "sunday"


def test_friday_day_after_tomorrow_is_sunday_rejected():
    friday = datetime(2026, 12, 25, 11, 0, tzinfo=IST)
    assert friday.weekday() == 4
    clock = FixedClock(friday)
    sunday = friday.date() + timedelta(days=2)
    assert sunday.weekday() == 6
    ok, reason = is_slot_available(sunday, "evening", clock)
    assert not ok
    assert reason == "sunday"
    # +1 (Saturday) and +3 (Monday) are valid
    assert is_slot_available(friday.date() + timedelta(days=1), "afternoon", clock)[0]
    assert is_slot_available(friday.date() + timedelta(days=3), "morning", clock)[0]


def test_past_slots_today_rejected():
    monday_afternoon = datetime(2026, 12, 21, 14, 30, tzinfo=IST)
    clock = FixedClock(monday_afternoon)
    today = monday_afternoon.date()
    assert is_slot_available(today, "morning", clock) == (False, "slot_over")
    assert is_slot_available(today, "afternoon", clock) == (True, None)
    assert is_slot_available(today, "evening", clock) == (True, None)

    monday_night = datetime(2026, 12, 21, 21, 30, tzinfo=IST)
    clock2 = FixedClock(monday_night)
    assert is_slot_available(today, "evening", clock2) == (False, "slot_over")
    # Tomorrow morning is still valid
    assert is_slot_available(today + timedelta(days=1), "morning", clock2) == (True, None)


def test_past_date_and_beyond_plus_3_rejected():
    clock = FixedClock(datetime(2026, 12, 21, 10, 0, tzinfo=IST))
    today = clock.today_ist()
    assert is_slot_available(today - timedelta(days=1), "morning", clock) == (False, "past_date")
    assert is_slot_available(today + timedelta(days=4), "morning", clock) == (False, "too_far")
