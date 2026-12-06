"""Short user-facing strings in English, Tamil and Hindi. Plain words, short sentences."""
from __future__ import annotations

import re
from typing import Any

T: dict[str, dict[str, str]] = {
    "which_service": {
        "en": "I can help with: {services}. Which one do you need?",
        "ta": "நான் இவற்றில் உதவ முடியும்: {services}. உங்களுக்கு எது வேண்டும்?",
        "hi": "मैं इनमें मदद कर सकता हूँ: {services}। आपको कौन सी सेवा चाहिए?",
    },
    "started": {
        "en": "Okay, let us apply for {scheme}.",
        "ta": "சரி, {scheme} க்கு விண்ணப்பிக்கலாம்.",
        "hi": "ठीक है, {scheme} के लिए आवेदन करते हैं।",
    },
    "noted": {"en": "Noted: {items}.", "ta": "குறித்துக்கொண்டேன்: {items}.", "hi": "नोट किया: {items}।"},
    "not_understood": {
        "en": "Sorry, I could not use that for {field}. {ask}",
        "ta": "மன்னிக்கவும், {field} க்கு அதைப் பயன்படுத்த முடியவில்லை. {ask}",
        "hi": "माफ़ कीजिए, {field} के लिए यह समझ नहीं आया। {ask}",
    },
    "eligible": {
        "en": "Good news: you meet the rules for {scheme} ({rules}).",
        "ta": "நல்ல செய்தி: {scheme} விதிகளை நீங்கள் பூர்த்தி செய்கிறீர்கள் ({rules}).",
        "hi": "अच्छी खबर: आप {scheme} के नियम पूरे करते हैं ({rules})।",
    },
    "ineligible": {
        "en": "Sorry, by the rules you do not qualify for {scheme}: {why}",
        "ta": "மன்னிக்கவும், விதிகளின்படி நீங்கள் {scheme} க்கு தகுதி பெறவில்லை: {why}",
        "hi": "माफ़ कीजिए, नियमों के अनुसार आप {scheme} के पात्र नहीं हैं: {why}",
    },
    "ineligible_next": {
        "en": "If a detail was wrong, tell me the correct value. The e-Sevai centre can also help.",
        "ta": "ஏதேனும் விவரம் தவறாக இருந்தால், சரியான மதிப்பைச் சொல்லுங்கள். இ-சேவை மையமும் உதவும்.",
        "hi": "अगर कोई जानकारी गलत थी तो सही बताइए। ई-सेवा केंद्र भी मदद कर सकता है।",
    },
    "docs_needed": {
        "en": "Please upload these documents (photo or PDF, up to 200 KB each is fine, I will shrink bigger "
              "ones): {docs}. Say \"done\" when finished, or \"later\" to add them on the portal yourself.",
        "ta": "இந்த ஆவணங்களைப் பதிவேற்றுங்கள் (புகைப்படம் அல்லது PDF): {docs}. முடிந்ததும் \"முடிந்தது\" "
              "என்று சொல்லுங்கள், அல்லது பின்னர் போர்ட்டலில் சேர்க்க \"பின்னர்\" என்று சொல்லுங்கள்.",
        "hi": "कृपया ये दस्तावेज़ अपलोड करें (फ़ोटो या PDF): {docs}। हो जाने पर \"हो गया\" कहें, या बाद में "
              "पोर्टल पर जोड़ने के लिए \"बाद में\" कहें।",
    },
    "docs_still": {
        "en": "Still missing: {docs}. Upload them, or say \"later\".",
        "ta": "இன்னும் தேவை: {docs}. பதிவேற்றுங்கள், அல்லது \"பின்னர்\" என்று சொல்லுங்கள்.",
        "hi": "अभी भी चाहिए: {docs}। अपलोड करें, या \"बाद में\" कहें।",
    },
    "approval": {
        "en": "Please check the details on the card. If they are right, tap Approve and I will save a DRAFT on "
              "the portal. I will never submit or pay; you do that yourself.",
        "ta": "அட்டையில் உள்ள விவரங்களைச் சரிபாருங்கள். சரியாக இருந்தால் Approve அழுத்துங்கள்; போர்ட்டலில் "
              "வரைவு (DRAFT) மட்டும் சேமிப்பேன். சமர்ப்பிப்பதும் பணம் செலுத்துவதும் நீங்களே.",
        "hi": "कार्ड पर जानकारी जाँचें। सही हो तो Approve दबाएँ, मैं पोर्टल पर सिर्फ़ ड्राफ्ट सहेजूँगा। सबमिट और "
              "भुगतान आप खुद करेंगे।",
    },
    "saving": {
        "en": "Thank you. Saving the draft now. You can still undo for a few seconds.",
        "ta": "நன்றி. இப்போது வரைவைச் சேமிக்கிறேன். சில விநாடிகள் வரை ரத்து செய்யலாம்.",
        "hi": "धन्यवाद। अब ड्राफ्ट सहेज रहा हूँ। कुछ सेकंड तक आप इसे रद्द कर सकते हैं।",
    },
    "rejected": {
        "en": "Okay, I did not save anything. Tell me what to change.",
        "ta": "சரி, எதையும் சேமிக்கவில்லை. என்ன மாற்ற வேண்டும் என்று சொல்லுங்கள்.",
        "hi": "ठीक है, कुछ भी सहेजा नहीं। बताइए क्या बदलना है।",
    },
    "link_portal": {
        "en": "First link your Demo State e-Services account (draft-only access). Tap \"Link portal\".",
        "ta": "முதலில் உங்கள் டெமோ இ-சேவைகள் கணக்கை இணைக்கவும் (வரைவு மட்டும்). \"Link portal\" அழுத்துங்கள்.",
        "hi": "पहले अपना डेमो ई-सेवा खाता जोड़ें (सिर्फ़ ड्राफ्ट की अनुमति)। \"Link portal\" दबाएँ।",
    },
    # Name the real controls (labels from the web/mobile consent screens) so nobody hunts for a button that
    # does not exist. The card under this message carries a button that opens the consent section.
    "need_consent": {
        "en": "I need your permission to save drafts in your portal account. Tap the button below, allow saving "
              "drafts on the portal, and save. Then I can prepare the draft.",
        "ta": "உங்கள் போர்ட்டல் கணக்கில் வரைவைச் சேமிக்க உங்கள் அனுமதி வேண்டும். கீழே உள்ள பொத்தானை அழுத்தி, "
              "போர்ட்டலில் வரைவைச் சேமிக்க அனுமதித்து, சேமியுங்கள். அதன் பிறகு வரைவைத் தயார் செய்யலாம்.",
        "hi": "आपके पोर्टल अकाउंट में ड्राफ्ट सेव करने के लिए आपकी अनुमति चाहिए। नीचे दिया बटन दबाएँ, पोर्टल पर "
              "ड्राफ्ट सेव करने की अनुमति दें और सेव करें। फिर मैं ड्राफ्ट बना सकता हूँ।",
    },
    "need_consent_operator": {
        "en": "The client has not allowed portal drafts yet. Open the client's Consent section (button below), read "
              "\"Save drafts in the portal\" to them and, if they say yes, tap \"Record consent\". Then ask me again.",
        "ta": "போர்ட்டல் வரைவுகளுக்கு வாடிக்கையாளர் இன்னும் அனுமதிக்கவில்லை. கீழே உள்ள பொத்தானில் \"சம்மதம்\" பகுதியைத் "
              "திறந்து, \"போர்ட்டலில் வரைவுகளைச் சேமித்தல்\" என்பதைப் படித்துக் காட்டுங்கள்; அவர் சம்மதித்தால் "
              "\"சம்மதத்தைப் பதிவு செய்\" அழுத்துங்கள். பிறகு மீண்டும் கேளுங்கள்.",
        "hi": "क्लाइंट ने अभी पोर्टल ड्राफ्ट की अनुमति नहीं दी है। नीचे के बटन से \"सहमति\" भाग खोलें, उन्हें "
              "\"पोर्टल में ड्राफ्ट सेव करना\" पढ़कर सुनाएँ और हाँ कहने पर \"सहमति दर्ज करें\" दबाएँ। फिर मुझसे दोबारा कहें।",
    },
    "hold": {
        "en": "Your application needs a manual check by the e-Sevai centre before the draft can be saved.",
        "ta": "வரைவைச் சேமிக்கும் முன் உங்கள் விண்ணப்பத்தை இ-சேவை மையம் நேரில் சரிபார்க்க வேண்டும்.",
        "hi": "ड्राफ्ट सहेजने से पहले आपके आवेदन की ई-सेवा केंद्र द्वारा जाँच ज़रूरी है।",
    },
    "blocked": {"en": "I cannot save the draft yet: {why}", "ta": "இன்னும் வரைவைச் சேமிக்க முடியாது: {why}",
                "hi": "अभी ड्राफ्ट सहेज नहीं सकता: {why}"},
    "off_topic": {
        "en": "I can only help with government services: {services}.",
        "ta": "அரசு சேவைகளில் மட்டுமே என்னால் உதவ முடியும்: {services}.",
        "hi": "मैं सिर्फ़ सरकारी सेवाओं में मदद कर सकता हूँ: {services}।",
    },
    "greeting": {
        "en": "Hello! I am the Vakriti assistant. I can help with: {services}. What do you need?",
        "ta": "வணக்கம்! நான் வக்ரிதி உதவியாளர். இவற்றில் உதவ முடியும்: {services}. உங்களுக்கு என்ன வேண்டும்?",
        "hi": "नमस्ते! मैं वक्रिति सहायक हूँ। मैं इनमें मदद कर सकता हूँ: {services}। आपको क्या चाहिए?",
    },
    "scheme_docs": {
        "en": "For {scheme} you need: {docs}. Fee: Rs {fee}.",
        "ta": "{scheme} க்கு தேவையானவை: {docs}. கட்டணம்: ரூ {fee}.",
        "hi": "{scheme} के लिए चाहिए: {docs}। शुल्क: रु {fee}।",
    },
    "draft_saved": {
        "en": "Draft saved on the portal ({ref}). Open the portal to check it, pay if needed and submit.",
        "ta": "போர்ட்டலில் வரைவு சேமிக்கப்பட்டது ({ref}). போர்ட்டலைத் திறந்து சரிபார்த்து, தேவையெனில் பணம் "
              "செலுத்தி சமர்ப்பியுங்கள்.",
        "hi": "पोर्टल पर ड्राफ्ट सहेजा गया ({ref})। पोर्टल खोलकर जाँचें, ज़रूरत हो तो भुगतान करें और सबमिट करें।",
    },
    "status_update": {
        "en": "Update on your {scheme} application{arn}: {status}.",
        "ta": "உங்கள் {scheme} விண்ணப்பம்{arn}: {status}.",
        "hi": "आपके {scheme} आवेदन{arn} पर अपडेट: {status}।",
    },
    "left_review": {
        "en": "Review the draft on the portal and submit it yourself",
        "ta": "போர்ட்டலில் வரைவைச் சரிபார்த்து நீங்களே சமர்ப்பியுங்கள்",
        "hi": "पोर्टल पर ड्राफ्ट जाँचकर खुद सबमिट करें",
    },
    "left_pay": {"en": "Pay the fee of Rs {fee} on the portal", "ta": "போர்ட்டலில் ரூ {fee} கட்டணம் செலுத்துங்கள்",
                 "hi": "पोर्टल पर रु {fee} शुल्क का भुगतान करें"},
    "left_upload": {"en": "Upload {doc} on the portal", "ta": "போர்ட்டலில் {doc} பதிவேற்றுங்கள்",
                    "hi": "पोर्टल पर {doc} अपलोड करें"},
    "left_retake": {"en": "Upload a clearer copy of {doc}", "ta": "{doc} இன் தெளிவான நகலைப் பதிவேற்றுங்கள்",
                    "hi": "{doc} की साफ़ कॉपी अपलोड करें"},
}

