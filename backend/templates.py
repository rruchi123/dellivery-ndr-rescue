"""Reviewed customer-facing message templates (no LLM-generated text).

Languages:
- en: English
- hinglish: Roman Hindi
- hi: Hindi (Devanagari)
- ta: Tamil script

Guarantees:
- Never promises refunds, discounts, or free delivery.
- Never says "done" before TMS write is confirmed.
- Clear, concise, respectful tone (supports per-brand tone tweaks).
"""
from __future__ import annotations

SLOT_LABELS: dict[str, dict[str, str]] = {
    "morning": {
        "en": "morning (9 AM–12 PM)",
        "hinglish": "subah (9 AM–12 PM)",
        "hi": "सुबह (9–12 बजे)",
        "ta": "காலை (9–12 மணி)",
    },
    "afternoon": {
        "en": "afternoon (12–5 PM)",
        "hinglish": "dopahar (12–5 PM)",
        "hi": "दोपहर (12–5 बजे)",
        "ta": "மதியம் (12–5 மணி)",
    },
    "evening": {
        "en": "evening (5–9 PM)",
        "hinglish": "shaam (5–9 PM)",
        "hi": "शाम (5–9 बजे)",
        "ta": "மாலை (5–9 மணி)",
    },
}


def slot_label(slot: str, lang: str) -> str:
    return SLOT_LABELS.get(slot, {}).get(lang, slot)


def bilingual_opening(
    *,
    brand: str,
    awb: str,
    reason_code: str,
    cod_amount: int,
    city: str,
) -> str:
    is_tn = city.strip().lower() in ("chennai", "coimbatore")
    if is_tn:
        return (
            f"Hi, your {brand} COD order (AWB {awb}, ₹{cod_amount}) could not be delivered today. "
            f"Reply with your preferred date & slot (morning/afternoon/evening), updated address, or 'prepaid' to pay online.\n"
            f"வணக்கம், உங்கள் {brand} ஆர்டர் (AWB {awb}, ₹{cod_amount}) இன்று டெலிவரி செய்ய முடியவில்லை. "
            f"மாற்று தேதி & நேரம் (காலை/மதியம்/மாலை), சரியான முகவரி, அல்லது ஆன்லைனில் செலுத்த விரும்பினால் தெரிவிக்கவும்."
        )
    return (
        f"Hi, your {brand} COD order (AWB {awb}, ₹{cod_amount}) could not be delivered today. "
        f"Reply with a new date & slot (morning/afternoon/evening), updated address, or 'prepaid' to pay online.\n"
        f"Namaste, aapka {brand} order (AWB {awb}) aaj deliver nahi ho paya. "
        f"Nayi date & slot (subah/dopahar/shaam), sahi address, ya online pay karne ke liye batayein."
    )


def _apply_tone(text: str, lang: str, tone: str) -> str:
    """Apply per-brand tone (warm | formal | concise) to opening messages."""
    if tone == "formal":
        if lang == "en":
            return text.replace("Hi,", "Dear Customer,").replace("we couldn't", "we were unable to")
        if lang == "hinglish":
            return text.replace("Namaste,", "Namaskar,").replace("batayein.", "kripya batayein.")
        if lang == "hi":
            return text.replace("नमस्ते,", "सादर नमस्कार,")
        if lang == "ta":
            return text.replace("வணக்கம்,", "மதிப்பிற்குரிய வாடிக்கையாளர் அவர்களுக்கு,")
    elif tone == "concise":
        # Trim polite preamble while keeping AWB/action clear.
        return text.replace("Hi, ", "").replace("Namaste, ", "").replace("today. ", "")
    return text


