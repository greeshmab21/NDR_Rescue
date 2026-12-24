"""Customer-facing messages in English, Hinglish, Hindi (Devanagari) and Tamil script.\n\nEvery message that commits the customer to something comes from here, never\nfrom an LLM, so wording is reviewed once and no promise can slip in.\n"""
from __future__ import annotations

from datetime import date

DAY_NAMES = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hinglish": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}
MONTHS = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hinglish": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    "ta": ["ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்", "நவம்பர்", "டிசம்பர்"],
}
SLOT_NAMES = {
    "en": {"morning": "morning (9 am to 12 pm)", "afternoon": "afternoon (12 to 4 pm)", "evening": "evening (4 to 8 pm)"},
    "hinglish": {"morning": "subah (9 se 12)", "afternoon": "dopahar (12 se 4)", "evening": "shaam (4 se 8)"},
    "hi": {"morning": "सुबह (9 से 12)", "afternoon": "दोपहर (12 से 4)", "evening": "शाम (4 से 8)"},
    "ta": {"morning": "காலை (9 முதல் 12)", "afternoon": "மதியம் (12 முதல் 4)", "evening": "மாலை (4 முதல் 8)"},
}


def fmt_date(d: date, lang: str) -> str:
    lang = lang if lang in DAY_NAMES else "en"
    return f"{DAY_NAMES[lang][d.weekday()]}, {d.day} {MONTHS[lang][d.month - 1]}"


def fmt_slot(slot: str, lang: str) -> str:
    return SLOT_NAMES.get(lang, SLOT_NAMES["en"])[slot]


NEAR = {"en": "{line1}, near {lm}", "hinglish": "{line1}, {lm} ke paas", "hi": "{line1}, {lm} के पास", "ta": "{line1}, {lm} அருகில்"}


def fmt_address(line1: str, landmark: str | None, city: str | None, pin: str, lang: str) -> str:
    base = NEAR.get(lang, NEAR["en"]).format(line1=line1, lm=landmark) if landmark else line1
    return ", ".join(x for x in (base, f"{city or ''} {pin}".strip()) if x)


def fmt_options(dates: list[date], lang: str) -> str:
    return ", ".join(fmt_date(d, lang) for d in dates)


def fmt_menu(dates: list[date], lang: str) -> str:
    return "\n".join(f"{i}. {fmt_date(d, lang)}" for i, d in enumerate(dates, 1))


def fmt_slot_menu(lang: str, slots: tuple | list = ("morning", "afternoon", "evening")) -> str:
    names = SLOT_NAMES.get(lang, SLOT_NAMES["en"])
    return "\n".join(f"{i}. {names[s]}" for i, s in enumerate(slots, 1))


