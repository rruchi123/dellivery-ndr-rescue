from __future__ import annotations

from datetime import datetime

import pytest

from backend.clock import IST, FixedClock
from backend.parsers import parse_message

MONDAY = FixedClock(datetime(2026, 12, 21, 10, 0, tzinfo=IST))


@pytest.mark.parametrize(
	"text",
	[
		"do not cancel my order",
		"cancel mat karo",
		"ऑर्डर रद्द मत करो",
		"ஆர்டரை ரத்து செய்ய வேண்டாம்",
	],
)
def test_negated_cancellation_does_not_trigger_rto(text: str):
	assert parse_message(text, MONDAY).intent != "rto"


@pytest.mark.parametrize(
	"text",
	[
		"kal subah mat aana",
		"I can't take it tomorrow",
		"कल सुबह मत आना",
		"நாளைக்கு வர வேண்டாம்",
	],
)
def test_negated_delivery_date_asks_for_a_day(text: str):
	parsed = parse_message(text, MONDAY)
	assert parsed.intent == "reattempt"
	assert parsed.target_date is None
	assert parsed.day_offset is None
	assert parsed.slot is None


def test_positive_date_after_negated_date_is_preserved():
	parsed = parse_message("kal nahi, parso shaam ko", MONDAY)
	assert parsed.intent == "reattempt"
	assert parsed.day_offset == 2
	assert parsed.slot == "evening"
