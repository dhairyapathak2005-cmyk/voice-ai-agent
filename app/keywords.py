"""Keyword checks for danger and "do not call", so they never depend on the LLM alone."""
import re
import unicodedata

DANGER_PATTERNS = [
    # English
    r"\bburn(s|t|ing)?\b", r"\bsmok(e|es|ing|y)\b", r"\bspark(s|ed|ing)?\b", r"\bshock(s|ed|ing)?\b", r"\bfire\b",
    # Hinglish. "jaldi" (quickly) and "aage" (ahead) must not match.
    r"\bjal(ne|ni|na|a|i)\b", r"\bjal (rah|ga|chuk)", r"\bdhu+a+n?\b", r"\bchin?gari", r"\bjhatk[ae]\b",
    r"\bcurrent (lag|aa|maar|mar)", r"\baag\b",
    # Hindi. "जल्दी" (quickly) and "आगे" (ahead) must not match.
    r"जल(ने|नी|ना|ा|ी)(?![\u0900-\u097F])", r"जल (रह|ग|चुक)", r"धु[ंँ]?आ", r"चिंगारी", r"चिनगारी",
    r"झटक", r"करे?ंट", r"आग(?![\u0900-\u097F])",
]
DANGER = re.compile("|".join(DANGER_PATTERNS), re.IGNORECASE)


def has_danger(reply):
    return DANGER.search(unicodedata.normalize("NFC", reply)) is not None


# "Don't call me", in three languages
NO_CALLS = re.compile("|".join([
    r"\b(do not|don.?t|never|stop)\s+(ever\s+)?(call|calling|phone|phoning)\b"
    r"(?=\s*(me|us|again|any ?more|ever|this number|please|[.,!।]|$))",
    r"\bno more calls\b",
    r"\b(call|phone|fone)\s+(mat|na)\s+k(ar|ij|ee?j)", r"\bmat\s+(call|phone)\b",
    r"\b(call|phone|fone)\s+nahi+n?\s+(karna|kare|karen|karein|karo)\b",
    r"(कॉल|काल|फ\u093c?ोन)\s+(मत|ना|न)\s+(कर|कीज)", r"मत\s+(कॉल|फ\u093c?ोन)",
    r"(कॉल|काल|फ\u093c?ोन)\s+नहीं\s+(करना|करें|करो)",
]), re.IGNORECASE)

AGAIN = re.compile(
    r"\b(again|any ?more|ever|never|d[ou]bara|phir|fir|kabhi|aage se)\b|दोबारा|दुबारा|फिर|कभी|आगे से", re.IGNORECASE
)

# "Do not call me before 10" is only about the time of the call
TIME = re.compile(
    r"\b(before|after|until|till|between|at|now|today|tomorrow|morning|evening|night"
    r"|baje|pehle|baad|subah|shaam|raat|dopahar|abhi|aaj|kal)\b"
    r"|बजे|पहले|बाद|सुबह|शाम|रात|दोपहर|अभी|आज|कल", re.IGNORECASE
)


def says_do_not_call(reply):
    text = unicodedata.normalize("NFC", reply)
    if not NO_CALLS.search(text):
        return False
    return bool(AGAIN.search(text)) or not TIME.search(text)
