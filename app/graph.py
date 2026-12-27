"""The LangGraph workflow. Each node calls an existing agent function.

load_next_visit -> calling_agent -> detail_agent -> save_result -> load_next_visit ...
After the last call: decision_agent -> human_review -> final_schedule
"""
import operator
from typing import Annotated, Optional, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.calling_agent import call_customer
from app.decision_agent import apply_human_choices, get_decisions, get_report, run_decisions
from app.detail_agent import collect_details
from app.logs import NoLog
from app.visits import send_to_human

RECURSION_LIMIT = 100  # 10 customers need about 45 steps: 4 each, plus the ending


class State(TypedDict, total=False):
    """Simple data only. Connections, phones and LLMs are given to build_graph()."""

    visits_to_call: list[int]
    current_visit: Optional[int]
    current_result: dict                          # the latest agent's result for this visit
    results: Annotated[list[dict], operator.add]  # each finished call is added to the list
    human_queue: list[dict]
    human_choices: list[dict]
    final_schedule: list[dict]


def find_visits_to_call(conn):
    rows = conn.execute(
        "SELECT v.id FROM visits v JOIN schedule s ON s.visit_id = v.id AND s.status = 'booked' "
        "WHERE v.status = 'pending' AND s.visit_date = CURRENT_DATE + 1 ORDER BY v.id"
    )
    return [row[0] for row in rows]


def route_after_load(state):
    return "decision_agent" if state["current_visit"] is None else "calling_agent"


def route_after_call(state):
    return "detail_agent" if state["current_result"]["next_step"] == "detail_agent" else "save_result"


def route_after_decision(state):
    return "human_review" if state["human_queue"] else "final_schedule"


def human_review(state):
    # This node restarts from the top when it resumes, so it must not write to the database.
    choices = interrupt({"cases": state["human_queue"], "options": ["keep", "free", "callback"]})
    return {"human_choices": choices}


def build_graph(conn, get_phone, extractor, faq, log=NoLog()):
    """get_phone(visit_id) must return the same phone for the whole call."""

    def get_transcript(visit_id):
        try:
            return get_phone(visit_id).transcript
        except Exception:  # the phone itself was broken
            return []

    def run_safely(visit_id, name, agent):
        """An error in one call sends that customer to a human. The other calls go on."""
        try:
            answer = agent()
            result = {
                "outcome": answer.outcome,
                "next_step": answer.next_step,
                "reason": answer.reason,
                "extracted": [details.model_dump() for details in getattr(answer, "extracted", [])],
            }
        except Exception as error:
            reason = f"Technical error during the call ({type(error).__name__})."
            send_to_human(conn, visit_id, reason)
            result = {"outcome": "error", "next_step": "human", "reason": reason, "extracted": []}
        log.save_decisions(name, [{"visit_id": visit_id, "decision": result["outcome"], "reason": result["reason"]}])
        return {"current_result": result}

    def load_next_visit(state):
        waiting = state["visits_to_call"]
        return {"current_visit": waiting[0] if waiting else None, "visits_to_call": waiting[1:]}

    def calling_agent(state):
        visit_id = state["current_visit"]
        return run_safely(visit_id, "calling_agent", lambda: call_customer(conn, visit_id, get_phone(visit_id)))

    def detail_agent(state):
        visit_id = state["current_visit"]
        rescheduling = state["current_result"]["outcome"] == "reschedule"
        return run_safely(
            visit_id, "detail_agent",
            lambda: collect_details(conn, visit_id, get_phone(visit_id), extractor, faq, rescheduling),
        )

    def save_result(state):
        visit_id, result = state["current_visit"], state["current_result"]
        log.save_call(visit_id, get_transcript(visit_id), result)
        return {"results": [{"visit_id": visit_id, **result}]}

    def decision_agent(state):
        run_decisions(conn)
        log.save_decisions("decision_agent", get_decisions(conn))
        _, humans, _ = get_report(conn)  # urgent first
        return {"human_queue": [{"visit_id": row[0], "customer": row[1], "reason": row[2]} for row in humans]}

    def final_schedule(state):
        choices = state.get("human_choices", [])
        apply_human_choices(conn, choices)
        log.save_decisions("human", [
            {"visit_id": item["visit_id"], "decision": item["choice"], "reason": "Chosen by a human."} for item in choices
        ])
        log.save_decisions("final_schedule", get_decisions(conn))
        schedule, _, _ = get_report(conn)
        names = ("technician", "slot", "customer", "decision", "reason")
        return {"final_schedule": [dict(zip(names, row)) for row in schedule]}

    graph = StateGraph(State)
    for node in (load_next_visit, calling_agent, detail_agent, save_result, decision_agent, human_review, final_schedule):
        graph.add_node(node.__name__, node)

    graph.add_edge(START, "load_next_visit")
    graph.add_conditional_edges("load_next_visit", route_after_load, ["calling_agent", "decision_agent"])
    graph.add_conditional_edges("calling_agent", route_after_call, ["detail_agent", "save_result"])
    graph.add_edge("detail_agent", "save_result")
    graph.add_edge("save_result", "load_next_visit")
    graph.add_conditional_edges("decision_agent", route_after_decision, ["human_review", "final_schedule"])
    graph.add_edge("human_review", "final_schedule")
    graph.add_edge("final_schedule", END)
    return graph.compile(checkpointer=InMemorySaver())
