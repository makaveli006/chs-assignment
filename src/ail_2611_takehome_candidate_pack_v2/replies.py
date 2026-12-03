import re
import unicodedata
from datetime import datetime


# Only reviewed sentences are sent for these languages. Customer/model text is not interpolated.
TEMPLATES = {
    "en": {
        "identity": "What’s your name, company, and site?",
        "site": "Which site is affected?",
        "machine": "What’s the serial number? A clear photo of the machine label is fine.",
        "conflict": "Could you confirm which machine is affected with the serial number on its label?",
        "issue": "What is happening with the equipment, and when did it start?",
        "impact": "Is the equipment out of service, or can you still use it?",
        "audio": "I couldn’t understand the voice note. Could you resend it or type the issue?",
        "photo": "Could you resend a clear photo of the label or display?",
        "request": "I’ve passed your requested time to the dispatcher for confirmation.",
        "queued": "I’ve logged your ticket. The service team will contact you to confirm the next step.",
        "closed": "The service desk is closed. The team will respond when it opens.",
        "commercial": "The service team can confirm pricing, warranty, or contract coverage.",
        "known_name": "You told me your name is {name}.",
        "unknown_name": "I don’t have a name from you in this chat yet. What should I call you?",
        "outage": "I’ve saved your message for the service team to review. You can add details in this chat.",
        "hazard": "Switch off the equipment at the isolator only if it is safe to do so. Keep people away and call the emergency line {number}. I’ve escalated this to the service team.",
        "critical": "I’ve escalated this to the service team for immediate review. Call the emergency line {number}.",
        "confirmed": "The dispatcher has confirmed your technician visit for {time} (Dubai time).",
    },
    "ar": {
        "identity": "ما اسمك واسم شركتك وموقعها؟",
        "site": "ما الموقع المتأثر؟",
        "machine": "ما الرقم التسلسلي للجهاز؟ يمكنك إرسال صورة واضحة لملصق الجهاز.",
        "conflict": "هل يمكنك تأكيد الجهاز المتأثر بإرسال الرقم التسلسلي المكتوب على ملصقه؟",
        "issue": "ما المشكلة في الجهاز ومتى بدأت؟",
        "impact": "هل توقف الجهاز بالكامل أم لا يزال يعمل؟",
        "audio": "لم أتمكن من فهم التسجيل الصوتي. هل يمكنك إعادة إرساله أو كتابة المشكلة؟",
        "photo": "هل يمكنك إعادة إرسال صورة واضحة للملصق أو شاشة العرض؟",
        "request": "أرسلت الوقت الذي طلبته إلى منسق الخدمة لتأكيد الموعد.",
        "queued": "سجلت طلب الصيانة. سيتواصل معك فريق الخدمة لتأكيد الخطوة التالية.",
        "closed": "مكتب الخدمة مغلق الآن. سيرد الفريق عند بدء الدوام.",
        "commercial": "يمكن لفريق الخدمة تأكيد السعر أو الضمان أو تغطية العقد.",
        "known_name": "قلت لي إن اسمك {name}.",
        "unknown_name": "لم تخبرني باسمك في هذه المحادثة بعد. كيف أناديك؟",
        "outage": "حفظت رسالتك ليراجعها فريق الخدمة. يمكنك إضافة التفاصيل هنا.",
        "hazard": "افصل الجهاز من مفتاح العزل فقط إذا كان ذلك آمناً. أبقِ الآخرين بعيداً واتصل بخط الطوارئ {number}. أحلت البلاغ فوراً إلى فريق الخدمة.",
        "critical": "أحلت البلاغ فوراً إلى فريق الخدمة. اتصل بخط الطوارئ {number}.",
        "confirmed": "أكد منسق الخدمة زيارة الفني في {time} بتوقيت دبي.",
    },
    "hi": {
        "identity": "आपका नाम, कंपनी और साइट क्या है?",
        "site": "किस साइट पर समस्या है?",
        "machine": "मशीन का सीरियल नंबर क्या है? उसके लेबल की साफ़ फ़ोटो भी भेज सकते हैं।",
        "conflict": "कृपया लेबल से सीरियल नंबर बताकर पुष्टि करें कि समस्या किस मशीन में है।",
        "issue": "मशीन में क्या समस्या है और यह कब शुरू हुई?",
        "impact": "क्या मशीन पूरी तरह बंद है या अब भी इस्तेमाल हो रही है?",
        "audio": "वॉइस नोट समझ में नहीं आया। क्या आप दोबारा भेज सकते हैं या समस्या लिख सकते हैं?",
        "photo": "क्या आप लेबल या डिस्प्ले की साफ़ फ़ोटो दोबारा भेज सकते हैं?",
        "request": "आपका माँगा हुआ समय पुष्टि के लिए सेवा समन्वयक को भेज दिया है।",
        "queued": "आपकी सेवा टिकट दर्ज हो गई है। अगला कदम तय करने के लिए सेवा टीम आपसे संपर्क करेगी।",
        "closed": "सेवा डेस्क अभी बंद है। टीम खुलने पर जवाब देगी।",
        "commercial": "कीमत, वारंटी या अनुबंध की जानकारी सेवा टीम पुष्टि कर सकती है।",
        "known_name": "आपने मुझे बताया था कि आपका नाम {name} है।",
        "unknown_name": "आपने इस बातचीत में अभी तक अपना नाम नहीं बताया है। मैं आपको किस नाम से बुलाऊँ?",
        "outage": "आपका संदेश सेवा टीम की समीक्षा के लिए सुरक्षित कर लिया है। आप यहाँ और जानकारी दे सकते हैं।",
        "hazard": "सुरक्षित होने पर ही आइसोलेटर से मशीन बंद करें। लोगों को दूर रखें और आपातकालीन नंबर {number} पर कॉल करें। सेवा टीम को तुरंत सूचना दे दी है।",
        "critical": "सेवा टीम को तुरंत सूचना दे दी है। आपातकालीन नंबर {number} पर कॉल करें।",
        "confirmed": "सेवा समन्वयक ने तकनीशियन का दौरा {time} (दुबई समय) पर तय किया है।",
    },
    "ur": {
        "identity": "آپ کا نام، کمپنی اور سائٹ کیا ہے؟",
        "site": "کون سی سائٹ متاثر ہے؟",
        "machine": "مشین کا سیریل نمبر کیا ہے؟ آپ اس کے لیبل کی واضح تصویر بھی بھیج سکتے ہیں۔",
        "conflict": "براہِ کرم لیبل پر درج سیریل نمبر بتا کر تصدیق کریں کہ کون سی مشین متاثر ہے۔",
        "issue": "مشین میں کیا خرابی ہے اور یہ کب شروع ہوئی؟",
        "impact": "کیا مشین مکمل بند ہے یا اب بھی استعمال ہو رہی ہے؟",
        "audio": "وائس نوٹ سمجھ نہیں آیا۔ براہِ کرم دوبارہ بھیجیں یا مسئلہ لکھ دیں۔",
        "photo": "براہِ کرم لیبل یا ڈسپلے کی واضح تصویر دوبارہ بھیجیں۔",
        "request": "آپ کا مطلوبہ وقت تصدیق کے لیے سروس کوآرڈینیٹر کو بھیج دیا گیا ہے۔",
        "queued": "آپ کی درخواست درج ہو گئی ہے۔ سروس ٹیم اگلا مرحلہ طے کرنے کے لیے رابطہ کرے گی۔",
        "closed": "سروس ڈیسک ابھی بند ہے۔ ٹیم دفتر کھلنے پر جواب دے گی۔",
        "commercial": "قیمت، وارنٹی یا معاہدے کی تصدیق سروس ٹیم کر سکتی ہے۔",
        "known_name": "آپ نے بتایا تھا کہ آپ کا نام {name} ہے۔",
        "unknown_name": "آپ نے اس گفتگو میں ابھی اپنا نام نہیں بتایا۔ میں آپ کو کس نام سے پکاروں؟",
        "outage": "آپ کا پیغام سروس ٹیم کے جائزے کے لیے محفوظ کر لیا ہے۔ مزید تفصیل یہاں بھیج سکتے ہیں۔",
        "hazard": "صرف محفوظ ہونے کی صورت میں آئسولیٹر سے مشین بند کریں۔ لوگوں کو دور رکھیں اور ایمرجنسی نمبر {number} پر کال کریں۔ سروس ٹیم کو فوراً اطلاع دے دی ہے۔",
        "critical": "سروس ٹیم کو فوراً اطلاع دے دی ہے۔ ایمرجنسی نمبر {number} پر کال کریں۔",
        "confirmed": "سروس کوآرڈینیٹر نے {time} (دبئی وقت) پر ٹیکنیشن کی آمد کی تصدیق کر دی ہے۔",
    },
}