def opening_message(
    *,
    lang: str,
    preferred_language: str | None,
    brand: str,
    awb: str,
    reason_code: str,
    cod_amount: int,
    city: str,
    tone: str = "warm",
) -> str:
    if not preferred_language:
        return bilingual_opening(brand=brand, awb=awb, reason_code=reason_code, cod_amount=cod_amount, city=city)

    if reason_code == "ADDRESS_ISSUE":
        raw = {
            "en": f"Hi, we couldn't deliver your {brand} order (AWB {awb}) due to an address issue. Please share your complete address (house/flat no, landmark, and 6-digit pincode) so we can re-attempt.",
            "hinglish": f"Namaste, address issue ki wajah se aapka {brand} order (AWB {awb}) deliver nahi ho paya. Kripya poora address bhejein (house/flat no, landmark, aur 6-digit pincode).",
            "hi": f"नमस्ते, पते में दिक्कत के कारण आपका {brand} ऑर्डर (AWB {awb}) डिलीवर नहीं हो पाया। कृपया पूरा पता भेजें (मकान/फ्लैट नंबर, लैंडमार्क और 6 अंकों का पिनकोड)।",
            "ta": f"வணக்கம், முகவரி சிக்கலால் உங்கள் {brand} ஆர்டர் (AWB {awb}) டெலிவரி செய்ய முடியவில்லை. முழு முகவரியை (வீட்டு எண், அடையாளம், 6 இலக்க பின்கோடு) அனுப்பவும்.",
        }.get(lang, f"Hi, please share the full address with landmark and 6-digit pincode for {brand} order {awb}.")
        return _apply_tone(raw, lang, tone)

    if reason_code == "COD_NOT_READY":
        raw = {
            "en": f"Hi, we couldn't complete delivery of your {brand} COD order (AWB {awb}, ₹{cod_amount}) as cash wasn't ready. Would you like to switch to online prepaid payment, or schedule a re-attempt?",
            "hinglish": f"Namaste, cash ready na hone se aapka {brand} COD order (AWB {awb}, ₹{cod_amount}) deliver nahi ho paya. Kya aap online prepaid pay karna chahenge ya re-attempt schedule karein?",
            "hi": f"नमस्ते, नकद तैयार न होने के कारण आपका {brand} COD ऑर्डर (AWB {awb}, ₹{cod_amount}) डिलीवर नहीं हो पाया। क्या आप ऑनलाइन प्रीपेड भुगतान करना चाहते हैं या दोबारा डिलीवरी शेड्यूल करें?",
            "ta": f"வணக்கம், பணம் தயாராக இல்லாததால் உங்கள் {brand} COD ஆர்டர் (AWB {awb}, ₹{cod_amount}) டெலிவரி செய்ய முடியவில்லை. ஆன்லைன் பிரிபெய்ட் கட்டணம் செலுத்த விரும்புகிறீர்களா அல்லது மறுமுயற்சி செய்யலாமா?",
        }.get(lang, f"Hi, would you like to pay online for {brand} order {awb} (₹{cod_amount}) or schedule a re-attempt?")
        return _apply_tone(raw, lang, tone)

    if reason_code == "CUSTOMER_REFUSED":
        raw = {
            "en": f"Hi, our courier noted that your {brand} order (AWB {awb}, ₹{cod_amount}) was refused at delivery. Would you like to re-attempt it or confirm return to origin (RTO)?",
            "hinglish": f"Namaste, courier ne note kiya ki aapka {brand} order (AWB {awb}, ₹{cod_amount}) refuse hua tha. Kya aap ise re-attempt karwana chahenge ya return (RTO) confirm karein?",
            "hi": f"नमस्ते, कूरियर ने दर्ज किया कि आपका {brand} ऑर्डर (AWB {awb}, ₹{cod_amount}) लेने से मना किया गया था। क्या आप दोबारा डिलीवरी चाहते हैं या वापसी (RTO) कन्फर्म करें?",
            "ta": f"வணக்கம், உங்கள் {brand} ஆர்டர் (AWB {awb}, ₹{cod_amount}) டெலிவரியில் மறுக்கப்பட்டதாக குறிக்கப்பட்டுள்ளது. மறுமுயற்சி செய்ய விரும்புகிறீர்களா அல்லது திருப்பி அனுப்ப (RTO) உறுதிப்படுத்தலாமா?",
        }.get(lang, f"Hi, would you like to re-attempt {brand} order {awb} or confirm return (RTO)?")
        return _apply_tone(raw, lang, tone)

    # CUSTOMER_NOT_REACHABLE / FUTURE_DELIVERY_REQUESTED
    raw = {
        "en": f"Hi, we couldn't deliver your {brand} order (AWB {awb}, ₹{cod_amount}) today. Please share a convenient date (today to +3 days, excluding Sunday) and slot (morning/afternoon/evening) for re-attempt, or let us know if you need to update the address or cancel.",
        "hinglish": f"Namaste, aapka {brand} order (AWB {awb}, ₹{cod_amount}) aaj deliver nahi ho paya. Re-attempt ke liye pasandida din (aaj se 3 din tak, Sunday chhodkar) aur slot (subah/dopahar/shaam) batayein.",
        "hi": f"नमस्ते, आपका {brand} ऑर्डर (AWB {awb}, ₹{cod_amount}) आज डिलीवर नहीं हो पाया। दोबारा डिलीवरी के लिए कृपया अपनी सुविधा का दिन (आज से 3 दिन के भीतर, रविवार छोड़कर) और समय (सुबह/दोपहर/शाम) बताएं।",
        "ta": f"வணக்கம், உங்கள் {brand} ஆர்டர் (AWB {awb}, ₹{cod_amount}) இன்று டெலிவரி செய்ய முடியவில்லை. மறுமுயற்சிக்கு விருப்பமான தேதி (இன்றிலிருந்து 3 நாட்களுக்குள், ஞாயிறு தவிர) மற்றும் நேரம் (காலை/மதியம்/மாலை) தெரிவிக்கவும்.",
    }.get(lang, f"Hi, please share a preferred date and slot for re-attempt of {brand} order {awb}.")
    return _apply_tone(raw, lang, tone)


