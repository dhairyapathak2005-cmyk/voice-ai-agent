"""Stage 4 tests. The search is real and runs on this computer. Gemini is fake, except in the last test."""
import pytest

from app.llm import make_chain
from app.rag import PROMPT, Faq, FaqChoice, FaqSearch

KNOWN = [
    ("What is the visit charge?", "en", "visit_charge", "299"),
    ("क्या रिपेयर पर गारंटी मिलती है?", "hi", "repair_warranty", "30 दिन"),
    ("UPI se payment ho jayega?", "hi", "payment_methods", "यूपीआई"),
]
UNKNOWN = [
    ("How much will the repair cost?", "en"),
    ("क्या आप मेरा पुराना फ़्रिज ख़रीदेंगे?", "hi"),
]


@pytest.fixture(scope="session")
def search():
    return FaqSearch()


class FakeChooser:
    def __init__(self, entry_id=None, error=None):
        self.entry_id = entry_id
        self.error = error

    def invoke(self, _, config=None):
        if self.error:
            raise self.error
        return FaqChoice(entry_id=self.entry_id)


def test_faq_file(search):
    assert len(search.entries) == 15
    for entry in search.entries.values():
        assert len(entry["questions"]) == 3 and entry["answer_en"] and entry["answer_hi"]


@pytest.mark.parametrize("question, language, entry_id, expected", KNOWN)
def test_known_question(search, question, language, entry_id, expected):
    assert entry_id in [entry["id"] for entry in search.search(question)]
    answer, _ = Faq(search, FakeChooser(entry_id)).answer(question, language)
    assert expected in answer


@pytest.mark.parametrize("question, language", UNKNOWN)
def test_unknown_question(search, question, language):
    answer, reason = Faq(search, FakeChooser(None)).answer(question, language)
    assert answer is None and question in reason


def test_entry_that_was_not_retrieved_is_refused(search):
    assert Faq(search, FakeChooser("invented_price")).answer("What is the visit charge?", "en")[0] is None


def test_llm_failure_gives_no_answer(search):
    answer, reason = Faq(search, FakeChooser(error=TimeoutError())).answer("What is the visit charge?", "en")
    assert answer is None and "LLM failed" in reason


@pytest.mark.real_llm
def test_real_gemini_answers_known_and_refuses_unknown(search):
    faq = Faq(search, make_chain(PROMPT, FaqChoice))
    for question, language, entry_id, expected in KNOWN:
        answer, reason = faq.answer(question, language)
        assert answer and expected in answer, (question, reason)
    for question, language in UNKNOWN:
        answer, reason = faq.answer(question, language)
        assert answer is None and "no answer" in reason, (question, answer, reason)