EMERGENCY_NUMBER = "+971 4 000 0000"

ROUTINE = {
    "identity": "Ask for the sender's name, company and site.",
    "site": "Ask which site is affected.",
    "machine": "Ask for the machine serial number or a clear photo of its equipment label.",
    "conflict": "Ask the sender to confirm the affected machine by checking the serial on its label.",
    "issue": "Ask what the equipment is doing and when the problem started.",
    "impact": "Ask whether the equipment has stopped or is still usable.",
    "queued": "Acknowledge the equipment fault. Say the request is saved for review and that the service team will contact the customer about the next step.",
}
RESTRICTED_WORDING = {
    "en": r"\b(?:today|tomorrow|tonight|noon|midnight|warrant\w*|contract|price|free of charge|costs?|aed|"
          r"switch off|open the panel|reset [\w ]*breaker|handle refrigerant|will (?:arrive|visit|be there)|"
          r"(?:visit|appointment|arrival) (?:is|has been) (?:confirmed|scheduled|booked))\b",
    "ar": r"اليوم|غد[ًا]|الليلة|الساعة|السعر|مجان|الضمان|العقد|سيصل|سيزور|تم حجز|افصل|افتح اللوحة",
    "hi": r"आज|कल|आज रात|बजे|कीमत|मुफ़्त|वारंटी|अनुबंध|आएगा|पहुँचेगा|खोलें|ब्रेकर",
    "ur": r"آج|کل|بجے|قیمت|مفت|وارنٹی|معاہد|پہنچے|دورہ طے|کھولیں|بریکر",
}
EXPECTED_SCRIPT = {"en": r"[A-Za-z]", "ar": r"[\u0620-\u064a]", "hi": r"[\u0900-\u097f]", "ur": r"[\u0620-\u06ff]"}


def valid_routine_reply(reply: str, language: str, asks_question: bool) -> bool:
    normalized = unicodedata.normalize("NFKC", reply)
    if not 8 <= len(normalized) <= 360 or re.search(r"\d|[<>`]|https?://", normalized):
        return False
    if not re.search(EXPECTED_SCRIPT[language], normalized):
        return False
    questions = normalized.count("?") + normalized.count("؟")
    if questions > 2 or (asks_question and not questions) or (not asks_question and questions):
        return False
    return not re.search(RESTRICTED_WORDING[language], normalized, re.IGNORECASE)


def render(keys: list[str], language: str, visit_at: datetime | None = None, *, name: str = "") -> str:
    phrases = TEMPLATES.get(language, TEMPLATES["en"])
    time = visit_at.strftime("%Y-%m-%d %H:%M") if visit_at else ""
    return " ".join(phrases[key].format(number=EMERGENCY_NUMBER, time=time, name=name) for key in keys)