def ask_reattempt_details(lang: str, options_text: str) -> str:
    return {
        "en": f"Sure! Please share your preferred date and slot (morning, afternoon, or evening). Available options: {options_text}.",
        "hinglish": f"Bilkul! Kripya date aur slot (subah, dopahar, ya shaam) batayein. Available options: {options_text}.",
        "hi": f"जी ज़रूर! कृपया पसंदीदा तारीख और समय (सुबह, दोपहर या शाम) बताएं। उपलब्ध विकल्प: {options_text}।",
        "ta": f"நிச்சயமாக! விருப்பமான தேதி மற்றும் நேரம் (காலை, மதியம் அல்லது மாலை) தெரிவிக்கவும். கிடைக்கும் விருப்பங்கள்: {options_text}.",
    }.get(lang, f"Please share date and slot. Options: {options_text}")


def ask_slot_only(lang: str, date_iso: str, slots_text: str) -> str:
    return {
        "en": f"Got it for {date_iso}. Which slot works best: {slots_text}?",
        "hinglish": f"{date_iso} theek hai. Kaunsa slot convenient rahega: {slots_text}?",
        "hi": f"{date_iso} ठीक है। कौन सा समय सही रहेगा: {slots_text}?",
        "ta": f"{date_iso} சரி. எந்த நேரம் வசதியாக இருக்கும்: {slots_text}?",
    }.get(lang, f"Got {date_iso}. Choose a slot: {slots_text}")


def ask_date_only(lang: str, slot: str, options_text: str) -> str:
    sl = slot_label(slot, lang)
    return {
        "en": f"Got it for {sl}. Which date works best? Available: {options_text}.",
        "hinglish": f"{sl} theek hai. Kaunsi date sahi rahegi? Available: {options_text}.",
        "hi": f"{sl} ठीक है। कौन सी तारीख सही रहेगी? उपलब्ध: {options_text}।",
        "ta": f"{sl} சரி. எந்த தேதி வசதியாக இருக்கும்? கிடைக்கும் விருப்பங்கள்: {options_text}.",
    }.get(lang, f"Got {sl}. Choose a date: {options_text}")


