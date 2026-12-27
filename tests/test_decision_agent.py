"""Stage 5 tests: the decision agent."""
import psycopg
import pytest

from app import decision_agent
from app.calling_agent import call_customer
from app.decision_agent import choose_place, get_report, run_decisions
from app.phone import ScriptedPhone
from app.visits import free_places, free_slot, move_visit, send_to_human, set_status

# Waiting list in the mock data, longest first: Arjun 9-11, Pooja 2-4, Daniel any, Kavita 4-6.
# Free places at the start: technician 3 at 2-4 and at 4-6.


@pytest.fixture
def all_confirmed(conn):
    conn.execute("UPDATE visits SET status = 'confirmed'")
    return conn


def decision(conn, visit_id):
    """(decision, reason, booked slot or None)"""
    return conn.execute(
        "SELECT v.decision, v.decision_reason, s.slot FROM visits v "
        "LEFT JOIN schedule s ON s.visit_id = v.id AND s.status = 'booked' WHERE v.id = %s", (visit_id,)
    ).fetchone()


def placed(conn):
    """{customer: slot} for everyone booked from the waiting list."""
    return dict(conn.execute(
        "SELECT c.name, s.slot FROM waiting_list w JOIN customers c ON c.id = w.customer_id "
        "JOIN schedule s ON s.visit_id = w.visit_id AND s.status = 'booked' WHERE w.status = 'scheduled'"
    ).fetchall())


def still_waiting(conn):
    return {name: reason for name, _, reason in get_report(conn)[2]}


def everything(conn):
    return [conn.execute(f"SELECT * FROM {table} ORDER BY id").fetchall() for table in ("visits", "schedule", "waiting_list")]


# Decisions about visits

def test_confirmed_and_rescheduled_are_kept(all_confirmed):
    conn = all_confirmed
    move_visit(conn, 2, "4-6")
    run_decisions(conn)
    assert decision(conn, 1) == ("keep", "Customer confirmed 9-11.", "9-11")
    assert decision(conn, 2) == ("keep", "Customer moved to 4-6.", "4-6")


def test_cancelled_slot_is_freed_and_filled(all_confirmed):
    conn = all_confirmed
    set_status(conn, 1, "cancelled")  # the slot was not freed yet: the decision agent must do it
    run_decisions(conn)
    assert decision(conn, 1)[0] == "free" and decision(conn, 1)[2] is None
    assert placed(conn)["Arjun Reddy"] == "9-11"


@pytest.mark.parametrize("status, reason", [
    ("unconfirmed", "No answer 2 times."),
    ("needs_human", "No clear free slot after asking again."),
    ("needs_human", "The FAQ has no answer to: repair cost?"),
    ("needs_human", "LLM failed twice, so the reply was not understood."),
])
def test_human_cases_keep_their_slot(all_confirmed, status, reason):
    conn = all_confirmed
    send_to_human(conn, 1, reason, status)
    run_decisions(conn)
    assert decision(conn, 1) == ("human", f"{reason} Slot 9-11 is kept.", "9-11")
    assert "Arjun Reddy" in still_waiting(conn)  # wanted 9-11, but it was not given away


def test_human_case_without_a_slot(all_confirmed):
    conn = all_confirmed
    free_slot(conn, 1, "Customer will not be home")
    send_to_human(conn, 1, "No clear free slot after asking again.")
    run_decisions(conn)
    assert decision(conn, 1) == ("human", "No clear free slot after asking again. They have no slot.", None)


def test_do_not_call_goes_to_human_and_keeps_slot(all_confirmed):
    conn = all_confirmed
    conn.execute("UPDATE customers SET do_not_call = TRUE WHERE id = 1")
    run_decisions(conn)
    assert decision(conn, 1) == ("human", "Customer asked not to be called. Slot 9-11 is kept.", "9-11")


def test_unfinished_call_goes_to_human(all_confirmed):
    conn = all_confirmed
    set_status(conn, 1, "pending")
    run_decisions(conn)
    assert decision(conn, 1) == ("human", "The call was not finished. Slot 9-11 is kept.", "9-11")


def test_urgent_is_first_on_the_human_list(all_confirmed):
    conn = all_confirmed
    send_to_human(conn, 1, "Wrong key 3 times.")
    send_to_human(conn, 9, "Danger keyword in the reply.")
    conn.execute("UPDATE visits SET is_urgent = TRUE WHERE id = 9")
    run_decisions(conn)
    humans = get_report(conn)[1]
    assert [row[0] for row in humans] == [9, 1]
    assert humans[0][2].startswith("URGENT")


