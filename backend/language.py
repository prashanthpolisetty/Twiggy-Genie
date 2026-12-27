"""Recognize common Hinglish phrases locally, including when Gemini is unavailable."""

import re
import unicodedata

NUMS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
ORDINAL = {"first": 0, "second": 1, "third": 2, "1st": 0, "2nd": 1, "3rd": 2}

# Translate only known phrases. Do not turn an arbitrary model response into a command.
WORDS = {
    "पहला": "first",
    "पहली": "first",
    "पहले": "first",
    "pehla": "first",
    "pehli": "first",
    "दूसरा": "second",
    "दूसरी": "second",
    "dusra": "second",
    "doosra": "second",
    "तीसरा": "third",
    "teesra": "third",
    "वाला": "one",
    "वाली": "one",
    "wala": "one",
    "wali": "one",
    "डोसा": "dosa",
    "दोसा": "dosa",
    "मसाला": "masala",
    "पनीर": "paneer",
    "बिरयानी": "biryani",
    "चिकन": "chicken",
    "इडली": "idli",
    "थाली": "thali",
    "पराठा": "paratha",
    "चावल": "rice",
    "शाकाहारी": "veg",
    "वेज": "veg",
    "जैन": "jain",
    "शुद्ध": "pure",
    "shakahari": "veg",
    "तीखा": "spicy",
    "तीखी": "spicy",
    "teekhi": "spicy",
    "tikhi": "spicy",
    "मसालेदार": "spicy",
    "सस्ता": "cheaper",
    "सस्ती": "cheaper",
    "sasta": "cheaper",
    "sasti": "cheaper",
    "जल्दी": "fastest",
    "jaldi": "fastest",
    "मिनट": "min",
    "खाना": "dinner",
    "रुपये": "rupees",
    "रुपए": "rupees",
    "रुपया": "rupees",
    "rupaye": "rupees",
    "rupay": "rupees",
    "मूंगफली": "peanut",
    "मूँगफली": "peanut",
    "moongfali": "peanut",
    "mungfali": "peanut",
    "मूंगफलीं": "peanut",
    "दूध": "milk",
    "doodh": "milk",
    "dudh": "milk",
    "अंडा": "egg",
    "अंडे": "egg",
    "anda": "egg",
    "ande": "egg",
    "सोया": "soy",
    "ग्लूटेन": "gluten",
    "बिना": "without",
    "bina": "without",
    "एलर्जी": "allergy",
    "नहीं": "nahi",
    "एक": "one",
    "दो": "two",
    "तीन": "three",
    "चार": "four",
    "पांच": "five",
    "पाँच": "five",
    "ek": "one",
    "teen": "three",
    "chaar": "four",
    "paanch": "five",
}
ALIASES = {
    "abhi kya khau": "what should i eat now",
    "abhi kya khaun": "what should i eat now",
    "abhi kya khana chahiye": "what should i eat now",
    "abhi kuch suggest karo": "what should i eat now",
    "अभी क्या खाऊं": "what should i eat now",
    "suggest something now": "what should i eat now",
    "what should i eat right now": "what should i eat now",
    "what should i eat": "what should i eat now",
    "kitne paise bache": "how much can i still spend",
    "budget kitna bacha hai": "how much can i still spend",
    "sabse sasta dikhao": "cheapest",
    "sabse jaldi": "fastest",
    "pehla wala hata do": "remove first",
    "mera order kaha hai": "order status",
    "cart dikhao": "show cart",
    "कार्ट दिखाओ": "show cart",
    "mera cart dikhao": "show cart",
    "cart khali karo": "clear cart",
    "कार्ट खाली करो": "clear cart",
    "order karo": "checkout",
    "ऑर्डर करो": "checkout",
    "हाँ": "yes",
    "haan": "yes",
    "mera order kahan hai": "order status",
    "मेरा ऑर्डर कहाँ है": "order status",
    "show my cart": "show cart",
    "what's in my cart": "show cart",
    "proceed to checkout": "checkout",
    "review my order": "checkout",
    "place my order": "checkout",
    "track order": "order status",
    "cancel checkout": "discard review",
    "cancel review": "discard review",
}
COUNT = r"(\d+|" + "|".join(NUMS) + r")"
MEAL_COUNT = re.compile(
    r"\b(?:meal|lunch|dinner|breakfast|food|group|party|plan|meals) (?:for|of) "
    + COUNT
    + r"\b(?!\s*(?:min|rs|rupees))"
)
PEOPLE = re.compile(
    r"\b" + COUNT + r" (?:people|guests|friends|persons?|log|लोग|लोगों)\b"
)
RESIZE = re.compile(
    r"(?:make (?:it|that) (?:for )?|for )?" + COUNT + r"(?: people| guests)?"
)
PICK_PLAN = re.compile(r"(?:add|choose|select) (?:the )?(?:plan|option) (\d+)")
QUICK_MEAL = re.compile(
    r"(?:plan (?:a )?)?(?:(?:veg|vegetarian|jain|spicy|non-veg) )*(?:meal|lunch|dinner|breakfast|food) for "
    + COUNT
    + r"(?: people| guests)?(?: (?:under|within|below|up to) ₹?\s*\d+)?"
    r"(?: (?:in|within) \d+ min(?:utes)?)?(?: (?:no|without) (?:peanuts?|dairy|soy|gluten|eggs?))?"
)
SELECTION = r"(?:first|second|third|last|previous|1st|2nd|3rd|it|that|d\d{4})"
REPLACE_SELECTION = re.compile(r"replace (d\d{4}) with (d\d{4})")
EDIT = re.compile(
    r"(make it|make that|quantity|add|order|remove|choose|select)\s+(?:the )?("
    + SELECTION
    + r"|\d+|"
    + "|".join(NUMS)
    + r")(?: one| item)?"
)
SWAP = re.compile(
    r"(?:replace|swap|change) (?:the )?("
    + SELECTION
    + r")(?: item| one)? (?:with|for|to) (?:something |a |an )?(?:cheaper|less expensive)(?: option| alternative| item)?"
)
SET_LINE = re.compile(
    r"(?:make|set|change) (?:the )?("
    + SELECTION
    + r")(?: one| item)?(?: to)? (\d+|"
    + "|".join(NUMS)
    + r")"
)
DIRECT = {
    "what should i eat now",
    "yes",
    "confirm",
    "checkout",
    "check out",
    "place order",
    "order now",
    "review order",
    "pay",
    "clear cart",
    "empty cart",
    "my orders",
    "order status",
    "track my order",
    "show cart",
    "my cart",
    "view cart",
    "hello",
    "hi",
    "something nice",
    "something",
    "my usual",
    "my usual order",
    "order my usual",
    "what did i order last time",
    "reorder",
    "order again",
    "repeat my last order",
    "discard review",
    "cheaper",
    "something cheaper",
    "cheapest",
    "fastest",
    "show cheaper options",
}