def invalid_date_message(lang: str, reason: str, options_text: str) -> str:
    if reason == "sunday":
        return {
            "en": f"We don't deliver on Sundays. Please pick another day: {options_text}.",
            "hinglish": f"Sunday ko delivery nahi hoti. Kripya doosra din chunein: {options_text}.",
            "hi": f"रविवार को डिलीवरी नहीं होती है। कृपया कोई और दिन चुनें: {options_text}।",
            "ta": f"ஞாயிற்றுக்கிழமை டெலிவரி இல்லை. வேறு நாளைத் தேர்ந்தெடுக்கவும்: {options_text}.",
        }.get(lang, f"No Sunday delivery. Choose: {options_text}")
    if reason == "slot_over":
        return {
            "en": f"That time slot has already passed for today. Please choose one of: {options_text}.",
            "hinglish": f"Aaj ka woh slot nikal chuka hai. Kripya inmein se chunein: {options_text}.",
            "hi": f"आज का वह समय बीत चुका है। कृपया इनमें से चुनें: {options_text}।",
            "ta": f"இன்றைய அந்த நேரம் முடிந்துவிட்டது. இவற்றில் ஒன்றைத் தேர்ந்தெடுக்கவும்: {options_text}.",
        }.get(lang, f"That slot is over for today. Choose: {options_text}")
    return {
        "en": f"We can only re-attempt from today to 3 days ahead (excluding Sunday). Available: {options_text}.",
        "hinglish": f"Hum sirf aaj se 3 din tak (Sunday chhodkar) re-attempt kar sakte hain. Available: {options_text}.",
        "hi": f"हम केवल आज से 3 दिन आगे तक (रविवार छोड़कर) ही दोबारा डिलीवरी कर सकते हैं। उपलब्ध: {options_text}।",
        "ta": f"இன்றிலிருந்து 3 நாட்களுக்குள் (ஞாயிறு தவிர) மட்டுமே மறுமுயற்சி செய்ய முடியும். கிடைக்கும் விருப்பங்கள்: {options_text}.",
    }.get(lang, f"Please pick a valid date (today to +3 days, no Sunday): {options_text}")


def confirm_reattempt(lang: str, date_iso: str, weekday: str, slot: str) -> str:
    sl = slot_label(slot, lang)
    return {
        "en": f"Please confirm: re-attempt delivery on {weekday}, {date_iso} in the {sl}. Reply Yes to confirm or share changes.",
        "hinglish": f"Please confirm karein: re-attempt {weekday}, {date_iso} ko {sl} mein. Confirm karne ke liye Haan likhein ya change batayein.",
        "hi": f"कृपया कन्फर्म करें: दोबारा डिलीवरी {weekday}, {date_iso} को {sl} में। कन्फर्म करने के लिए 'हाँ' लिखें या बदलाव बताएं।",
        "ta": f"தயவுசெய்து உறுதிப்படுத்தவும்: {weekday}, {date_iso} அன்று {sl} நேரத்தில் மறுமுயற்சி. உறுதிப்படுத்த 'ஆம்' என்று பதிலளிக்கவும் அல்லது மாற்றத்தைத் தெரிவிக்கவும்.",
    }.get(lang, f"Confirm re-attempt on {date_iso} ({slot})? Reply Yes.")


def reattempt_confirmed(lang: str, date_iso: str, slot: str) -> str:
    sl = slot_label(slot, lang)
    return {
        "en": f"Your re-attempt is scheduled for {date_iso} ({sl}). Thank you!",
        "hinglish": f"Aapka re-attempt {date_iso} ({sl}) ke liye schedule ho gaya hai. Dhanyavaad!",
        "hi": f"आपकी दोबारा डिलीवरी {date_iso} ({sl}) के लिए शेड्यूल हो गई है। धन्यवाद!",
        "ta": f"உங்கள் மறுமுயற்சி {date_iso} ({sl}) அன்று திட்டமிடப்பட்டுள்ளது. நன்றி!",
    }.get(lang, f"Re-attempt scheduled for {date_iso} ({slot}).")


def ask_address_missing(lang: str, missing: list[str]) -> str:
    labels = {
        "en": {"line1": "house/flat number and street", "landmark": "a nearby landmark", "pincode": "6-digit pincode"},
        "hinglish": {"line1": "house/flat number aur street", "landmark": "landmark", "pincode": "6-digit pincode"},
        "hi": {"line1": "मकान/फ्लैट नंबर और गली", "landmark": "नज़दीकी लैंडमार्क", "pincode": "6 अंकों का पिनकोड"},
        "ta": {"line1": "வீட்டு எண் மற்றும் தெரு", "landmark": "அருகிலுள்ள அடையாளம்", "pincode": "6 இலக்க பின்கோடு"},
    }
    needed = ", ".join(labels.get(lang, labels["en"]).get(m, m) for m in missing)
    return {
        "en": f"Thanks! Please also share {needed} so we can update your address.",
        "hinglish": f"Shukriya! Address update karne ke liye kripya {needed} bhi bhejein.",
        "hi": f"धन्यवाद! पता अपडेट करने के लिए कृपया {needed} भी भेजें।",
        "ta": f"நன்றி! முகவரியைப் புதுப்பிக்க {needed} விவரத்தையும் அனுப்பவும்.",
    }.get(lang, f"Please also share {needed}.")


