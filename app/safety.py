"""Danger check by keyword, so safety never depends on the LLM alone."""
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