T: dict[str, dict[str, str]] = {
    # ---------------------------------------------------------------- openers
    "open_CUSTOMER_NOT_REACHABLE": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). Our courier couldn't reach you today. What would you like to do?\n1. Get it delivered on a new date\n2. Cancel the order\nReply 1 or 2.",
        "hinglish": "Namaste {name}, Dellivery se baat kar rahe hain, aapke {brand} order ({item}) ke baare mein. Aaj courier aap tak nahi pahunch paya. Aap kya karna chahenge?\n1. Nayi date par delivery\n2. Order cancel karna\n1 ya 2 likhiye.",
        "hi": "नमस्ते {name}, हम Dellivery से हैं, आपके {brand} ऑर्डर ({item}) के बारे में। आज कूरियर आप तक नहीं पहुँच पाया। आप क्या करना चाहेंगे?\n1. नई तारीख पर डिलीवरी\n2. ऑर्डर रद्द करना\n1 या 2 लिखिए।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery-யிலிருந்து பேசுகிறோம். இன்று எங்கள் கூரியர் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. என்ன செய்ய விரும்புகிறீர்கள்?\n1. புதிய தேதியில் டெலிவரி\n2. ஆர்டரை ரத்து செய்யவும்\n1 அல்லது 2 என பதில் அனுப்புங்கள்.",
    },
    "open_FUTURE_DELIVERY_REQUESTED": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). You asked us to come later. What would you like to do?\n1. Pick a new delivery date (up to {last_day})\n2. Cancel the order\nReply 1 or 2.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({item}) ke liye. Aapne baad mein delivery ke liye kaha tha. Aap kya karna chahenge?\n1. Nayi delivery date chunna ({last_day} tak)\n2. Order cancel karna\n1 ya 2 likhiye.",
        "hi": "नमस्ते {name}, Dellivery से, आपके {brand} ऑर्डर ({item}) के लिए। आपने बाद में डिलीवरी के लिए कहा था। आप क्या करना चाहेंगे?\n1. नई डिलीवरी तारीख चुनना ({last_day} तक)\n2. ऑर्डर रद्द करना\n1 या 2 लिखिए।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery. பிறகு வரச் சொன்னீர்கள். என்ன செய்ய விரும்புகிறீர்கள்?\n1. புதிய டெலிவரி தேதியைத் தேர்ந்தெடுக்கவும் ({last_day} வரை)\n2. ஆர்டரை ரத்து செய்யவும்\n1 அல்லது 2 என பதில் அனுப்புங்கள்.",
    },
    "open_ADDRESS_ISSUE": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). Our courier couldn't find your address. Please send your full address with house or flat number, a nearby landmark and the 6-digit pincode.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({item}) ke liye. Courier ko aapka address nahi mila. Please poora address bhejiye: ghar/flat number, paas ka landmark aur 6 digit pincode.",
        "hi": "नमस्ते {name}, Dellivery से, आपके {brand} ऑर्डर ({item}) के लिए। कूरियर को आपका पता नहीं मिला। कृपया पूरा पता भेजिए: मकान/फ़्लैट नंबर, पास का कोई लैंडमार्क और 6 अंकों का पिनकोड।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery. எங்கள் கூரியருக்கு உங்கள் முகவரி கிடைக்கவில்லை. வீடு/பிளாட் எண், அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோடுடன் முழு முகவரியை அனுப்புங்கள்.",
    },
    "open_CUSTOMER_REFUSED": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). Our courier noted that the parcel was not accepted. Could you tell us what happened? What would you like to do?\n1. Get it delivered on a new date\n2. Cancel the order\nReply 1 or 2.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({item}) ke liye. Courier ke hisaab se parcel accept nahi hua. Kya hua tha, batayenge? Aap kya karna chahenge?\n1. Nayi date par delivery\n2. Order cancel karna\n1 ya 2 likhiye.",
        "hi": "नमस्ते {name}, Dellivery से, आपके {brand} ऑर्डर ({item}) के लिए। कूरियर के अनुसार पार्सल स्वीकार नहीं हुआ। क्या हुआ था, बताएँगे? आप क्या करना चाहेंगे?\n1. नई तारीख पर डिलीवरी\n2. ऑर्डर रद्द करना\n1 या 2 लिखिए।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery. பார்சல் ஏற்றுக்கொள்ளப்படவில்லை என்று கூரியர் குறிப்பிட்டுள்ளார். என்ன நடந்தது என்று சொல்ல முடியுமா? என்ன செய்ய விரும்புகிறீர்கள்?\n1. புதிய தேதியில் டெலிவரி\n2. ஆர்டரை ரத்து செய்யவும்\n1 அல்லது 2 என பதில் அனுப்புங்கள்.",
    },
    "open_COD_NOT_READY": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, ₹{cod} cash on delivery). Our courier couldn't collect the cash today. What would you like to do?\n1. Pay online now (we'll send a payment link)\n2. Get it delivered on a new date and pay cash\n3. Cancel the order\nReply 1, 2 or 3.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({item}, ₹{cod} COD) ke liye. Aaj cash collect nahi ho paya. Aap kya karna chahenge?\n1. Abhi online pay (hum payment link bhejenge)\n2. Nayi date par delivery, cash payment\n3. Order cancel karna\n1, 2 ya 3 likhiye.",
        "hi": "नमस्ते {name}, Dellivery से, आपके {brand} ऑर्डर ({item}, ₹{cod} कैश ऑन डिलीवरी) के लिए। आज नकद नहीं मिल पाया। आप क्या करना चाहेंगे?\n1. अभी ऑनलाइन भुगतान (हम पेमेंट लिंक भेजेंगे)\n2. नई तारीख पर डिलीवरी, नकद भुगतान\n3. ऑर्डर रद्द करना\n1, 2 या 3 लिखिए।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}, ₹{cod} கேஷ் ஆன் டெலிவரி) பற்றி Dellivery. இன்று பணம் பெற முடியவில்லை. என்ன செய்ய விரும்புகிறீர்கள்?\n1. இப்போது ஆன்லைனில் செலுத்துங்கள் (பேமெண்ட் லிங்க் அனுப்புவோம்)\n2. புதிய தேதியில் டெலிவரி, பணமாகச் செலுத்துதல்\n3. ஆர்டரை ரத்து செய்யவும்\n1, 2 அல்லது 3 என பதில் அனுப்புங்கள்.",
    },
    # ------------------------------------------------------------ re-attempt
    "ask_day_slot": {
        "en": "Which day should we deliver? Reply with a number:\n{options}",
        "hinglish": "Kis din deliver karein? Number likhiye:\n{options}",
        "hi": "किस दिन डिलीवर करें? नंबर लिखिए:\n{options}",
        "ta": "எந்த நாள் டெலிவரி செய்யலாம்? எண்ணை அனுப்புங்கள்:\n{options}",
    },
    "ask_slot": {
        "en": "{date}. What time suits you? Reply with a number:\n{slots}",
        "hinglish": "{date}. Kaunsa time theek rahega? Number likhiye:\n{slots}",
        "hi": "{date}। कौन सा समय ठीक रहेगा? नंबर लिखिए:\n{slots}",
        "ta": "{date}. எந்த நேரம் வசதி? எண்ணை அனுப்புங்கள்:\n{slots}",
    },
    "ask_day": {
        "en": "Which day for the {slot} slot? Reply with a number:\n{options}",
        "hinglish": "{slot} ke liye kaunsa din? Number likhiye:\n{options}",
        "hi": "{slot} के लिए कौन सा दिन? नंबर लिखिए:\n{options}",
        "ta": "{slot} நேரத்திற்கு எந்த நாள்? எண்ணை அனுப்புங்கள்:\n{options}",
    },
    "date_sunday": {
        "en": "We don't deliver on Sundays. The next day we can come is {date}. Shall we come on {date}, {slot}?",
        "hinglish": "Sunday ko delivery nahi hoti. Agla din {date} hai. Kya {date}, {slot} aa jayein?",
        "hi": "रविवार को डिलीवरी नहीं होती। अगला दिन {date} है। क्या {date}, {slot} आ जाएँ?",
        "ta": "ஞாயிற்றுக்கிழமை டெலிவரி இல்லை. அடுத்த நாள் {date}. {date}, {slot} வரலாமா?",
    },
    "date_out_of_range": {
        "en": "Sorry, we can only re-deliver up to 3 days ahead. Please pick a day:\n{options}",
        "hinglish": "Sorry, hum sirf agle 3 din mein deliver kar sakte hain. Din chuniye:\n{options}",
        "hi": "माफ़ कीजिए, हम सिर्फ़ अगले 3 दिनों में डिलीवर कर सकते हैं। दिन चुनिए:\n{options}",
        "ta": "மன்னிக்கவும், அடுத்த 3 நாட்களுக்குள் மட்டுமே டெலிவரி செய்ய முடியும். ஒரு நாளைத் தேர்ந்தெடுங்கள்:\n{options}",
    },
    "confirm_reattempt": {
        "en": "To confirm: we'll deliver your {brand} order on {date}, {slot}. Is that correct?",
        "hinglish": "Confirm kar dein: aapka {brand} order {date}, {slot} deliver hoga. Sahi hai?",
        "hi": "पुष्टि कर दें: आपका {brand} ऑर्डर {date}, {slot} डिलीवर होगा। सही है?",
        "ta": "உறுதிப்படுத்துகிறோம்: உங்கள் {brand} ஆர்டர் {date}, {slot} டெலிவரி செய்யப்படும். சரியா?",
    },
    "reattempt_done": {
        "en": "Done. Your delivery is booked for {date}, {slot}. Please keep your phone on. Thank you!",
        "hinglish": "Ho gaya. Aapki delivery {date}, {slot} book ho gayi hai. Phone on rakhiyega. Dhanyavaad!",
        "hi": "हो गया। आपकी डिलीवरी {date}, {slot} बुक हो गई है। कृपया फ़ोन चालू रखें। धन्यवाद!",
        "ta": "முடிந்தது. உங்கள் டெலிவரி {date}, {slot} பதிவு செய்யப்பட்டது. போனை ஆன் செய்து வைத்திருங்கள். நன்றி!",
    },
    # --------------------------------------------------------------- address
    "ask_address": {
        "en": "Please send your full address: house or flat number and street, a nearby landmark, and the 6-digit pincode.",
        "hinglish": "Please poora address bhejiye: ghar/flat number aur gali, paas ka landmark, aur 6 digit pincode.",
        "hi": "कृपया पूरा पता भेजिए: मकान/फ़्लैट नंबर और गली, पास का लैंडमार्क, और 6 अंकों का पिनकोड।",
        "ta": "முழு முகவரியை அனுப்புங்கள்: வீடு/பிளாட் எண் மற்றும் தெரு, அருகிலுள்ள அடையாளம், 6 இலக்க பின்கோடு.",
    },
    "ask_line1": {
        "en": "Thanks. What is the house or flat number and street?",
        "hinglish": "Shukriya. Ghar/flat number aur gali ka naam kya hai?",
        "hi": "धन्यवाद। मकान/फ़्लैट नंबर और गली का नाम क्या है?",
        "ta": "நன்றி. வீடு/பிளாட் எண் மற்றும் தெருவின் பெயர் என்ன?",
    },
    "ask_landmark": {
        "en": "Thanks. Is there a landmark near your home, like a shop, ATM, temple or school?",
        "hinglish": "Shukriya. Ghar ke paas koi landmark hai? Jaise dukaan, ATM, mandir ya school.",
        "hi": "धन्यवाद। घर के पास कोई लैंडमार्क है? जैसे दुकान, एटीएम, मंदिर या स्कूल।",
        "ta": "நன்றி. வீட்டுக்கு அருகில் ஏதாவது அடையாளம் உள்ளதா? கடை, ATM, கோயில் அல்லது பள்ளி போல.",
    },
    "ask_pincode": {
        "en": "Thanks. What is the 6-digit pincode?",
        "hinglish": "Shukriya. 6 digit pincode kya hai?",
        "hi": "धन्यवाद। 6 अंकों का पिनकोड क्या है?",
        "ta": "நன்றி. 6 இலக்க பின்கோடு என்ன?",
    },
    "ask_street": {
        "en": "Thanks. And the street or area name?",
        "hinglish": "Shukriya. Aur gali ya area ka naam?",
        "hi": "धन्यवाद। और गली या इलाके का नाम?",
        "ta": "நன்றி. தெரு அல்லது பகுதியின் பெயர்?",
    },
    "ask_city": {
        "en": "Thanks. Which city is this address in?",
        "hinglish": "Shukriya. Yeh address kis sheher mein hai?",
        "hi": "धन्यवाद। यह पता किस शहर में है?",
        "ta": "நன்றி. இந்த முகவரி எந்த நகரத்தில் உள்ளது?",
    },
    "addr_fix_menu": {
        "en": "1. House number and street\n2. Landmark\n3. Pincode\n4. City\n5. Send the full address again",
        "hinglish": "1. Ghar number aur gali\n2. Landmark\n3. Pincode\n4. Sheher\n5. Poora address dobara",
        "hi": "1. मकान नंबर और गली\n2. लैंडमार्क\n3. पिनकोड\n4. शहर\n5. पूरा पता दोबारा",
        "ta": "1. வீட்டு எண் மற்றும் தெரு\n2. அடையாளம்\n3. பின்கோடு\n4. நகரம்\n5. முழு முகவரியை மீண்டும்",
    },
    "address_handoff": {
        "en": "Sorry for the trouble. I've asked a member of our team to contact you and take the address.",
        "hinglish": "Takleef ke liye maafi. Hamari team ka koi member aapse sampark karke address le lega.",
        "hi": "असुविधा के लिए माफ़ी। हमारी टीम का कोई सदस्य आपसे संपर्क करके पता ले लेगा।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். எங்கள் குழுவில் ஒருவர் உங்களைத் தொடர்புகொண்டு முகவரியைப் பெறுவார்.",
    },
    "pincode_invalid": {
        "en": "{pin} doesn't look like a valid pincode. Indian pincodes have 6 digits. Could you check and send it again?",
        "hinglish": "{pin} sahi pincode nahi lag raha. Pincode 6 digit ka hota hai. Ek baar check karke dobara bhejiye?",
        "hi": "{pin} सही पिनकोड नहीं लग रहा। पिनकोड 6 अंकों का होता है। एक बार जाँचकर दोबारा भेजिए?",
        "ta": "{pin} சரியான பின்கோடு போல் தெரியவில்லை. பின்கோடு 6 இலக்கங்கள் கொண்டது. சரிபார்த்து மீண்டும் அனுப்புங்கள்?",
    },
    "pincode_unserviceable": {
        "en": "Sorry, we don't deliver to pincode {pin}. Could you check the pincode? If it's correct, our team will contact you about other options.",
        "hinglish": "Sorry, pincode {pin} par hum deliver nahi karte. Pincode ek baar check karenge? Agar sahi hai toh hamari team aapse baat karegi.",
        "hi": "माफ़ कीजिए, पिनकोड {pin} पर हम डिलीवर नहीं करते। पिनकोड एक बार जाँचेंगे? अगर सही है तो हमारी टीम आपसे बात करेगी।",
        "ta": "மன்னிக்கவும், {pin} பின்கோடுக்கு நாங்கள் டெலிவரி செய்வதில்லை. பின்கோடை சரிபார்க்க முடியுமா? சரியென்றால் எங்கள் குழு உங்களைத் தொடர்பு கொள்ளும்.",
    },
    "confirm_address": {
        "en": "To confirm, the new address is: {addr}. Is that correct?",
        "hinglish": "Confirm kar dein, naya address: {addr}. Sahi hai?",
        "hi": "पुष्टि कर दें, नया पता: {addr}। सही है?",
        "ta": "உறுதிப்படுத்துகிறோம், புதிய முகவரி: {addr}. சரியா?",
    },
    "ask_cod_choice": {
        "en": "Would you like to pay online (we'll send a link), or pick a new day and time to pay in cash?",
        "hinglish": "Aap online pay karna chahenge (hum link bhejenge), ya cash ke liye naya din aur time chunenge?",
        "hi": "क्या आप ऑनलाइन भुगतान करना चाहेंगे (हम लिंक भेजेंगे), या नकद के लिए नया दिन और समय चुनेंगे?",
        "ta": "ஆன்லைனில் செலுத்த விரும்புகிறீர்களா (லிங்க் அனுப்புவோம்), அல்லது பணமாகச் செலுத்த புதிய நாள், நேரம் தேர்ந்தெடுக்கிறீர்களா?",
    },
    "prepaid_unavailable": {
        "en": "Online payment isn't available for this order, sorry. We can come again on another day to collect cash. Which day? Reply with a number:\n{options}",
        "hinglish": "Is order ke liye online payment available nahi hai, maaf kijiye. Hum cash ke liye dobara aa sakte hain. Kis din? Number likhiye:\n{options}",
        "hi": "इस ऑर्डर के लिए ऑनलाइन भुगतान उपलब्ध नहीं है, माफ़ कीजिए। हम नकद के लिए दोबारा आ सकते हैं। किस दिन? नंबर लिखिए:\n{options}",
        "ta": "இந்த ஆர்டருக்கு ஆன்லைன் கட்டணம் இல்லை, மன்னிக்கவும். பணம் பெற மீண்டும் வரலாம். எந்த நாள்? எண்ணை அனுப்புங்கள்:\n{options}",
    },
    "address_done_offer_slot": {
        "en": "Address updated. Would you like to pick a delivery day? Reply with a number:\n{options}",
        "hinglish": "Address update ho gaya. Kya aap delivery ka din chunna chahenge? Number likhiye:\n{options}",
        "hi": "पता अपडेट हो गया। क्या आप डिलीवरी का दिन चुनना चाहेंगे? नंबर लिखिए:\n{options}",
        "ta": "முகவரி புதுப்பிக்கப்பட்டது. டெலிவரி நாளைத் தேர்ந்தெடுக்க விரும்புகிறீர்களா? எண்ணை அனுப்புங்கள்:\n{options}",
    },
    # ------------------------------------------------------------ RTO / prepaid
    "confirm_rto": {
        "en": "Understood. Just to confirm: you don't want this {brand} order and we should return it to the seller. Is that correct?",
        "hinglish": "Samajh gaye. Confirm kar dein: aapko yeh {brand} order nahi chahiye aur hum ise seller ko wapas bhej dein. Sahi hai?",
        "hi": "समझ गए। पुष्टि कर दें: आपको यह {brand} ऑर्डर नहीं चाहिए और हम इसे विक्रेता को वापस भेज दें। सही है?",
        "ta": "புரிந்தது. உறுதிப்படுத்துகிறோம்: இந்த {brand} ஆர்டர் உங்களுக்கு வேண்டாம், அதை விற்பனையாளருக்குத் திருப்பி அனுப்ப வேண்டும். சரியா?",
    },
    "rto_done": {
        "en": "Done. The parcel will go back to the seller and you won't be charged. Thank you for letting us know.",
        "hinglish": "Ho gaya. Parcel seller ko wapas jayega, aapko kuch pay nahi karna. Batane ke liye shukriya.",
        "hi": "हो गया। पार्सल विक्रेता को वापस जाएगा, आपको कुछ भुगतान नहीं करना है। बताने के लिए धन्यवाद।",
        "ta": "முடிந்தது. பார்சல் விற்பனையாளருக்குத் திருப்பி அனுப்பப்படும், நீங்கள் எதுவும் செலுத்த வேண்டியதில்லை. தெரிவித்ததற்கு நன்றி.",
    },
    "confirm_prepaid": {
        "en": "Sure. We'll switch your order to online payment (₹{cod}) and send you a payment link. Shall we go ahead?",
        "hinglish": "Bilkul. Aapka order online payment (₹{cod}) mein badal dete hain aur payment link bhej dete hain. Kar dein?",
        "hi": "ज़रूर। आपका ऑर्डर ऑनलाइन भुगतान (₹{cod}) में बदल देते हैं और पेमेंट लिंक भेज देते हैं। कर दें?",
        "ta": "சரி. உங்கள் ஆர்டரை ஆன்லைன் கட்டணத்திற்கு (₹{cod}) மாற்றி, பேமெண்ட் லிங்க் அனுப்புகிறோம். தொடரலாமா?",
    },
    "prepaid_done": {
        "en": "Done. Pay here: {link}. Once it's paid, the courier will deliver on the next run.",
        "hinglish": "Ho gaya. Yahan pay kijiye: {link}. Payment ke baad courier agle run mein deliver karega.",
        "hi": "हो गया। यहाँ भुगतान कीजिए: {link}। भुगतान के बाद कूरियर अगले राउंड में डिलीवर करेगा।",
        "ta": "முடிந்தது. இங்கே செலுத்துங்கள்: {link}. செலுத்திய பிறகு கூரியர் அடுத்த சுற்றில் டெலிவரி செய்வார்.",
    },
    # ------------------------------------------------------------ guardrails
    "no_promise": {
        "en": "I'm sorry, I can't offer any discount, refund or free delivery.",
        "hinglish": "Maaf kijiye, main koi discount, refund ya free delivery nahi de sakta.",
        "hi": "माफ़ कीजिए, मैं कोई छूट, रिफ़ंड या मुफ़्त डिलीवरी नहीं दे सकता।",
        "ta": "மன்னிக்கவும், தள்ளுபடி, ரீஃபண்ட் அல்லது இலவச டெலிவரி வழங்க முடியாது.",
    },
    "redirect": {
        "en": "I can only help with your {brand} delivery.\n{question}",
        "hinglish": "Main sirf aapke {brand} delivery mein madad kar sakta hoon.\n{question}",
        "hi": "मैं सिर्फ़ आपकी {brand} डिलीवरी में मदद कर सकता हूँ।\n{question}",
        "ta": "உங்கள் {brand} டெலிவரிக்கு மட்டுமே என்னால் உதவ முடியும்.\n{question}",
    },
    "identity": {
        "en": "This is Dellivery, the delivery partner for your {brand} order. We will never ask for an OTP, password or card details here.\n{question}",
        "hinglish": "Hum Dellivery hain, aapke {brand} order ke delivery partner. Hum yahan kabhi OTP, password ya card details nahi maangte.\n{question}",
        "hi": "हम Dellivery हैं, आपके {brand} ऑर्डर के डिलीवरी पार्टनर। हम यहाँ कभी OTP, पासवर्ड या कार्ड की जानकारी नहीं माँगते।\n{question}",
        "ta": "நாங்கள் Dellivery, உங்கள் {brand} ஆர்டரின் டெலிவரி பார்ட்னர். இங்கே OTP, கடவுச்சொல் அல்லது கார்டு விவரங்களை ஒருபோதும் கேட்க மாட்டோம்.\n{question}",
    },
    "slot_passed": {
        "en": "Sorry, the {slot} slot today has already passed.\n{question}",
        "hinglish": "Sorry, aaj ka {slot} slot nikal chuka hai.\n{question}",
        "hi": "माफ़ कीजिए, आज का {slot} स्लॉट निकल चुका है।\n{question}",
        "ta": "மன்னிக்கவும், இன்றைய {slot} நேரம் முடிந்துவிட்டது.\n{question}",
    },
    "greeting": {
        "en": "Hi! This is Dellivery about your {brand} order.\n{question}",
        "hinglish": "Namaste! Hum Dellivery se, aapke {brand} order ke baare mein.\n{question}",
        "hi": "नमस्ते! हम Dellivery से, आपके {brand} ऑर्डर के बारे में।\n{question}",
        "ta": "வணக்கம்! உங்கள் {brand} ஆர்டர் பற்றி Dellivery-யிலிருந்து.\n{question}",
    },
    "status": {
        "en": "Your {brand} parcel is with our courier. The last delivery attempt didn't go through, so it is waiting for your choice.\n{question}",
        "hinglish": "Aapka {brand} parcel hamare courier ke paas hai. Pichli delivery nahi ho payi, isliye aapke jawab ka intezaar hai.\n{question}",
        "hi": "आपका {brand} पार्सल हमारे कूरियर के पास है। पिछली डिलीवरी नहीं हो पाई, इसलिए आपके जवाब का इंतज़ार है।\n{question}",
        "ta": "உங்கள் {brand} பார்சல் எங்கள் கூரியரிடம் உள்ளது. கடைசி டெலிவரி நடக்கவில்லை, உங்கள் பதிலுக்காக காத்திருக்கிறது.\n{question}",
    },
    "complaint": {
        "en": "Sorry about that. I've passed it on to our delivery team.\n{question}",
        "hinglish": "Iske liye maafi chahte hain. Humne yeh delivery team ko bata diya hai.\n{question}",
        "hi": "इसके लिए माफ़ी चाहते हैं। हमने यह डिलीवरी टीम को बता दिया है।\n{question}",
        "ta": "மன்னிக்கவும். இதை எங்கள் டெலிவரி குழுவிடம் தெரிவித்துவிட்டோம்.\n{question}",
    },
    "yes_no": {"en": "1. Yes\n2. No", "hinglish": "1. Haan\n2. Nahi", "hi": "1. हाँ\n2. नहीं", "ta": "1. ஆம்\n2. இல்லை"},
    "no_landmark": {"en": "No landmark", "hinglish": "Koi landmark nahi", "hi": "कोई लैंडमार्क नहीं", "ta": "அடையாளம் இல்லை"},
    "no_thanks": {"en": "No, the next run is fine", "hinglish": "Nahi, agla run theek hai", "hi": "नहीं, अगली बार ठीक है",
                  "ta": "வேண்டாம், அடுத்த முறை போதும்"},
    "abuse_close": {
        "en": "I'm sorry for the trouble. I'll close this chat now. If you need help with this order, our support team is available at {ops_contact}.",
        "hinglish": "Pareshani ke liye maafi chahte hain. Main yeh chat band kar raha hoon. Is order mein madad chahiye toh hamari support team se {ops_contact} par baat kar sakte hain.",
        "hi": "परेशानी के लिए माफ़ी चाहते हैं। मैं यह चैट बंद कर रहा हूँ। इस ऑर्डर में मदद चाहिए तो हमारी सपोर्ट टीम से {ops_contact} पर बात कर सकते हैं।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இந்த உரையாடலை முடிக்கிறேன். இந்த ஆர்டருக்கு உதவி தேவைப்பட்டால் எங்கள் உதவிக் குழுவை {ops_contact} இல் தொடர்பு கொள்ளலாம்.",
    },
    "optout_done": {
        "en": "Okay, you won't receive any more messages from us about this order.",
        "hinglish": "Theek hai, is order ke baare mein aapko ab koi message nahi aayega.",
        "hi": "ठीक है, इस ऑर्डर के बारे में आपको अब कोई संदेश नहीं आएगा।",
        "ta": "சரி, இந்த ஆர்டர் பற்றி இனி உங்களுக்கு எந்தச் செய்தியும் வராது.",
    },
    "human_handoff": {
        "en": "Sure, I've asked a member of our team to contact you soon.",
        "hinglish": "Zaroor, maine hamari team ko bol diya hai, woh jaldi aapse contact karenge.",
        "hi": "ज़रूर, मैंने हमारी टीम को बता दिया है, वे जल्द ही आपसे संपर्क करेंगे।",
        "ta": "சரி, எங்கள் குழுவில் ஒருவர் விரைவில் உங்களைத் தொடர்பு கொள்வார்.",
    },
    "what_to_change": {
        "en": "No problem. What should I change?",
        "hinglish": "Koi baat nahi. Kya badalna hai?",
        "hi": "कोई बात नहीं। क्या बदलना है?",
        "ta": "பரவாயில்லை. எதை மாற்ற வேண்டும்?",
    },
    "not_understood": {
        "en": "Sorry, I didn't get that.\n{question}",
        "hinglish": "Maaf kijiye, samajh nahi aaya.\n{question}",
        "hi": "माफ़ कीजिए, समझ नहीं आया।\n{question}",
        "ta": "மன்னிக்கவும், புரியவில்லை.\n{question}",
    },
    "write_failed": {
        "en": "Sorry, I couldn't save that in our system just now. Our team will complete it and contact you if anything else is needed.",
        "hinglish": "Maaf kijiye, abhi system mein save nahi ho paya. Hamari team ise poora karegi aur zaroorat hui toh aapse contact karegi.",
        "hi": "माफ़ कीजिए, अभी सिस्टम में सेव नहीं हो पाया। हमारी टीम इसे पूरा करेगी और ज़रूरत हुई तो आपसे संपर्क करेगी।",
        "ta": "மன்னிக்கவும், இப்போது எங்கள் அமைப்பில் சேமிக்க முடியவில்லை. எங்கள் குழு இதை முடித்து, தேவைப்பட்டால் உங்களைத் தொடர்பு கொள்ளும்.",
    },
    "already_done": {
        "en": "This order is already taken care of. If you need anything else, our support team is available at {ops_contact}.",
        "hinglish": "Yeh order already process ho chuka hai. Aur kuch chahiye toh support team se {ops_contact} par baat karein.",
        "hi": "यह ऑर्डर पहले ही प्रोसेस हो चुका है। और कुछ चाहिए तो सपोर्ट टीम से {ops_contact} पर बात करें।",
        "ta": "இந்த ஆர்டர் ஏற்கனவே செயலாக்கப்பட்டது. வேறு ஏதாவது தேவைப்பட்டால் {ops_contact} இல் எங்கள் உதவிக் குழுவைத் தொடர்பு கொள்ளுங்கள்.",
    },
    "reminder": {
        "en": "Hi {name}, just checking in about your {brand} order. Reply here and we'll sort out the delivery in a minute. Reply STOP to stop messages.",
        "hinglish": "Namaste {name}, aapke {brand} order ke baare mein yaad dila rahe hain. Yahan reply kijiye, ek minute mein delivery set kar denge. Messages band karne ke liye STOP likhein.",
        "hi": "नमस्ते {name}, आपके {brand} ऑर्डर के बारे में याद दिला रहे हैं। यहाँ जवाब दीजिए, एक मिनट में डिलीवरी तय कर देंगे। संदेश बंद करने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் பற்றி நினைவூட்டுகிறோம். இங்கே பதில் அனுப்புங்கள், ஒரு நிமிடத்தில் டெலிவரியை ஏற்பாடு செய்கிறோம். செய்திகளை நிறுத்த STOP என அனுப்பவும்.",
    },
    "closing_thanks": {
        "en": "Thank you! Have a good day.",
        "hinglish": "Dhanyavaad! Aapka din shubh ho.",
        "hi": "धन्यवाद! आपका दिन शुभ हो।",
        "ta": "நன்றி! இனிய நாள்.",
    },
}

# Questions re-asked after a redirect / not-understood, per stage.
QUESTION_KEY = {
    "slot": "ask_day_slot",
    "address": "ask_address",
}


def render(key: str, lang: str, **kw) -> str:
    lang = lang if lang in ("en", "hinglish", "hi", "ta") else "en"
    return T[key][lang].format(**kw)