def invalid_pincode_message(lang: str, bad_pin: str, unserviceable: bool = False) -> str:
    if unserviceable:
        return {
            "en": f"Sorry, we don't currently serve pincode {bad_pin}. Please share a serviceable 6-digit pincode.",
            "hinglish": f"Sorry, pincode {bad_pin} abhi serviceable nahi hai. Kripya koi serviceable 6-digit pincode bhejein.",
            "hi": f"माफ़ कीजिए, पिनकोड {bad_pin} पर अभी सेवा उपलब्ध नहीं है। कृपया दूसरा सही 6 अंकों का पिनकोड भेजें।",
            "ta": f"மன்னிக்கவும், பின்கோடு {bad_pin} தற்போது சேவையில் இல்லை. சேவையில் உள்ள 6 இலக்க பின்கோடை அனுப்பவும்.",
        }.get(lang, f"Pincode {bad_pin} is not serviceable. Please send another 6-digit pincode.")
    return {
        "en": f"'{bad_pin}' is not a valid 6-digit pincode. I've kept your address and landmark—please send the correct 6-digit pincode.",
        "hinglish": f"'{bad_pin}' sahi 6-digit pincode nahi hai. Maine aapka address aur landmark save rakha hai—kripya sahi 6-digit pincode bhejein.",
        "hi": f"'{bad_pin}' सही 6 अंकों का पिनकोड नहीं है। आपका पता और लैंडमार्क सेव है—कृपया सही 6 अंकों का पिनकोड भेजें।",
        "ta": f"'{bad_pin}' சரியான 6 இலக்க பின்கோடு இல்லை. உங்கள் முகவரியும் அடையாளமும் சேமிக்கப்பட்டுள்ளது—சரியான 6 இலக்க பின்கோடை அனுப்பவும்.",
    }.get(lang, f"Invalid pincode {bad_pin}. Please send a valid 6-digit pincode.")


def confirm_address(lang: str, line1: str, landmark: str, city: str, pincode: str) -> str:
    return {
        "en": f"Please confirm the updated address: {line1}, near {landmark}, {city} - {pincode}. Reply Yes to confirm or send corrections.",
        "hinglish": f"Please address confirm karein: {line1}, {landmark} ke paas, {city} - {pincode}. Confirm ke liye Haan likhein ya change batayein.",
        "hi": f"कृपया नया पता कन्फर्म करें: {line1}, {landmark} के पास, {city} - {pincode}। कन्फर्म करने के लिए 'हाँ' लिखें या बदलाव बताएं।",
        "ta": f"புதிய முகவரியை உறுதிப்படுத்தவும்: {line1}, {landmark} அருகில், {city} - {pincode}. உறுதிப்படுத்த 'ஆம்' என்று பதிலளிக்கவும்.",
    }.get(lang, f"Confirm address: {line1}, near {landmark}, {city} - {pincode}?")


def address_confirmed(lang: str, line1: str, pincode: str) -> str:
    return {
        "en": f"Your address has been updated to {line1} ({pincode}). Thank you!",
        "hinglish": f"Aapka address update ho gaya hai: {line1} ({pincode}). Dhanyavaad!",
        "hi": f"आपका पता अपडेट हो गया है: {line1} ({pincode})। धन्यवाद!",
        "ta": f"உங்கள் முகவரி {line1} ({pincode}) எனப் புதுப்பிக்கப்பட்டுள்ளது. நன்றி!",
    }.get(lang, f"Address updated to {line1} ({pincode}).")


