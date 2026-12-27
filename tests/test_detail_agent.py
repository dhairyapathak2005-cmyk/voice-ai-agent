"""Stage 3 tests. A fake LLM gives prepared answers, so no quota is used."""
import json
from pathlib import Path

import pytest
from langchain_core.exceptions import ModelRateLimitError

from app.detail_agent import MESSAGES, collect_details, extract
from app.keywords import has_danger, says_do_not_call
from app.llm import CallDetails, make_extractor
from app.phone import ScriptedPhone
from app.visits import free_slots, move_visit, set_status

VISIT = 2  # English customer, booked 9-11. Free slots in the mock data: 2-4 and 4-6.
EN = MESSAGES["en"]


class FakeLLM:
    """Returns prepared answers in order. An exception in the list is raised."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def invoke(self, _, config=None):
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeFaq:
    def __init__(self, answer=None):
        self.result = (answer, "test reason")

    def answer(self, question, language):
        return self.result


def said(intent="give_details", **fields):
    return CallDetails(**{"language": "en", "is_urgent": False, "needs_clarification": False, "intent": intent, **fields})


ALL = {"problem": "Not cooling", "landmark": "City Mall"}
VAGUE = said(needs_clarification=True, **ALL)


def run(conn, replies, llm, rescheduling=False, faq=None):
    if not rescheduling:
        set_status(conn, VISIT, "confirmed")  # they pressed 1
    phone = ScriptedPhone(replies)
    return collect_details(conn, VISIT, phone, llm, faq or FakeFaq(), rescheduling), phone


def saved(conn):
    """(visit status, booked slot or None)"""
    return conn.execute(
        "SELECT v.status, s.slot FROM visits v LEFT JOIN schedule s ON s.visit_id = v.id AND s.status = 'booked' "
        "WHERE v.id = %s", (VISIT,)
    ).fetchone()


def test_confirmed_customer_keeps_slot(conn):
    result, phone = run(conn, ["Not cooling, near City Mall"], FakeLLM(said(**ALL)))
    assert (result.outcome, result.next_step) == ("completed", "decision_agent")
    assert saved(conn) == ("confirmed", "9-11")
    assert conn.execute("SELECT problem, landmark FROM visits WHERE id = 2").fetchone() == ("Not cooling", "City Mall")
    assert conn.execute("SELECT response_type, raw_input FROM call_responses").fetchall() == [
        ("free_text", "Not cooling, near City Mall")
    ]


def test_reschedule_moves_to_free_slot(conn):
    result, phone = run(conn, ["..."], FakeLLM(said(preferred_slot="4-6", **ALL)), rescheduling=True)
    assert result.outcome == "completed"
    assert "2-4, 4-6" in phone.spoken[0]
    assert saved(conn) == ("rescheduled", "4-6")
    assert "9-11" in free_slots(conn)


def test_missing_details_are_asked_for(conn):
    llm = FakeLLM(said(problem="Not cooling"), said(landmark="City Mall"))
    result, phone = run(conn, ["not cooling", "City Mall"], llm)
    assert result.outcome == "completed"
    assert EN["landmark"] in phone.spoken[1] and EN["problem"] not in phone.spoken[1]


def test_details_never_given_goes_to_human(conn):
    result, _ = run(conn, ["hmm", "hmm"], FakeLLM(said("other"), said("other")))
    assert (result.outcome, result.next_step) == ("unclear", "human")


# Case 3
def test_not_home_overrides_confirmation(conn):
    llm = FakeLLM(said("not_home"), said(preferred_slot="4-6"), said(**ALL))
    result, phone = run(conn, ["Actually, I will not be home", "4-6", "..."], llm)
    assert phone.spoken[1].startswith(EN["not_home"])
    assert "2-4, 4-6" in phone.spoken[1] and "9-11" not in phone.spoken[1]
    assert result.outcome == "completed"
    assert saved(conn) == ("rescheduled", "4-6")


def test_not_home_at_all_goes_to_human_without_slot(conn):
    llm = FakeLLM(said("not_home"), said("not_home"), said("not_home"))
    result, _ = run(conn, ["not home", "not home all day", "no"], llm)
    assert result.next_step == "human"
    assert saved(conn) == ("needs_human", None)


# Case 4
def test_vague_time_offers_only_free_slots(conn):
    llm = FakeLLM(VAGUE, said(preferred_slot="2-4"))
    result, phone = run(conn, ["Come sometime after lunch, maybe", "2-4"], llm)
    assert phone.spoken[1] == EN["offer"].format(slots="2-4, 4-6")
    assert result.outcome == "completed"
    assert saved(conn) == ("rescheduled", "2-4")


@pytest.mark.parametrize("rescheduling", [False, True])
def test_vague_twice_goes_to_human(conn, rescheduling):
    result, phone = run(conn, ["maybe", "maybe"], FakeLLM(VAGUE, VAGUE), rescheduling)
    assert (result.outcome, result.next_step) == ("unclear", "human")
    assert len(phone.spoken) == 3  # question, one offer, handoff message
    assert saved(conn) == ("needs_human", "9-11")


# Case 5
def test_full_slot_says_so_and_offers_free_slots(conn):
    llm = FakeLLM(said(preferred_slot="11-1", **ALL), said(preferred_slot="4-6"))
    result, phone = run(conn, ["11-1", "4-6"], llm)
    assert phone.spoken[1] == "Sorry, 11-1 is already full. These times are free tomorrow: 2-4, 4-6. Which one do you want?"
    assert saved(conn) == ("rescheduled", "4-6")


def test_no_free_slot_at_all_goes_to_human(conn):
    move_visit(conn, 1, "2-4")
    move_visit(conn, 3, "4-6")
    # Fill the two places that those moves freed
    conn.execute("INSERT INTO visits (customer_id, appliance) VALUES (11, 'TV'), (12, 'TV')")
    assert move_visit(conn, 11, "9-11") and move_visit(conn, 12, "9-11")
    result, _ = run(conn, [], FakeLLM(), rescheduling=True)
    assert (result.outcome, result.next_step) == ("no_free_slot", "human")


# Case 6
def test_burning_smell_is_urgent_without_the_llm(conn):
    llm = FakeLLM()
    result, phone = run(conn, ["There is a burning smell"], llm)
    assert (result.outcome, result.next_step) == ("urgent", "human")
    assert phone.spoken[-1] == EN["danger"]
    assert llm.calls == 0
    assert conn.execute("SELECT status, is_urgent FROM visits WHERE id = 2").fetchone() == ("needs_human", True)


def test_llm_can_also_mark_urgent(conn):
    result, _ = run(conn, ["the plug is melting"], FakeLLM(said(is_urgent=True)))
    assert result.outcome == "urgent"


@pytest.mark.parametrize("reply", [
    "burning smell", "Smoke is coming out", "I saw sparks", "it gave me a shock",
    "jalne ki badbu aa rahi hai", "dhuan nikal raha hai", "chingari nikli", "current lag raha hai", "jhatka laga",
    "जलने की बदबू आ रही है", "धुआँ निकल रहा है", "धुआं", "चिंगारी निकली", "करंट लगता है", "झटका लगा", "आग लग गई",
])
def test_danger_words(reply):
    assert has_danger(reply)


@pytest.mark.parametrize("reply", [
    "The burner knob is loose", "jaldi aana", "aage wali gali", "current slot is fine",
    "जल्दी आइए", "मंदिर से आगे", "जल नहीं आ रहा",
])
def test_harmless_words(reply):
    assert not has_danger(reply)


# Case 8
def test_do_not_call_again(conn):
    result, phone = run(conn, ["Do not call me again"], FakeLLM(said("do_not_call")))
    assert (result.outcome, result.next_step) == ("do_not_call", "human")
    assert phone.spoken[-1] == EN["goodbye"]
    assert conn.execute("SELECT do_not_call FROM customers WHERE id = 2").fetchone() == (True,)
    assert saved(conn) == ("needs_human", "9-11")


def test_do_not_call_works_when_the_llm_is_down(conn):
    llm = FakeLLM(TimeoutError(), TimeoutError())
    result, _ = run(conn, ["mujhe dobara call mat karna"], llm)
    assert result.outcome == "do_not_call"
    assert llm.calls == 0
    assert conn.execute("SELECT do_not_call FROM customers WHERE id = 2").fetchone() == (True,)


def test_danger_and_do_not_call_together(conn):
    result, _ = run(conn, ["It gave me a shock. Do not call me again"], FakeLLM())
    assert result.outcome == "urgent"
    assert conn.execute("SELECT do_not_call FROM customers WHERE id = 2").fetchone() == (True,)


@pytest.mark.parametrize("reply", [
    "Do not call me again", "Don't call me", "don\u2019t call me anymore", "Stop calling me", "never call me again",
    "Come at 4 but do not call me again", "mujhe dobara call mat karna", "phone mat karo", "call na karein",
    "call nahi karna phir", "मुझे दोबारा कॉल मत करना", "फ़ोन मत करो", "फोन मत कीजिए", "अब कॉल न करें",
])
def test_do_not_call_words(reply):
    assert says_do_not_call(reply)


@pytest.mark.parametrize("reply", [
    "Please call me again", "Do not call me before 10", "Why don't you call me tomorrow", "Don't call the electrician",
    "subah call mat karna", "aane se pehle call karna", "सुबह 10 बजे से पहले कॉल मत करना", "आने से पहले कॉल करना",
])
def test_calls_are_still_allowed(reply):
    assert not says_do_not_call(reply)


def test_cancel_in_words_goes_to_human(conn):
    result, _ = run(conn, ["..."], FakeLLM(said("cancel")))
    assert (result.outcome, result.next_step) == ("cancel_request", "human")


# Questions (Stage 4). tests/test_rag.py tests the answers themselves.
def test_known_answer_then_back_to_the_details(conn):
    llm = FakeLLM(said("question", question="Visit charge?"), said(**ALL))
    result, phone = run(conn, ["visit charge?", "..."], llm, faq=FakeFaq("It is 299 rupees."))
    assert phone.spoken[1] == "It is 299 rupees."
    assert phone.spoken[2] == phone.spoken[0]  # the same detail question again
    assert result.outcome == "completed"


def test_question_with_details_keeps_the_details(conn):
    llm = FakeLLM(said("question", question="Visit charge?", preferred_slot="4-6", **ALL))
    result, phone = run(conn, ["..."], llm, faq=FakeFaq("It is 299 rupees."))
    assert phone.spoken[1] == "It is 299 rupees."
    assert result.outcome == "completed"
    assert saved(conn) == ("rescheduled", "4-6")


def test_sixth_question_goes_to_human(conn):
    llm = FakeLLM(*[said("question")] * 6)
    result, phone = run(conn, ["?"] * 6, llm, faq=FakeFaq("An answer."))
    assert (result.outcome, result.next_step) == ("too_many_questions", "human")
    assert phone.spoken.count("An answer.") == 5


# Case 7
def test_unknown_answer_goes_to_human(conn):
    result, phone = run(conn, ["repair cost?"], FakeLLM(said("question")), faq=FakeFaq(None))
    assert (result.outcome, result.next_step) == ("question", "human")
    assert phone.spoken[-1] == EN["unknown"]


def test_llm_fails_once_then_works(conn):
    llm = FakeLLM(TimeoutError(), said(**ALL))
    result, _ = run(conn, ["..."], llm)
    assert result.outcome == "completed"
    assert llm.calls == 2


@pytest.mark.parametrize("failure", [TimeoutError(), None])
def test_llm_fails_twice_goes_to_human(conn, failure):
    llm = FakeLLM(failure, failure)
    result, _ = run(conn, ["my reply"], llm)
    assert (result.outcome, result.next_step) == ("llm_failed", "human")
    assert llm.calls == 2
    assert conn.execute("SELECT raw_input FROM call_responses").fetchone() == ("my reply",)


@pytest.mark.parametrize("message, seconds", [
    ("429 RESOURCE_EXHAUSTED. Please retry in 12.5s.", 12.5),
    ("{'@type': 'RetryInfo', 'retryDelay': '31s'}", 31),
    ("Please retry in 3600s.", 40),  # never longer than 40 seconds
    ("Please retry in 500ms.", 0.5),
    ("429 with no suggestion", None),
])
def test_rate_limit_waits_as_suggested(waits, message, seconds):
    assert extract(FakeLLM(ModelRateLimitError(message), said()), "?", "hi") is not None
    assert waits == ([] if seconds is None else [seconds])


def test_no_wait_for_other_errors_or_after_the_last_try(waits):
    assert extract(FakeLLM(TimeoutError("retry in 9s"), ModelRateLimitError("Please retry in 9s")), "?", "hi") is None
    assert waits == []


def test_devanagari_reply_is_always_hindi():
    assert extract(FakeLLM(said(language="hinglish")), "?", "लंच के बाद").language == "hi"


def test_no_answer_twice_goes_to_human(conn):
    result, _ = run(conn, [None, None], FakeLLM())
    assert (result.outcome, result.next_step) == ("no_answer", "human")


def test_fine_tuning_examples_match_our_json_format():
    path = Path(__file__).parent.parent / "data" / "fine_tuning.jsonl"
    examples = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(examples) == 10
    languages = [example["output"]["language"] for example in examples]
    assert {language: languages.count(language) for language in languages} == {"en": 4, "hi": 3, "hinglish": 3}
    for example in examples:
        assert CallDetails(**example["output"]).model_dump() == example["output"]


@pytest.mark.real_llm
def test_real_gemini_reads_hinglish():
    details = make_extractor().invoke({
        "question": EN["ask_confirmed"].format(slot="9-11"),
        "reply": "Fridge thanda nahi kar raha, City Mall ke paas, 3 baje aa jao",
    })
    assert details.problem
    assert "city mall" in details.landmark.lower()
    assert details.preferred_slot == "2-4"
    assert details.language == "hinglish"
    assert not details.is_urgent and not details.needs_clarification
