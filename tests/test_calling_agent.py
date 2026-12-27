"""Stage 2 tests: the calling agent with scripted replies."""
import pytest

from app.calling_agent import MESSAGES, call_customer
from app.phone import ScriptedPhone, TypedPhone

HINDI_VISIT = 1
ENGLISH_VISIT = 2


def saved_responses(conn, visit_id):
    return conn.execute(
        "SELECT attempt, response_type, raw_input FROM call_responses WHERE visit_id = %s ORDER BY id", (visit_id,)
    ).fetchall()


def visit_and_slot_status(conn, visit_id):
    return conn.execute(
        "SELECT v.status, s.status FROM visits v JOIN schedule s ON s.visit_id = v.id WHERE v.id = %s", (visit_id,)
    ).fetchone()


@pytest.mark.parametrize("visit_id, language", [(HINDI_VISIT, "hi"), (ENGLISH_VISIT, "en")])
@pytest.mark.parametrize(
    "key, outcome, next_step, visit_status, slot_status",
    [
        ("1", "confirm", "detail_agent", "confirmed", "booked"),
        ("2", "cancel", "decision_agent", "cancelled", "cancelled"),
        ("3", "reschedule", "detail_agent", "pending", "booked"),
    ],
)
def test_each_choice(conn, visit_id, language, key, outcome, next_step, visit_status, slot_status):
    phone = ScriptedPhone([key])
    result = call_customer(conn, visit_id, phone)
    assert (result.outcome, result.next_step) == (outcome, next_step)
    assert saved_responses(conn, visit_id) == [(1, outcome, key)]
    assert visit_and_slot_status(conn, visit_id) == (visit_status, slot_status)
    assert phone.spoken == [MESSAGES[language]["menu"], MESSAGES[language][outcome].format(slot="9-11")]


def test_english_menu_wording():
    assert MESSAGES["en"]["menu"] == "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."


def test_wrong_key_repeats_menu_twice_then_human(conn):
    phone = ScriptedPhone(["7", "9", "hello"])
    result = call_customer(conn, ENGLISH_VISIT, phone)
    assert (result.outcome, result.next_step) == ("wrong_key", "human")
    assert phone.spoken.count(MESSAGES["en"]["menu"]) == 3
    assert saved_responses(conn, ENGLISH_VISIT) == [
        (1, "wrong_key", "7"), (2, "wrong_key", "9"), (3, "wrong_key", "hello"),
    ]
    assert visit_and_slot_status(conn, ENGLISH_VISIT) == ("needs_human", "booked")


def test_wrong_key_then_valid_key(conn):
    result = call_customer(conn, ENGLISH_VISIT, ScriptedPhone(["7", "7", "1"]))
    assert result.outcome == "confirm"
    assert [row[1] for row in saved_responses(conn, ENGLISH_VISIT)] == ["wrong_key", "wrong_key", "confirm"]


def test_no_answer_twice_is_unconfirmed_and_keeps_slot(conn):
    result = call_customer(conn, ENGLISH_VISIT, ScriptedPhone([None, None]))
    assert (result.outcome, result.next_step) == ("no_answer", "human")
    assert saved_responses(conn, ENGLISH_VISIT) == [(1, "no_answer", None), (2, "no_answer", None)]
    assert visit_and_slot_status(conn, ENGLISH_VISIT) == ("unconfirmed", "booked")


def test_answers_on_the_retry(conn):
    assert call_customer(conn, ENGLISH_VISIT, ScriptedPhone([None, "1"])).outcome == "confirm"


def test_do_not_call_customer_is_never_called(conn):
    conn.execute("UPDATE customers SET do_not_call = TRUE WHERE id = 2")
    phone = ScriptedPhone(["1"])
    result = call_customer(conn, ENGLISH_VISIT, phone)
    assert (result.outcome, result.next_step) == ("do_not_call", "human")
    assert phone.spoken == []
    assert saved_responses(conn, ENGLISH_VISIT) == []
    assert visit_and_slot_status(conn, ENGLISH_VISIT) == ("needs_human", "booked")


def test_cancelled_visit_is_not_called_again(conn):
    call_customer(conn, ENGLISH_VISIT, ScriptedPhone(["2"]))
    with pytest.raises(ValueError):
        call_customer(conn, ENGLISH_VISIT, ScriptedPhone(["1"]))


@pytest.mark.parametrize("typed, expected", [(" 1 ", "1"), ("", None)])
def test_typed_phone(monkeypatch, typed, expected):
    monkeypatch.setattr("builtins.input", lambda prompt: typed)
    assert TypedPhone().ask("menu") == expected