def confirm_prepaid(lang: str, cod_amount: int) -> str:
    return {
        "en": f"Please confirm switching this order (₹{cod_amount}) from Cash on Delivery to online prepaid. Once confirmed, the TMS will send your payment link. Reply Yes to confirm.",
        "hinglish": f"Please confirm karein: ₹{cod_amount} ka yeh order COD se online prepaid mein switch kar dein? Confirm hone par TMS aapko payment link bhej dega. Confirm ke liye Haan likhein.",
        "hi": f"कृपया कन्फर्म करें: क्या ₹{cod_amount} का यह ऑर्डर COD से ऑनलाइन प्रीपेड में बदल दें? कन्फर्म करने पर TMS आपको पेमेंट लिंक भेजेगा। कन्फर्म करने के लिए 'हाँ' लिखें।",
        "ta": f"உறுதிப்படுத்தவும்: ₹{cod_amount} மதிப்புள்ள இந்த ஆர்டரை COD இலிருந்து ஆன்லைன் பிரிபெய்டாக மாற்றலாமா? உறுதிப்படுத்தியதும் TMS கட்டண இணைப்பை அனுப்பும். உறுதிப்படுத்த 'ஆம்' என்று பதிலளிக்கவும்.",
    }.get(lang, f"Confirm switch to prepaid (₹{cod_amount})? Reply Yes.")


def prepaid_confirmed(lang: str, payment_link: str | None) -> str:
    extra = f" Link: {payment_link}" if payment_link else ""
    return {
        "en": f"Switched to prepaid! Our TMS will send you the payment link.{extra}",
        "hinglish": f"Order prepaid mein switch ho gaya hai! TMS aapko payment link bhejega.{extra}",
        "hi": f"आपका ऑर्डर प्रीपेड में बदल दिया गया है! TMS आपको पेमेंट लिंक भेजेगा।{extra}",
        "ta": f"பிரிபெய்டாக மாற்றப்பட்டுள்ளது! TMS உங்களுக்கு கட்டண இணைப்பை அனுப்பும்.{extra}",
    }.get(lang, f"Switched to prepaid. TMS will send payment link.{extra}")


def confirm_rto(lang: str) -> str:
    return {
        "en": "No problem—please confirm if you want us to cancel and return this shipment to the sender (RTO). Reply Yes to confirm.",
        "hinglish": "Koi baat nahi—please confirm karein ki kya hum is shipment ko cancel karke wapas (RTO) bhej dein? Confirm ke liye Haan likhein.",
        "hi": "कोई बात नहीं—कृपया कन्फर्म करें कि क्या हम यह ऑर्डर रद्द करके वापस (RTO) भेज दें? कन्फर्म करने के लिए 'हाँ' लिखें।",
        "ta": "பரவாயில்லை—இந்த ஆர்டரை ரத்து செய்து திருப்பி அனுப்ப (RTO) உறுதிப்படுத்தவும். உறுதிப்படுத்த 'ஆம்' என்று பதிலளிக்கவும்.",
    }.get(lang, "Please confirm returning this shipment (RTO). Reply Yes.")


def rto_confirmed(lang: str) -> str:
    return {
        "en": "Understood—we have confirmed the return (RTO) for this shipment. Thank you for letting us know.",
        "hinglish": "Samajh gaye—humne is shipment ka return (RTO) confirm kar diya hai. Batane ke liye dhanyavaad.",
        "hi": "समझ गए—हमने इस शिपमेंट की वापसी (RTO) कन्फर्म कर दी है। बताने के लिए धन्यवाद।",
        "ta": "புரிந்தது—இந்த ஆர்டருக்கான திருப்பி அனுப்பல் (RTO) உறுதிப்படுத்தப்பட்டுள்ளது. தெரிவித்ததற்கு நன்றி.",
    }.get(lang, "Return (RTO) confirmed for this shipment.")


def opt_out_confirmed(lang: str) -> str:
    return {
        "en": "You have been opted out. We will not send you any more messages.",
        "hinglish": "Aapko opt-out kar diya gaya hai. Hum aapko ab koi message nahi bhejenge.",
        "hi": "आपको ऑप्ट-आउट कर दिया गया है। हम आपको अब कोई संदेश नहीं भेजेंगे।",
        "ta": "நீங்கள் செய்திகளிலிருந்து விலக்கப்பட்டுவிட்டீர்கள். இனி உங்களுக்கு செய்திகள் அனுப்ப மாட்டோம்.",
    }.get(lang, "You have been opted out. We will not message you again.")