def normalize(raw):
    t = unicodedata.normalize("NFKC", raw).lower().strip().rstrip(".!?।")
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    t = " ".join(t.replace(",", " ").split())
    t = re.sub(r"^please | please$", "", t)
    if t in ALIASES:
        return ALIASES[t]
    t = re.sub(r"\b(?:rupee|rs|rupay|rupaye|rupees|रुपये)\.?\s*(?=\d)", "₹", t)
    t = re.sub(r"₹\s*(\d+)(?=\s+(?:ke andar|tak|se kam)\b)", r"\1", t)
    if not re.search(r"\b(?:mat|nahi|not|never)\b", t):
        t = re.sub(r"(?: dikhao| dikha do| batao| दिखाओ)$", "", t)
    t = t.replace("जोड़ दो", "add karo").replace("डाल दो", "add karo")
    t = " ".join(WORDS.get(w, w) for w in t.split())
    t = re.sub(r"(\d+)\s*(?:rupees\s*)?(?:ke andar|के अंदर|tak|तक)\b", r"within \1", t)
    t = re.sub(r"(\d+)\s*(?:rupees\s*)?(?:se kam|से कम)\b", r"under \1", t)
    t = re.sub(r"(\d+)\s*rupees\b", r"₹\1", t)
    t = re.sub(r"\b(\w+) (?:se|से) allergy\b", r"\1 allergy", t)
    t = re.sub(
        r"\b(\w+) (?:ke bina|के without|ke without|nahi(?: chahiye)?|mat dalna)\b",
        r"without \1",
        t,
    )
    t = re.sub(
        r"^(?:mujhe |मुझे )?do (?=dosa|masala|paneer|idli|thali|biryani)", "two ", t
    )
    t = re.sub(r"^(?:मुझे|mujhe) ", "", t)
    selected = re.fullmatch(
        r"(first|second|third)(?: one)? (?:cart mein |cart me |कार्ट में )?(?:add karo|add kar do|daal do|dal do|add kardo|जोड़ो|जोड़ दो|ऐड करो|डाल दो)",
        t,
    )
    if selected:
        return "add " + selected[1]
    quantity = re.fullmatch(
        r"(?:(?:isko|इसे) )?(do|two|one|three|four|five|\d+) (?:kar do|karo|कर दो|करो|कर two)",
        t,
    )
    if quantity:
        return "make it " + ("two" if quantity[1] == "do" else quantity[1])
    return t


def direct(text):
    return text in DIRECT or any(
        pattern.fullmatch(text)
        for pattern in (
            EDIT,
            SWAP,
            SET_LINE,
            REPLACE_SELECTION,
            QUICK_MEAL,
            PICK_PLAN,
            RESIZE,
        )
    )


def number(word):
    if word in NUMS:
        return NUMS.index(word) + 1
    return int(word) if word.isdecimal() else None
