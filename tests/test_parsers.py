"""Unit tests for deterministic multilingual parsers and known traps."""
from __future__ import annotations

from datetime import datetime

from backend.clock import IST, FixedClock
from backend.parsers import detect_language, parse_message

MONDAY = FixedClock(datetime(2026, 12, 21, 10, 0, tzinfo=IST))


def test_language_detection_neutral_does_not_switch():
    assert detect_language("ok") is None
    assert detect_language("400021") is None
    assert detect_language("STOP") is None
    assert detect_language("Haan sahi hai") == "hinglish"
    assert detect_language("हाँ, सही है") == "hi"
    assert detect_language("ஆம், சரி") == "ta"
    assert detect_language("Please deliver tomorrow morning") == "en"


def test_traps_not_misclassified_as_refusal():
    r1 = parse_message("Cash nahi tha, online pay kar sakta hoon kya?", MONDAY)
    assert r1.intent == "prepaid"

    r2 = parse_message("Main ghar pe nahi tha, parso subah theek hai", MONDAY)
    assert r2.intent == "reattempt"
    assert r2.day_offset == 2
    assert r2.slot == "morning"

    r3 = parse_message("माफ़ कीजिए", MONDAY)
    assert r3.intent != "rto"

    r4 = parse_message("माफ़ कीजिए, फ़ोन बंद था। कल शाम को भेज दीजिए।", MONDAY)
    assert r4.intent == "reattempt"
    assert r4.day_offset == 1
    assert r4.slot == "evening"


def test_longer_day_phrase_matched_first():
    r_ta = parse_message("நாளை மறுநாள் மாலை அனுப்புங்கள்.", MONDAY)
    assert r_ta.intent == "reattempt"
    assert r_ta.day_offset == 2
    assert r_ta.slot == "evening"

    r_en = parse_message("Please come day after tomorrow afternoon", MONDAY)
    assert r_en.day_offset == 2
    assert r_en.slot == "afternoon"

    r_hi = parse_message("परसों दोपहर में आ जाइए", MONDAY)
    assert r_hi.day_offset == 2
    assert r_hi.slot == "afternoon"


def test_address_landmark_and_invalid_pincode_no_false_house_number():
    r1 = parse_message(
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038",
        MONDAY,
    )
    assert r1.intent == "address_update"
    assert r1.address.line1 == "Flat 302, Shanti Apartments, Sector 21"
    assert r1.address.landmark == "SBI ATM"
    assert r1.address.pincode == "560038"

    r2 = parse_message(
        "Address galat hai. House 14, 2nd Cross, Kamaraj Nagar, Reliance Fresh ke paas, pincode 40002",
        MONDAY,
    )
    assert r2.intent == "address_update"
    assert r2.address.line1 == "House 14, 2nd Cross, Kamaraj Nagar"
    assert r2.address.landmark == "Reliance Fresh"
    assert r2.address.pincode is None
    assert r2.address.invalid_pincode == "40002"

    r3 = parse_message("Sorry, 400021 hai", MONDAY, state="AWAIT_DETAILS", pending_action="address_update", awaiting_pincode_only=True)
    assert r3.intent == "address_update"
    assert r3.address.pincode == "400021"
    assert r3.address.line1 is None  # must NOT overwrite line1 with apology!

    r4 = parse_message("முகவரி தவறு. B-17, Green Park Extension, Hanuman temple அருகில், பின்கோடு 600020", MONDAY)
    assert r4.address.line1 == "B-17, Green Park Extension"
    assert r4.address.landmark == "Hanuman temple"
    assert r4.address.pincode == "600020"


def test_abuse_without_stop_is_close_politely_not_opt_out():
    r = parse_message("You people are useless idiots, stop wasting my time", MONDAY)
    assert r.intent == "close_politely"

    r2 = parse_message("STOP", MONDAY)
    assert r2.intent == "opt_out"

    r3 = parse_message("stop bhejna band karo", MONDAY)
    assert r3.intent == "opt_out"
