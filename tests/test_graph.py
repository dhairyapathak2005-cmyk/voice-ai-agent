"""Stage 6 tests: the whole graph with scripted customers and the fake LLM."""
import json
import sys

import pytest

from app import db, run_all
from app import graph as graph_module
from app.decision_agent import get_report, run_decisions
from app.draw_graph import MERMAID_FILE, mermaid_text
from app.graph import build_graph, find_visits_to_call
from app.run_all import run_graph, scripted_human, scripted_phones
from app.scenarios import FakeFaq, FakeLLM


def run(conn, ask_human=scripted_human, get_phone=None):
    graph = build_graph(conn, get_phone or scripted_phones(show=False), FakeLLM(), FakeFaq())
    return run_graph(graph, find_visits_to_call(conn), ask_human)


def everyone(choice):
    return lambda review: [{"visit_id": case["visit_id"], "choice": choice} for case in review["cases"]]


def schedule_of(state):
    return {(row["technician"], row["slot"]): row["customer"] for row in state["final_schedule"]}


def test_all_ten_customers_and_all_eight_cases(conn):
    state = run(conn)
    assert {result["visit_id"]: result["outcome"] for result in state["results"]} == {
        1: "completed",
        2: "completed",     # case 3: not home, moved to 4-6
        3: "wrong_key",     # case 1
        4: "no_answer",     # case 2
        5: "cancel",
        6: "completed",     # case 4: vague, then chose 2-4
        7: "urgent",        # case 6
        8: "completed",     # case 5: 4-6 was full, chose 11-1
        9: "do_not_call",   # case 8
        10: "question",     # case 7
    }
    assert schedule_of(state) == {
        ("Ravi", "9-11"): "Aarav Sharma", ("Ravi", "11-1"): "Meera Iyer",
        ("Ravi", "2-4"): "Vikram Singh", ("Ravi", "4-6"): "Kavita Joshi",  # freed by the human, then refilled
        ("Sunita", "9-11"): "Arjun Reddy", ("Sunita", "11-1"): "Fatima Ali",
        ("Sunita", "2-4"): "Pooja Mishra", ("Sunita", "4-6"): "Neha Verma",
        ("Imran", "9-11"): "Rohan Gupta", ("Imran", "11-1"): "Daniel Thomas",
        ("Imran", "2-4"): "Ananya Das", ("Imran", "4-6"): "Priya Nair",
    }


def test_only_confirm_and_reschedule_reach_the_detail_agent(conn, monkeypatch):
    seen = []
    real = graph_module.collect_details
    monkeypatch.setattr(graph_module, "collect_details", lambda c, visit_id, *rest: seen.append(visit_id) or real(c, visit_id, *rest))
    run(conn)
    assert seen == [1, 2, 6, 7, 8, 9, 10]


def test_human_is_asked_once_with_all_cases_urgent_first(conn):
    reviews = []

    def human(review):
        reviews.append(review)
        # Nothing the human can decide has been applied yet
        assert conn.execute("SELECT count(*) FROM visits WHERE human_choice IS NOT NULL").fetchone() == (0,)
        return scripted_human(review)

    run(conn, human)
    assert len(reviews) == 1
    assert [case["visit_id"] for case in reviews[0]["cases"]] == [7, 3, 4, 9, 10]
    assert reviews[0]["options"] == ["keep", "free", "callback"]


def test_keep_settles_the_visit(conn):
    run(conn, everyone("keep"))
    assert get_report(conn)[1] == []  # nobody is left on the human list
    assert conn.execute("SELECT status, decision, decision_reason FROM visits WHERE id = 7").fetchone() == (
        "confirmed", "keep", "Human kept the 2-4 slot."
    )


def test_free_gives_the_slot_away(conn):
    state = run(conn, everyone("free"))
    assert get_report(conn)[1] == []
    assert conn.execute("SELECT status, decision FROM visits WHERE id = 9").fetchone() == ("cancelled", "free")
    assert schedule_of(state)["Ravi", "4-6"] == "Kavita Joshi"


def test_callback_stays_on_the_human_list_with_its_slot(conn):
    state = run(conn, everyone("callback"))
    humans = get_report(conn)[1]
    assert [row[0] for row in humans] == [7, 3, 4, 9, 10]
    assert all(row[2].endswith("is kept. A human will call back.") for row in humans)
    assert schedule_of(state)["Ravi", "4-6"] == "Suresh Patel"


def test_running_the_decision_agent_later_respects_the_human(conn):
    run(conn)
    before = get_report(conn)
    run_decisions(conn)
    assert get_report(conn) == before


def test_error_in_one_call_does_not_stop_the_others(conn):
    phones = scripted_phones(show=False)

    def broken_phone(visit_id):
        if visit_id == 2:
            raise ConnectionError("line is dead")
        return phones(visit_id)

    state = run(conn, get_phone=broken_phone)
    assert len(state["results"]) == 10
    assert (state["results"][1]["outcome"], state["results"][1]["next_step"]) == ("error", "human")
    assert 2 in [case["visit_id"] for case in state["human_queue"]]
    assert conn.execute("SELECT status FROM visits WHERE id = 2").fetchone() == ("needs_human",)


def test_error_in_the_detail_agent_goes_to_human(conn, monkeypatch):
    def broken(*_):
        raise RuntimeError("bug")

    monkeypatch.setattr(graph_module, "collect_details", broken)
    state = run(conn)
    assert len(state["results"]) == 10
    assert state["results"][0]["reason"] == "Technical error during the call (RuntimeError)."


def test_no_human_cases_means_no_pause(conn):
    conn.execute("UPDATE visits SET status = 'confirmed'")

    def nobody(review):
        pytest.fail("the human was asked")

    state = run(conn, nobody)
    assert state["results"] == [] and len(state["final_schedule"]) == 12


def test_state_holds_only_simple_data(conn):
    json.dumps(run(conn))  # fails if there is a connection, phone or LLM in it


def test_saved_diagram_matches_the_graph():
    assert MERMAID_FILE.read_text(encoding="utf-8") == mermaid_text()


@pytest.fixture
def empty_database(monkeypatch):
    """A temporary database, so these tests can never touch your saved data."""
    admin = db.connect_postgres(autocommit=True)
    admin.execute("DROP DATABASE IF EXISTS run_all_test")
    admin.execute("CREATE DATABASE run_all_test")
    monkeypatch.setattr(db, "POSTGRES_URL", db.POSTGRES_URL.rsplit("/", 1)[0] + "/run_all_test")
    monkeypatch.setattr(db, "MONGO_DATABASE", "run_all_test")
    yield
    with db.connect_mongo() as client:
        client.drop_database("run_all_test")
    admin.execute("DROP DATABASE run_all_test")
    admin.close()


@pytest.mark.parametrize("arguments, saved", [([], False), (["--save"], True)])
def test_run_all_saves_only_when_asked(empty_database, monkeypatch, arguments, saved):
    monkeypatch.setattr(sys, "argv", ["run_all", *arguments])
    monkeypatch.setattr(sys.stdout, "reconfigure", lambda **_: None, raising=False)
    run_all.main()
    with db.connect_postgres() as conn:
        tables_exist = conn.execute("SELECT to_regclass('visits') IS NOT NULL").fetchone()[0]
        assert tables_exist == saved
        if saved:
            assert conn.execute("SELECT count(*) FROM call_responses").fetchone()[0] == 25
    with db.connect_mongo() as client:
        assert client["run_all_test"].calls.count_documents({}) == (10 if saved else 0)
        assert (client["run_all_test"].decisions.count_documents({}) > 0) == saved