STATUS_WORDS: dict[str, dict[str, str]] = {
    "submitted": {"en": "submitted", "ta": "சமர்ப்பிக்கப்பட்டது", "hi": "सबमिट हो गया"},
    "under_review": {"en": "under review", "ta": "பரிசீலனையில்", "hi": "जाँच में"},
    "query_raised": {"en": "the office has a question; please check the portal",
                     "ta": "அலுவலகம் ஒரு கேள்வி கேட்டுள்ளது; போர்ட்டலைப் பாருங்கள்",
                     "hi": "कार्यालय ने एक सवाल पूछा है; पोर्टल देखें"},
    "approved": {"en": "approved", "ta": "அங்கீகரிக்கப்பட்டது", "hi": "स्वीकृत"},
    "completed": {"en": "completed", "ta": "முடிந்தது", "hi": "पूरा हुआ"},
    "rejected": {"en": "rejected; the e-Sevai centre can explain the next step",
                 "ta": "நிராகரிக்கப்பட்டது; இ-சேவை மையம் அடுத்த படியை விளக்கும்",
                 "hi": "अस्वीकृत; ई-सेवा केंद्र अगला कदम बताएगा"},
}

_TA = re.compile(r"[஀-௿]")
_HI = re.compile(r"[ऀ-ॿ]")


def detect_language(text: str, default: str = "en") -> str:
    if _TA.search(text or ""):
        return "ta"
    if _HI.search(text or ""):
        return "hi"
    if re.search(r"[A-Za-z]", text or ""):
        return "en"
    return default if default in {"en", "ta", "hi"} else "en"


def t(key: str, lang: str = "en", **kw: Any) -> str:
    table = T[key]
    return table.get(lang, table["en"]).format(**kw)


def status_word(status: str, lang: str = "en") -> str:
    return STATUS_WORDS.get(status, {}).get(lang) or status.replace("_", " ")