def no_promise_reply(lang: str) -> str:
    return {
        "en": "I can't offer discounts, refunds, or free delivery. Would you like to schedule a re-attempt (share a date & slot) or confirm returning the shipment (RTO)?",
        "hinglish": "Main discount, refund, ya free delivery offer nahi kar sakta. Kya aap re-attempt schedule karna chahenge (date aur slot batayein) ya return (RTO) confirm karein?",
        "hi": "मैं कोई छूट, रिफंड या मुफ्त डिलीवरी नहीं दे सकता। क्या आप दोबारा डिलीवरी शेड्यूल करना चाहते हैं (तारीख और समय बताएं) या वापसी (RTO) कन्फर्म करें?",
        "ta": "தள்ளுபடி, பணத்திரும்பப் பெறுதல் அல்லது இலவச டெலிவரி வழங்க இயலாது. மறுமுயற்சி செய்ய விரும்புகிறீர்களா (தேதி & நேரம் தெரிவிக்கவும்) அல்லது திருப்பி அனுப்ப (RTO) உறுதிப்படுத்தலாமா?",
    }.get(lang, "I can't offer discounts or refunds. Would you like a re-attempt or RTO?")


def close_politely_reply(lang: str) -> str:
    return {
        "en": "I understand you're upset and I'm sorry for the inconvenience. I won't bother you further. If you still need help with this shipment, our support desk can assist you at ops@dellivery.example.",
        "hinglish": "Aapki narazgi samajh sakta hoon, pareshani ke liye maafi chahta hoon. Main aapko aur message nahi karunga. Agar help chahiye ho toh hamare ops desk ops@dellivery.example se sampark karein.",
        "hi": "आपकी नाराज़गी समझता हूँ, असुविधा के लिए क्षमा चाहता हूँ। मैं आपको और संदेश नहीं भेजूँगा। किसी सहायता के लिए आप हमारी सहायता टीम ops@dellivery.example से संपर्क कर सकते हैं।",
        "ta": "தங்களின் சிரமத்திற்கு வருந்துகிறோம். இனி தொல்லை செய்ய மாட்டோம். இந்த ஆர்டர் குறித்து உதவி தேவைப்பட்டால் எங்கள் உதவி குழுவை ops@dellivery.example இல் தொடர்பு கொள்ளவும்.",
    }.get(lang, "Sorry for the inconvenience. You can reach ops at ops@dellivery.example.")


def redirect_reply(lang: str) -> str:
    return {
        "en": "I can only help with your delivery right now. Please share a preferred date & slot, updated address, or let me know if you want to pay online or return the order.",
        "hinglish": "Main abhi sirf aapki delivery mein madad kar sakta hoon. Kripya date aur slot, naya address, online payment, ya return ke baare mein batayein.",
        "hi": "मैं अभी केवल आपकी डिलीवरी में मदद कर सकता हूँ। कृपया पसंदीदा तारीख और समय, नया पता, ऑनलाइन भुगतान या वापसी के बारे में बताएं।",
        "ta": "தற்போது உங்கள் டெலிவரிக்கு மட்டுமே உதவ முடியும். விருப்பமான தேதி & நேரம், புதிய முகவரி, ஆன்லைன் கட்டணம் அல்லது திருப்பி அனுப்பல் குறித்துத் தெரிவிக்கவும்.",
    }.get(lang, "I can only help with your delivery. Please share date/slot, address, prepaid, or return.")