def test_calling_agent_reason_reaches_the_human_list(all_confirmed):
    conn = all_confirmed
    set_status(conn, 2, "pending")
    call_customer(conn, 2, ScriptedPhone([None, None]))
    run_decisions(conn)
    assert decision(conn, 2) == ("human", "No answer 2 times. Slot 9-11 is kept.", "9-11")


def test_every_visit_gets_a_one_line_reason(all_confirmed):
    run_decisions(all_confirmed)
    for name, reason in all_confirmed.execute("SELECT decision, decision_reason FROM visits").fetchall():
        assert name and reason and "\n" not in reason


# Waiting list

def test_longest_waiting_is_first(all_confirmed):
    run_decisions(all_confirmed)
    # 2-4 and 4-6 are free. Daniel (any slot) has waited longer than Kavita, so he gets 4-6.
    assert placed(all_confirmed) == {"Pooja Mishra": "2-4", "Daniel Thomas": "4-6"}
    assert still_waiting(all_confirmed) == {
        "Arjun Reddy": "Still waiting: 9-11 is full tomorrow.",
        "Kavita Joshi": "Still waiting: 4-6 is full tomorrow.",
    }


def test_any_slot_customer_takes_one_nobody_wants(all_confirmed):
    conn = all_confirmed
    set_status(conn, 4, "cancelled")  # frees 11-1, which nobody waiting prefers
    run_decisions(conn)
    assert placed(conn) == {"Pooja Mishra": "2-4", "Daniel Thomas": "11-1", "Kavita Joshi": "4-6"}


@pytest.mark.parametrize("preferred, places, wanted, expected", [
    ("2-4", [("9-11", 1), ("2-4", 3)], [], ("2-4", 3)),
    ("2-4", [("9-11", 1)], [], None),
    (None, [], [], None),
    (None, [("9-11", 1), ("4-6", 1)], ["9-11"], ("4-6", 1)),
    (None, [("9-11", 1), ("2-4", 1), ("2-4", 2)], ["9-11", "2-4"], ("2-4", 1)),  # 2-4 has a spare place
    (None, [("9-11", 1)], ["9-11"], ("9-11", 1)),  # no other choice
])
def test_choose_place(preferred, places, wanted, expected):
    assert choose_place(preferred, places, wanted) == expected


def test_do_not_call_customer_is_skipped(all_confirmed):
    conn = all_confirmed
    conn.execute("UPDATE customers SET do_not_call = TRUE WHERE id = 12")  # Pooja
    run_decisions(conn)
    assert "Pooja Mishra" not in placed(conn)
    assert still_waiting(conn)["Pooja Mishra"] == "Skipped: customer asked not to be called."
    assert placed(conn)["Daniel Thomas"] == "2-4"  # Pooja's wish no longer counts


def test_new_visit_has_the_waiting_customers_details(all_confirmed):
    run_decisions(all_confirmed)
    assert all_confirmed.execute(
        "SELECT v.appliance, v.problem, v.status, v.decision FROM visits v JOIN waiting_list w ON w.visit_id = v.id "
        "WHERE w.customer_id = 12"
    ).fetchone() == ("Washing machine", "Not draining", "pending", "keep")


# Safety

def test_running_twice_changes_nothing(all_confirmed):
    conn = all_confirmed
    set_status(conn, 1, "cancelled")
    send_to_human(conn, 5, "Wrong key 3 times.")
    run_decisions(conn)
    first = everything(conn)
    run_decisions(conn)
    assert everything(conn) == first


def test_failed_booking_leaves_nothing_behind(all_confirmed, monkeypatch):
    conn = all_confirmed
    before = everything(conn)
    # Pretend a taken place is free. The database must refuse, and everything must be undone.
    monkeypatch.setattr(decision_agent, "free_places", lambda conn: [("9-11", 1)])
    with pytest.raises(psycopg.errors.UniqueViolation):
        run_decisions(conn)
    assert everything(conn) == before


def test_technician_places_are_never_double_booked(all_confirmed):
    conn = all_confirmed
    for visit_id in (1, 4, 7, 9):
        set_status(conn, visit_id, "cancelled")
    run_decisions(conn)
    booked = conn.execute("SELECT technician_id, slot FROM schedule WHERE status = 'booked'").fetchall()
    assert len(booked) == len(set(booked))
    assert len(booked) + len(free_places(conn)) == 12
