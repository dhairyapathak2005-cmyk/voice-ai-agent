"""Stage 7 tests: MongoDB logs and LangSmith tracing. They use a temporary MongoDB database."""
from unittest.mock import MagicMock

import pytest
from langsmith.utils import tracing_is_enabled

from app import db, show_logs, tracing
from app.graph import build_graph, find_visits_to_call
from app.logs import MongoLog
from app.run_all import run_graph, scripted_human, scripted_phones
from app.scenarios import FakeFaq, FakeLLM


@pytest.fixture
def mongo(monkeypatch):
    monkeypatch.setattr(db, "MONGO_DATABASE", "logs_test")
    with db.connect_mongo() as client:
        client.drop_database("logs_test")
        yield client["logs_test"]
        client.drop_database("logs_test")


def run(conn, log):
    graph = build_graph(conn, scripted_phones(show=False), FakeLLM(), FakeFaq(), log)
    return run_graph(graph, find_visits_to_call(conn), scripted_human)


def test_calls_have_both_sides_and_the_extracted_json(conn, mongo):
    run(conn, MongoLog("run-1"))
    assert mongo.calls.count_documents({"run_id": "run-1"}) == 10

    call = mongo.calls.find_one({"visit_id": 1})
    assert [line["speaker"] for line in call["transcript"]] == ["agent", "customer", "agent", "agent", "customer", "agent"]
    assert call["transcript"][1]["text"] == "1"
    assert call["extracted"][0]["landmark"] == "Hanuman Mandir"
    assert call["outcome"] == "completed"

    no_answer = mongo.calls.find_one({"visit_id": 4})
    assert no_answer["transcript"][1] == {"speaker": "customer", "text": None}


def test_every_agent_logs_its_decisions_with_reasons(conn, mongo):
    run(conn, MongoLog("run-1"))
    assert set(mongo.decisions.distinct("agent")) == {
        "calling_agent", "detail_agent", "decision_agent", "human", "final_schedule"
    }
    assert mongo.decisions.count_documents({"run_id": {"$ne": "run-1"}}) == 0
    assert all(decision["reason"] for decision in mongo.decisions.find())


def test_show_logs(conn, mongo, capsys, monkeypatch):
    run(conn, MongoLog("run-1"))
    monkeypatch.setattr("sys.argv", ["show_logs"])
    monkeypatch.setattr("sys.stdout.reconfigure", lambda **_: None, raising=False)
    show_logs.main()
    printed = capsys.readouterr().out
    assert '"transcript"' in printed and '"extracted"' in printed
    assert "5 cases" in printed
    cases = printed.split("CASES SENT TO A HUMAN")[1]
    assert cases.index("Vikram Singh") < cases.index("Rohan Gupta")  # urgent first


def test_mongodb_down_warns_once_and_calls_continue(conn, monkeypatch, capsys):
    monkeypatch.setattr(db, "MONGO_URL", "mongodb://127.0.0.1:1")  # nothing listens there
    state = run(conn, MongoLog("run-1"))
    assert len(state["results"]) == 10 and len(state["final_schedule"]) == 12
    assert capsys.readouterr().out.count("WARNING: MongoDB is not working") == 1


def test_tracing_is_on_only_inside_traced_run(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(tracing, "Client", lambda **_: client)
    assert not tracing_is_enabled()
    with tracing.traced_run("test", ["tag"], "run-1", {}):
        assert tracing_is_enabled()
    assert not tracing_is_enabled()
    client.flush.assert_called()  # the upload is finished before the program goes on


def test_bad_langsmith_key_stops_before_any_call(monkeypatch):
    client = MagicMock()
    client.list_projects.side_effect = PermissionError("403")
    monkeypatch.setattr(tracing, "Client", lambda **_: client)
    with pytest.raises(SystemExit, match="LANGSMITH_API_KEY"):
        with tracing.traced_run("test", [], "run-1", {}):
            pytest.fail("the calls started")
