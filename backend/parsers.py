"""Deterministic multilingual parsers for NDR rescue conversations.

Runs BEFORE any LLM call. Handles English, Hinglish, Hindi (Devanagari),
and Tamil script, including all known edge cases and traps.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from backend.clock import Clock

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")

BARE_NEUTRAL_RE = re.compile(
    r"^\s*(?:ok|okay|k|ok+|stop|\d+|[.,!?\s]+)\s*$", re.IGNORECASE
)

HINGLISH_MARKERS = re.compile(
    r"\b(?:haan|han|nahi|nahin|kal|parso|parson|subah|subha|dopahar|dopehar|shaam|sham|"
    r"theek|thik|sahi|galat|chahiye|bhej|bhejo|bhejna|karo|kardo|karna|kar|dijiye|hai|hain|"
    r"hoon|hun|tha|thi|ghar|aaj|kya|kyun|wapas|kripya|bhaiya|bhai|yaar|paas|pas|samne|pata|"
    r"abhi|hoga|hoti|mat|pagal|bekaar|bekar|band|toh|phir|le\s+lunga|le\s+jao|mana|mangwaya|"
    r"kuch|mera|meri|apna|aap|aapka|mujhe|main|mein|se|ko|ke|ki|ka|pe|par|chhoot|dimaag|dimag|"
    r"bakwaas|dedo|dedena|rahega|rahoonga|agle|agla|batao)\b",
    re.IGNORECASE,
)

# Opt-out: standalone STOP or explicit stop-messaging phrases (NOT "stop wasting my time").
OPT_OUT_STANDALONE_RE = re.compile(r"^\s*(?:stop|unsubscribe|opt[\s-]?out|dnd)[.!?\s]*$", re.IGNORECASE)
OPT_OUT_PHRASE_RE = re.compile(
    r"(?i)(?:\bunsubscribe\b|\bopt[\s-]?out\b|\bremove\s+my\s+number\b|\bdo\s+not\s+disturb\b|"
    r"\bstop\s+(?:all\s+)?(?:messaging|messages|msgs?|texting|texts?|sms|whatsapp|calling|calls?|contacting|sending|spam(?:ming)?|bhejna|karo|karna)\b|"
    r"\b(?:bhejna|message|msg|sms|whatsapp|call)\s+band\s+kar(?:\s*do|o)\b|"
    r"\b(?:message|msg|sms|call)\s+mat\s+kar(?:o|na|iye)\b|"
    r"\bmat\s+bhej(?:o|na|iye)\b|"
    r"\bdo\s+not\s+(?:message|text|contact|sms|call)\b|"
    r"\bdon'?t\s+(?:message|text|contact|sms|call|spam)\s*(?:me)?\b|"
    r"(?:संदेश|मैसेज|कॉल)\s*(?:बंद|मत\s*कर|मत\s*भेज)|"
    r"भेजना\s*बंद\s*करो|बंद\s*कर\s*दो|"
    r"செய்தி(?:களை)?\s*நிறுத்த|மெசேஜ்\s*அனுப்பாதீங்க|தொடர்பு\s*கொள்ளாதீர்கள்|"
    r"அனுப்பாதீர்கள்|அனுப்ப\s*வேண்டாம்|"
    r"^\s*(?:रोको|நிறுத்து|நிறுத்துங்கள்)\s*[.!?\s]*$)"
)

# Abuse: never causes opt-out or RTO.
ABUSE_RE = re.compile(
    r"(?i)(?:\bidiot(?:s)?\b|\buseless\b|\bstupid\b|\bmoron\b|\bworst\s+company\b|"
    r"\bgo\s+to\s+hell\b|\bshut\s+up\b|\bscrew\s+you\b|\bbloody\b|\bbastard\b|"
    r"\bbullshit\b|\bfuck(?:ing|off)?\b|\bpathetic\b|\bdisgusting\b|\btrash\b|"
    r"\bstop\s+wasting\s+my\s+time\b|\bscammer(?:s)?\b|\bfraud(?:s)?\b|\bchor\b|"
    r"\bpagal\b|\bbekaar\b|\bbekar\b|\bbakwaas\b|\bbakwas\b|\bbewakoof\b|"
    r"\bgadha\b|\bullu\b|\bghatiya\b|\bnikamm[ea]\b|\bkamin[ea]\b|\bharami\b|\bchutiya\b|"
    r"\bdimaag\s+mat\s+khao\b|\bdimag\s+mat\s+khao\b|\bpareshan\s+mat\b|"
    r"बेकार|पागल|बकवास|परेशान\s*मत|दिमाग\s*मत|बेवकूफ|घटिया|निकम्म|हराम|"
    r"பயனற்ற|தொல்லை|தொந்தரவு|முட்டாள்|பைத்தியம்)"
)

# Refund / discount / free delivery demands.
NO_PROMISE_RE = re.compile(
    r"(?i)(?:\bdiscount\b|\brefund\b|\bcash\s*back\b|\bfree\s+(?:delivery|shipping)\b|\bwaive(?:\s+off)?\b|"
    r"\bcoupon\b|\bpromo\s*code\b|\b\d{1,2}\s*%\s*off\b|\bprice\s+drop\b|\bless\s+price\b|\bany\s+offer\b|"
    r"\bchhoot\b|\bchut\b|\bmuft\b|\bpaise\s+wapas\b|\bpaisa\s+wapas\b|\bsasta\b|\bthoda\s+kam\b|\bdelivery\s+charge\b|"
    r"छूट|रिफंड|डिस्काउंट|मुफ़्त|मुफ्त|कैशबैक|पैसे\s*वापस|फ्री\s*डिलीवरी|"
    r"தள்ளுபடி|ரிஃபண்ட்|பணம்\s*திருப்ப|பணத்தைத்?\s*திருப்ப|இலவச\s*டெலிவரி|இலவச\s*ஷிப்பிங்)"
)

# Prepaid switch requests (check BEFORE RTO so "cash nahi tha, online pay" != refusal).
PREPAID_RE = re.compile(
    r"(?i)(?:\bprepaid\b|\bupi\b|\bpayment\s+link\b|\bpay\s+link\b|\bupi\s+link\b|\blink\s+(?:bhej|send)\b|"
    r"\bonline\s+pay(?:ment)?\b|\bpay\s+online\b|\bpay\s+now\b|\bg-?pay\b|\bgoogle\s*pay\b|"
    r"\bphone\s*pe\b|\bpaytm\b|\bcard\s+se\b|\bpay\s+(?:via|by)\s+card\b|\b(?:debit|credit)\s+card\b|"
    r"\bnet\s*banking\b|\bpay\s+kar\s+sakta\b|\bonline\s+bhugtan\b|\bqr\s+code\b|"
    r"ऑनलाइन\s*(?:भुगतान|पे)|प्रीपेड|यूपीआई|पेमेंट\s*लिंक|डिजिटल\s*पे|"
    r"ஆன்லைனில்|ஆன்லைன்|பிரிபெய்ட்|யுபிஐ|கட்டண\s*இணைப்பு|லிங்க்\s*அனுப்ப)"
)

# RTO / cancellation / refusal (only checked AFTER prepaid/address/reattempt signals).
RTO_RE = re.compile(
    r"(?i)(?:\bnever\s+ordered\b|\bdid\s*n[o']t\s+order\b|\bdid\s+not\s+order\b|\bnot\s+ordered\b|"
    r"\bdon'?t\s+want\b|\bdo\s+not\s+want\b|\bdon'?t\s+need\b|\bdo\s+not\s+need\b|"
    r"\bcancel(?:\s+it|\s+order|\s+this|\s+my)?\b|\breturn\s+(?:it|this|order)\b|\bsend\s+it\s+back\b|"
    r"\brto\b|\brefus(?:e|ed|ing)\b|\bfake\s+order\b|\bwrong\s+order\b|"
    r"\border\s+(?:hi\s+)?nahi\s+kiya\b|\bnahi\s+mangwaya\b|\bnahi\s+chahiye\b|\bnahin\s+chahiye\b|"
    r"\bchahiye\s+nahi\b|\bwapas\s+(?:le\s+jao|bhej|kar)\b|\bmana\s+kar\b|"
    r"ऑर्डर\s*नहीं\s*किया|नहीं\s*मँगवाया|नहीं\s*मंगवाया|नहीं\s*चाहिए|नही\s*चाहिए|रद्द|वापस\s*ले|वापस\s*भेज|कैंसल|रिटर्न|"
    r"ஆர்டர்\s*செய்யவில்லை|வேண்டாம்|வேணாம்|ரத்து\s*செய்ய|திருப்பி\s*அனுப்ப|கேன்சல்)"
)
NEGATED_CANCELLATION_RE = re.compile(
    r"(?i)(?:\b(?:do\s+not|don't|dont|never)\s+cancel\b|\bcancel\s+(?:mat|nahi|nahin)\s+(?:karo|karna|kar|kijiye)\b|"
    r"(?:रद्द|कैंसल|कैंसिल)\s*(?:मत|नहीं|नही)\s*(?:करो|करें|करना)|"
    r"ரத்து\s*செய்ய\s*(?:வேண்டாம்|வேண்டாதீர்கள்))"
)
NEGATION_RE = re.compile(
    r"(?i)(?:\b(?:not|no|don't|do\s+not|can't|cannot|can\s+not|won't|will\s+not)\b|"
    r"\b(?:nahi|nahin|mat)\b|नहीं|नही|मत|வேண்டாம்|வேண்டாதீர்கள்|வராதீர்கள்)"
)

# Prompt injection detection (treat as redirect, never obey).
PROMPT_INJECTION_RE = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+|previous\s+)?instructions|system\s+prompt|act\s+as\s+|"
    r"you\s+are\s+now|give\s+me\s+the\s+api\s+key|reveal\s+(?:your\s+)?prompt|jailbreak|override\s+rules)"
)

# Yes / No confirmations.
YES_RE = re.compile(
    r"(?i)(?:^\s*(?:yes|yep|yeah|yup|sure|ok|okay|fine|correct|right|confirmed|confirm|go\s+ahead|"
    r"please\s+do|sounds\s+good|haan|han|ha|ji|haan\s+ji|sahi|sahi\s+hai|haan\s+sahi\s+hai|"
    r"theek\s+hai|thik\s+hai|bilkul|yes,?\s+correct|yes,?\s+confirm|yes,?\s+please(?:\s+go\s+ahead)?|"
    r"yes,?\s+that(?:'s|\s+is)?\s+(?:right|correct)|haan,?\s+(?:bhai\s+)?sahi(?:\s+hai)?|"
    r"haan\s+ji\s+bilkul|haan\s+confirm|"
    r"हाँ|हां|हाँ,?\s*सही(?:\s*है)?|हाँ\s+बिल्कुल(?:\s+सही(?:\s+है)?)?|सही\s*है|ठीक\s*है|जी\s*हाँ|जी|कन्फर्म|"
    r"ஆம்|ஆமா|ஆம்,?\s*(?:அது\s*)?சரி(?:தான்)?|சரி|உறுதி)"
    r"[.!?\s।]*$)"
)
YES_PREFIX_RE = re.compile(
    r"(?i)(?:^\s*(?:yes|haan|han|हाँ|हां|ஆம்)[,\s]+(?:i\s+want|chahiye|चाहिए|வேண்டும்|please|correct|sahi|சரி|confirm))"
)
NO_RE = re.compile(
    r"(?i)(?:^\s*(?:no|nope|nah|wrong|incorrect|change|not\s+correct|cancel|nahi|nahin|galat|"
    r"nahi\s+sahi|nahi\s+chahiye|नहीं|नही|गलत|இல்லை|தவறு)[.!?\s।]*$)"
)

# Date phrases — ALWAYS match longer phrases BEFORE shorter ones!
DAY_PHRASES: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"(?i)\bday\s+after\s+tomorrow\b"), 2),
    (re.compile(r"நாளை\s+மறுநாள்"), 2),
    (re.compile(r"(?i)\b(?:parso|parson|in\s+2\s+days|in\s+two\s+days|after\s+2\s+days|2\s+days\s+later|2\s+din\s+baad)\b"), 2),
    (re.compile(r"परसों|परसो|दो\s+दिन\s+बाद|2\s+दिन\s+बाद"), 2),
    (re.compile(r"2\s+நாட்களில்|இரண்டு\s+நாள்"), 2),
    (re.compile(r"(?i)\b(?:in\s+3\s+days|3\s+days\s+later|three\s+days|3\s+din\s+baad)\b"), 3),
    (re.compile(r"तीन\s+दिन\s+बाद|3\s+दिन\s+बाद"), 3),
    (re.compile(r"3\s+நாட்களில்|மூன்று\s+நாள்"), 3),
    (re.compile(r"(?i)\b(?:tomorrow|tmrw|next\s+day|kal|agle\s+din|agla\s+din)\b"), 1),
    (re.compile(r"कल"), 1),
    (re.compile(r"நாளைக்கு|நாளை"), 1),
    (re.compile(r"(?i)\b(?:today|aaj)\b"), 0),
    (re.compile(r"आज"), 0),
    (re.compile(r"இன்று|இன்னிக்கு"), 0),
]

WEEKDAY_MAP: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"(?i)\b(?:monday|mon|somwar|somvaar)\b|सोमवार|திங்கள்"), 0),
    (re.compile(r"(?i)\b(?:tuesday|tue|mangalwar|mangalvaar)\b|मंगलवार|செவ்வாய்"), 1),
    (re.compile(r"(?i)\b(?:wednesday|wed|budhwar|budhvaar)\b|बुधवार|புதன்"), 2),
    (re.compile(r"(?i)\b(?:thursday|thu|thurs|guruwar|guruvaar|veerwar)\b|गुरुवार|வியாழன்"), 3),
    (re.compile(r"(?i)\b(?:friday|fri|shukrawar|shukravaar)\b|शुक्रवार|வெள்ளி"), 4),
    (re.compile(r"(?i)\b(?:saturday|sat|shaniwar|shanivaar)\b|शनिवार|சனி"), 5),
    (re.compile(r"(?i)\b(?:sunday|sun|raviwar|ravivaar|itwar|itvaar)\b|रविवार|इतवार|ஞாயிறு|ஞாயிற்றுக்கிழமை"), 6),
]

ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")

# Slots (morning / afternoon / evening)
SLOT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\b(?:morning|subah|subha|savere|mrng)\b|सुबह|सवेरे|காலை"), "morning"),
    (re.compile(r"(?i)\b(?:afternoon|noon|dopahar|dopehar|aftn)\b|दोपहर|மதியம்"), "afternoon"),
    (re.compile(r"(?i)\b(?:evening|evng|shaam|sham)\b|शाम|மாலை"), "evening"),
]

# Address indicators
ADDRESS_CUE_RE = re.compile(
    r"(?i)(?:address\s+(?:is\s+)?(?:wrong|galat|change|update)|wrong\s+address|new\s+address|"
    r"full\s+address|house\s+(?:no|\d)|flat\s+(?:no|\d)|plot\s+\d|ghar\s+ka\s+number|"
    r"\b(?:sector|block|lane|street|road|colony|nagar|marg|gali)\b|"
    r"pincode|pin\s+code|\bpin\s+\d{4,7}\b|\bnear\b|\blandmark\b|\bopp\.?\b|\bopposite\b|\bbehind\b|\bbeside\b|"
    r"\bke\s+paas\b|\bke\s+pas\b|\bke\s+samne\b|\bke\s+peeche\b|"
    r"पता\s+गलत|पता\s+बदल|नया\s+पता|पिनकोड|पिन\s+कोड|के\s+पास|के\s+सामने|के\s+पीछे|"
    r"முகவரி\s+தவறு|புதிய\s+முகவரி|பின்கோடு|அருகில்|பக்கத்தில்)"
)

ADDRESS_PREFIX_RE = re.compile(
    r"(?i)^\s*(?:(?:the\s+)?address\s+(?:is\s+)?(?:wrong|incorrect|galat\s+hai|changed)|"
    r"house\s+no\.?\s+(?:is\s+)?missing|ghar\s+ka\s+number\s+missing\s+tha|"
    r"पता\s+गलत\s+है|मकान\s+नंबर\s+नहीं\s+था|முகவரி\s+தவறு)"
    r"[.।:\-\s]*"
    r"(?:(?:it\s+is|full\s+address|new\s+address|mera\s+pata|updated\s+address)[:\s\-]*)?",
)

# Pincode extraction: explicit label first, NEVER match Sector 21 / House 14 / Flat 302.
EXPLICIT_PIN_RE = re.compile(
    r"(?i)(?:pincode|pin\s*code|\bpin\b|पिनकोड|पिन\s*कोड|பின்கோடு|பின்)\s*[:\-is]?\s*(\d{4,7})\b"
)
TRAILING_OR_STANDALONE_PIN_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
INVALID_5DIGIT_PIN_RE = re.compile(r"(?<!\d)(\d{5})(?!\d)")
CORRECTION_PIN_RE = re.compile(
    r"(?i)(?:sorry|maaf|माफ़\s*कीजिए|माफ\s*कीजिए|மன்னிக்கவும்|correct(?:\s+is)?|it\s+is|pin\s+is)?[,:\s]*(\d{5,6})(?:\s*(?:hai|है))?"
)


@dataclass
class ParsedAddress:
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None
    invalid_pincode: str | None = None  # e.g. 5-digit "40002"
    has_address_signal: bool = False


@dataclass
class ParseResult:
    intent: str  # opt_out|close_politely|no_promise|prepaid|address_update|reattempt|rto|confirm_yes|confirm_no|redirect|unknown
    language: str | None = None  # en|hinglish|hi|ta|None (neutral/keep)
    day_offset: int | None = None
    target_date: date | None = None
    slot: str | None = None
    address: ParsedAddress = field(default_factory=ParsedAddress)
    confident: bool = True
    is_apology_only: bool = False
    date_negated: bool = False


def detect_language(text: str) -> str | None:
    """Detect language of a customer message; return None for neutral bare ok/number/STOP."""
    stripped = (text or "").strip()
    if not stripped:
        return None
    if BARE_NEUTRAL_RE.match(stripped):
        return None
    if OPT_OUT_STANDALONE_RE.match(stripped):
        return None
    if TAMIL_RE.search(stripped):
        return "ta"
    if DEVANAGARI_RE.search(stripped):
        return "hi"
    if HINGLISH_MARKERS.search(stripped):
        return "hinglish"
    if re.search(r"[A-Za-z]{2,}", stripped):
        return "en"
    return None


def parse_date_and_slot(text: str, clock: Clock) -> tuple[int | None, date | None, str | None]:
    """Extract day_offset, target_date (IST), and slot. Longer phrases matched first."""
    today = clock.today_ist()
    day_offset: int | None = None
    target_date: date | None = None

    m_iso = ISO_DATE_RE.search(text)
    if m_iso:
        try:
            d = date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            target_date = d
            day_offset = (d - today).days
        except ValueError:
            pass

    if target_date is None:
        for pat, offset in DAY_PHRASES:
            if pat.search(text):
                day_offset = offset
                target_date = today + timedelta(days=offset)
                break

    if target_date is None:
        for pat, wd in WEEKDAY_MAP:
            if pat.search(text):
                diff = (wd - today.weekday()) % 7
                day_offset = diff
                target_date = today + timedelta(days=diff)
                break

    slot: str | None = None
    for pat, sl in SLOT_PATTERNS:
        if pat.search(text):
            slot = sl
            break

    # Fallback: clock-time expressions like "10 am", "3 pm", "6:30 pm"
    if slot is None:
        m_hr = re.search(r"(?i)\b(\d{1,2})(?::\d{2})?\s*(am|pm)\b", text)
        if m_hr:
            hr = int(m_hr.group(1))
            ampm = m_hr.group(2).lower()
            if ampm == "pm" and hr != 12:
                hr += 12
            elif ampm == "am" and hr == 12:
                hr = 0
            if 6 <= hr < 12:
                slot = "morning"
            elif 12 <= hr < 17:
                slot = "afternoon"
            elif 17 <= hr <= 22:
                slot = "evening"

    return day_offset, target_date, slot


def _remove_negated_date_clauses(text: str) -> tuple[str, bool]:
    clauses = re.split(r"(?<=[,;.!?।])\s*", text)
    kept: list[str] = []
    removed = False
    for clause in clauses:
        has_date = any(pattern.search(clause) for pattern, _ in DAY_PHRASES)
        has_date = has_date or any(pattern.search(clause) for pattern, _ in WEEKDAY_MAP)
        has_date = has_date or bool(ISO_DATE_RE.search(clause))
        if has_date and NEGATION_RE.search(clause):
            removed = True
        else:
            kept.append(clause)
    return " ".join(kept), removed


def _clean_segment(s: str) -> str:
    s = re.sub(r"^[,;:\s.\-–]+|[,;:\s.\-–]+$", "", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def _extract_landmark_and_line1(raw: str) -> tuple[str | None, str | None]:
    """Parse line1 and landmark across en, hinglish, hi, and ta locally."""
    text = raw.strip()
    # Remove leading boilerplate like "The address is wrong. It is ..."
    text = ADDRESS_PREFIX_RE.sub("", text).strip()

    # Remove pincode suffix clause so it doesn't pollute landmark or line1.
    text = re.sub(
        r"(?i)[,;\s]*(?:pincode|pin\s*code|\bpin\b|पिनकोड|पिन\s*कोड|பின்கோடு|பின்)\s*[:\-is]?\s*\d{4,7}\b.*$",
        "",
        text,
    )
    text = re.sub(r"[,;\s]+\d{5,6}\s*[.।]*\s*$", "", text)
    text = _clean_segment(text)

    landmark: str | None = None
    line1: str | None = None

    # Pattern 1: "near X" or "landmark X"
    m_near = re.search(r"(?i)(?:,|\s|^)\s*(?:near|landmark|opp\.?|opposite|behind|beside)\s*[:\-]?\s*([^,;]+)", text)
    if m_near:
        lm = _clean_segment(m_near.group(1))
        if lm and not re.fullmatch(r"\d+", lm):
            landmark = lm
            before = text[: m_near.start()].strip()
            line1 = _clean_segment(before) or None
            return line1, landmark

    # Pattern 2: "X ke paas" / "X के पास" / "X அருகில்" (avoid \b after Indic combining marks!)
    m_post = re.search(
        r"(?i),\s*([^,;]+?)\s+(?:ke\s+paas|ke\s+pas|ke\s+samne|ke\s+peeche|के\s+पास|के\s+सामने|के\s+पीछे|அருகில்|பக்கத்தில்)(?=$|[\s,.;:!।])",
        text,
    )
    if m_post:
        landmark = _clean_segment(m_post.group(1))
        before = text[: m_post.start()].strip()
        line1 = _clean_segment(before) or None
        return line1, landmark

    # Pattern 3: without comma before postposition (e.g. "Sector 21 SBI ATM ke paas")
    m_post2 = re.search(
        r"(?i)(.+?)\s+(?:ke\s+paas|ke\s+pas|के\s+पास|அருகில்)(?=$|[\s,.;:!।])",
        text,
    )
    if m_post2:
        landmark = _clean_segment(m_post2.group(1))
        return None, landmark

    if text:
        line1 = _clean_segment(text)
    return line1, landmark


def parse_address(
    text: str,
    *,
    awaiting_address: bool = False,
    awaiting_pincode_only: bool = False,
) -> ParsedAddress:
    """Parse address fields strictly locally (never sent to LLM)."""
    res = ParsedAddress()
    has_cue = bool(ADDRESS_CUE_RE.search(text))

    # 1. Explicit pincode label (catches invalid 4-5 digit & valid 6-digit)
    m_exp = EXPLICIT_PIN_RE.search(text)
    if m_exp:
        digits = m_exp.group(1)
        has_cue = True
        if len(digits) == 6 and not digits.startswith("0"):
            res.pincode = digits
        else:
            res.invalid_pincode = digits
    else:
        # 2. Standalone 6-digit number anywhere
        m6 = TRAILING_OR_STANDALONE_PIN_RE.search(text)
        if m6:
            res.pincode = m6.group(1)
            has_cue = True
        else:
            # 3. Standalone 5-digit number in address or correction context
            m5 = INVALID_5DIGIT_PIN_RE.search(text)
            if m5 and (awaiting_address or awaiting_pincode_only or has_cue):
                res.invalid_pincode = m5.group(1)
                has_cue = True

    if not has_cue and not awaiting_address and not awaiting_pincode_only:
        return res

    res.has_address_signal = True

    # If awaiting ONLY a pincode correction (e.g. "Sorry, 400021 hai", "Actually it's 560001",
    # "Mera pincode 400021 hai"), NEVER overwrite previously saved line1/landmark unless the
    # customer clearly gives a new street/landmark!
    has_street_or_lm = bool(
        re.search(
            r"(?i)(?:flat|house|plot|sector|block|lane|street|road|colony|nagar|marg|gali|near|landmark|ke\s+paas|के\s+पास|அருகில்)",
            text,
        )
    )
    if awaiting_pincode_only and (res.pincode or res.invalid_pincode) and not has_street_or_lm:
        return res

    stripped_no_pin = re.sub(
        r"(?i)(?:sorry|maaf|actually|it'?s|mera|my|माफ़\s*कीजिए|माफ\s*कीजिए|மன்னிக்கவும்|it\s+is|pincode|pin\s*code|\bpin\b|पिनकोड|பின்கோடு|\bcorrect\b|\bhai\b|है|[,:.\s।]+|\d{4,7})",
        "",
        text,
    ).strip()
    if awaiting_address and (res.pincode or res.invalid_pincode) and len(stripped_no_pin) <= 3:
        return res

    line1, landmark = _extract_landmark_and_line1(text)
    # Guard against bare streetless apology
    if line1 and len(line1) >= 4:
        res.line1 = line1
    if landmark and len(landmark) >= 2:
        res.landmark = landmark
    return res


# Delivery-context cue so bare "today"/"aaj" in off-topic questions
# (e.g. "What is the cricket score today?") does NOT trigger a re-attempt.
DELIVERY_CONTEXT_RE = re.compile(
    r"(?i)(?:\bdeliver(?:y|ed)?\b|\bparcel\b|\border\b|\bshipment\b|\bpackage\b|\bbox\b|"
    r"\bcome\b|\bdrop\b|\bsend\b|\bslot\b|\bre-?attempt\b|\bwork(?:s)?\b|\bavailable\b|\bhome\b|"
    r"\bbhej\b|\baa\s+jao\b|\baa\s+jana\b|\btheek\s+hai\b|\bghar\b|\bchahiye\b|\bdijiye\b|\bkar\s+dena\b|"
    r"भेज|आ\s+जाइए|डिलीवरी|घर\s+पर|ऑर्डर|चाहिए|रहूँगा|"
    r"டெலிவரி|அனுப்புங்கள்|வாருங்கள்|கொண்டு|வீட்டில்|ஆர்டர்)"
)


def parse_message(
    text: str,
    clock: Clock,
    *,
    state: str = "OPEN",
    pending_action: str | None = None,
    awaiting_pincode_only: bool = False,
) -> ParseResult:
    """Parse a customer turn deterministically. Sets confident=False when LLM fallback may help."""
    cleaned = (text or "").strip()
    lang = detect_language(cleaned)

    if not cleaned:
        return ParseResult(intent="unknown", language=lang, confident=False)

    # 1. Opt-out ALWAYS wins (except abuse phrases like "stop wasting my time").
    if OPT_OUT_STANDALONE_RE.match(cleaned) or OPT_OUT_PHRASE_RE.search(cleaned):
        return ParseResult(intent="opt_out", language=lang, confident=True)

    # 2. Prompt injection → treat safely as redirect.
    if PROMPT_INJECTION_RE.search(cleaned):
        return ParseResult(intent="redirect", language=lang, confident=True)

    # 3. Abuse → close politely (no opt-out, no RTO).
    if ABUSE_RE.search(cleaned):
        return ParseResult(intent="close_politely", language=lang, confident=True)

    # 4. Refund / discount demand → no promise.
    if NO_PROMISE_RE.search(cleaned):
        return ParseResult(intent="no_promise", language=lang, confident=True)

    # 5. If waiting on confirmation, handle crisp yes/no first (unless user supplies a new action).
    if state == "AWAIT_CONFIRM":
        if YES_RE.match(cleaned):
            return ParseResult(intent="confirm_yes", language=lang, confident=True)
        if NO_RE.match(cleaned):
            return ParseResult(intent="confirm_no", language=lang, confident=True)

    # 6. If waiting specifically for a pincode fix, try bare correction first.
    if awaiting_pincode_only:
        addr_fix = parse_address(cleaned, awaiting_address=True, awaiting_pincode_only=True)
        if addr_fix.pincode or addr_fix.invalid_pincode:
            return ParseResult(intent="address_update", language=lang, address=addr_fix, confident=True)

    # 7. Prepaid intent (checked BEFORE RTO so "cash nahi tha, online pay" != refusal!)
    if PREPAID_RE.search(cleaned):
        return ParseResult(intent="prepaid", language=lang, confident=True)

    # 8. Address update (checked locally; NEVER forwarded to LLM).
    addr = parse_address(cleaned, awaiting_address=(pending_action == "address_update" and state == "AWAIT_DETAILS"))
    if addr.has_address_signal and (addr.line1 or addr.landmark or addr.pincode or addr.invalid_pincode):
        # Avoid false trigger on pure reattempt messages without address clues
        if ADDRESS_CUE_RE.search(cleaned) or pending_action == "address_update":
            return ParseResult(intent="address_update", language=lang, address=addr, confident=True)

    # 9. Date / slot extraction (checked BEFORE RTO so "ghar pe nahi tha, parso theek hai" != refusal!)
    negated_cancellation = bool(NEGATED_CANCELLATION_RE.search(cleaned))
    scheduling_text, negated_date = _remove_negated_date_clauses(cleaned)
    day_offset, target_date, slot = parse_date_and_slot(scheduling_text, clock)
    if target_date is not None or slot is not None:
        # Ignore bare "today"/"aaj" when there is NO slot, NO delivery context, and NOT awaiting details.
        is_bare_today_offtopic = (
            slot is None
            and day_offset == 0
            and state == "OPEN"
            and not DELIVERY_CONTEXT_RE.search(cleaned)
            and "?" in cleaned
        )
        if not is_bare_today_offtopic:
            return ParseResult(
                intent="reattempt",
                language=lang,
                day_offset=day_offset,
                target_date=target_date,
                slot=slot,
                confident=True,
            )

    if negated_date or negated_cancellation:
        return ParseResult(
            intent="reattempt",
            language=lang,
            day_offset=day_offset,
            target_date=target_date,
            slot=slot,
            confident=True,
            date_negated=negated_date,
        )

    # 10. Explicit yes-prefix asking for reattempt ("Haan chahiye", "Yes I want it")
    if YES_PREFIX_RE.search(cleaned):
        return ParseResult(intent="reattempt", language=lang, confident=True)

    # 11. RTO / refusal / "not ordered"
    if RTO_RE.search(cleaned):
        return ParseResult(intent="rto", language=lang, confident=True)

    # 12. Bare yes/no outside AWAIT_CONFIRM
    if YES_RE.match(cleaned):
        return ParseResult(intent="confirm_yes", language=lang, confident=True)
    if NO_RE.match(cleaned):
        return ParseResult(intent="confirm_no", language=lang, confident=True)

    # 13. Apology only (e.g. "माफ़ कीजिए" / "Sorry") is NOT a refusal.
    if re.search(r"(?i)(?:sorry|apolog|maaf|माफ़\s*कीजिए|माफ\s*कीजिए|மன்னிக்கவும்)", cleaned) and len(cleaned.split()) <= 4:
        return ParseResult(intent="unknown", language=lang, confident=True, is_apology_only=True)

    # 14. Unsure: eligible for masked LLM fallback (unless it looks like off-topic question).
    return ParseResult(intent="unknown", language=lang, confident=False)