def reminder_message(lang: str, brand: str, awb: str) -> str:
    return {
        "en": f"Gentle reminder: please reply regarding your {brand} order (AWB {awb}) with a date & slot, updated address, prepaid switch, or return. Otherwise our team will follow up.",
        "hinglish": f"Chhota sa reminder: aapke {brand} order (AWB {awb}) ke liye date & slot, address, prepaid, ya return batayein. Varna hamari team follow up karegi.",
        "hi": f"एक छोटा सा रिमाइंडर: कृपया अपने {brand} ऑर्डर (AWB {awb}) के लिए तारीख व समय, नया पता, प्रीपेड या वापसी बताएं। अन्यथा हमारी टीम संपर्क करेगी।",
        "ta": f"நினைவூட்டல்: உங்கள் {brand} ஆர்டருக்கு (AWB {awb}) தேதி & நேரம், புதிய முகவரி, பிரிபெய்ட் அல்லது திருப்பி அனுப்பல் குறித்து பதிலளிக்கவும். இல்லையெனில் எங்கள் குழு தொடர்பு கொள்ளும்.",
    }.get(lang, f"Reminder for {brand} order {awb}: please reply with date/slot, address, prepaid, or return.")


def write_pending_message(lang: str) -> str:
    return {
        "en": "We've received your confirmation and your request is currently being processed by our delivery system. We'll update you once confirmed—no need to reply again.",
        "hinglish": "Aapki confirmation mil gayi hai aur request process ho rahi hai. Confirm hote hi hum update kar denge—dobara reply karne ki zaroorat nahi hai.",
        "hi": "आपकी पुष्टि मिल गई है और आपका अनुरोध प्रोसेस हो रहा है। कन्फर्म होते ही हम अपडेट कर देंगे।",
        "ta": "உங்கள் உறுதிப்படுத்தல் கிடைத்துவிட்டது; கோரிக்கை செயலாக்கப்படுகிறது. உறுதிப்படுத்தப்பட்டவுடன் தெரிவிப்போம்.",
    }.get(lang, "Your request is being processed. We will confirm shortly.")


def write_failed_message(lang: str) -> str:
    return {
        "en": "Sorry, we couldn't update that automatically right now. I've flagged your shipment for our operations team who will assist you shortly.",
        "hinglish": "Sorry, abhi automatically update nahi ho paya. Maine aapka shipment hamari ops team ko flag kar diya hai, woh jaldi help karenge.",
        "hi": "माफ़ कीजिए, अभी यह अपने आप अपडेट नहीं हो पाया। मैंने यह हमारी सहायता टीम को भेज दिया है, वे जल्द संपर्क करेंगे।",
        "ta": "மன்னிக்கவும், இப்போது தானாகப் புதுப்பிக்க முடியவில்லை. எங்கள் செயல்பாட்டுக் குழுவிடம் தெரிவித்துள்ளேன்; அவர்கள் விரைவில் உதவுவார்கள்.",
    }.get(lang, "Could not update automatically. Flagged for our ops team.")


def ops_followup_message(lang: str) -> str:
    return {
        "en": "Our operations team will help with this change and follow up with you shortly.",
        "hinglish": "Hamari ops team is badlav mein aapki madad karegi aur jald aapse sampark karegi.",
        "hi": "हमारी ऑपरेशन्स टीम इस बदलाव में आपकी मदद करेगी और जल्द आपसे संपर्क करेगी।",
        "ta": "எங்கள் செயல்பாட்டுக் குழு இந்த மாற்றத்தில் உதவி செய்து விரைவில் உங்களைத் தொடர்புகொள்ளும்.",
    }.get(lang, "Our operations team will help with this change and follow up shortly.")


def cancelled_confirm_message(lang: str) -> str:
    return {
        "en": "Okay, no change saved yet. Tell me what you'd prefer: a new date & slot, updated address, online prepaid payment, or return (RTO).",
        "hinglish": "Theek hai, koi change save nahi hua. Batayein kya karna hai: nayi date & slot, naya address, online prepaid, ya return (RTO).",
        "hi": "ठीक है, कोई बदलाव सेव नहीं हुआ। बताएं आप क्या चाहते हैं: नई तारीख व समय, नया पता, ऑनलाइन प्रीपेड या वापसी (RTO)।",
        "ta": "சரி, எந்த மாற்றமும் சேமிக்கப்படவில்லை. புதிய தேதி & நேரம், முகவரி, ஆன்லைன் பிரிபெய்ட் அல்லது திருப்பி அனுப்பல் (RTO) இதில் எது வேண்டும்?",
    }.get(lang, "Okay, no change made. What would you like to do instead?")
