"""Run all 10 scripted customers through the graph, from the first call to the final schedule.

Run: python -m app.run_all [--real-llm] [--ask] [--save] [--trace] [--fail-demo]
"""
import argparse
import sys
import uuid
from contextlib import nullcontext

from langgraph.types import Command

from app.db import connect_postgres
from app.decision_agent import print_report
from app.graph import RECURSION_LIMIT, build_graph, find_visits_to_call
from app.logs import MongoLog, NoLog, new_run_id
from app.phone import ScriptedPhone
from app.scenarios import HUMAN_CHOICES, SCRIPTS, FakeFaq, FakeLLM
from app.setup_db import rebuild


def scripted_phones(show):
    """Return get_phone(visit_id), which gives the same phone for the whole call."""
    phones = {}

    def get_phone(visit_id):
        if visit_id not in phones:
            title, replies = SCRIPTS[visit_id]
            if show:
                print(f"\nVisit {visit_id} - {title}")
            phones[visit_id] = ScriptedPhone(replies, show)
        return phones[visit_id]

    return get_phone


def scripted_human(review):
    return [
        {"visit_id": case["visit_id"], "choice": HUMAN_CHOICES.get(case["visit_id"], "callback")}
        for case in review["cases"]
    ]


def typed_human(review):
    choices = []
    for case in review["cases"]:
        question = f"  {case['customer']}: {'/'.join(review['options'])}? "
        while (choice := input(question).strip().lower()) not in review["options"]:
            print("  Please type one of the options.")
        choices.append({"visit_id": case["visit_id"], "choice": choice})
    return choices


def make_llms(options):
    """Return (extractor, faq)."""
    if not (options.real_llm or options.fail_demo):
        return FakeLLM(), FakeFaq()
    from app.llm import make_extractor

    if options.fail_demo:
        return make_extractor(model="gemini-invalid-model-name"), FakeFaq()
    from app.rag import make_faq  # slow to load, so only when needed

    return make_extractor(), make_faq()


def start_trace(options, run_id, visit_ids):
    if not options.trace:
        return nullcontext()
    from app.tracing import traced_run

    kind = "failed LLM" if options.fail_demo else "full run"
    llm = "real-gemini" if options.real_llm else "invalid-model" if options.fail_demo else "fake-llm"
    return traced_run(f"Voice agent: {kind}", ["voice-ai-agent", llm], run_id, {"visits_to_call": visit_ids})


def run_graph(graph, visit_ids, ask_human):
    """Run to the end, pausing once for the human if there are human cases."""
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": RECURSION_LIMIT, "run_name": "Calls and decisions"}
    state = graph.invoke({"visits_to_call": visit_ids, "results": []}, config)
    if "__interrupt__" in state:
        choices = ask_human(state["__interrupt__"][0].value)
        state = graph.invoke(Command(resume=choices), {**config, "run_name": "After the human review"})
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--real-llm", action="store_true", help="use real Gemini (about 12 calls)")
    parser.add_argument("--ask", action="store_true", help="you make the human choices")
    parser.add_argument("--save", action="store_true", help="RESET the mock data, then save the results")
    parser.add_argument("--trace", action="store_true", help="send this run (mock data) to LangSmith")
    parser.add_argument("--fail-demo", action="store_true", help="one customer, with an invalid Gemini model name")
    options = parser.parse_args()
    if options.fail_demo and (options.save or options.real_llm):
        parser.error("--fail-demo cannot be used with --save or --real-llm")
    sys.stdout.reconfigure(encoding="utf-8")  # so Windows can print Hindi

    run_id = new_run_id()
    print(f"Run {run_id}")
    extractor, faq = make_llms(options)

    def ask_human(review):
        print("\nTHE GRAPH IS PAUSED FOR A HUMAN")
        for case in review["cases"]:
            print(f"  visit {case['visit_id']:<3} {case['customer']:<14} {case['reason']}")
        choices = typed_human(review) if options.ask else scripted_human(review)
        print("\nHUMAN CHOICES")
        for item in choices:
            print(f"  visit {item['visit_id']:<3} {item['choice']}")
        return choices

    conn = connect_postgres()
    try:
        rebuild(conn)  # not saved yet
        if options.save:
            conn.commit()
            conn.autocommit = True  # from now on, every step is saved at once
        # Without --save nothing is ever committed, and everything is undone at the end.
        if options.fail_demo:  # call only visit 1; the other nine have already confirmed
            conn.execute("UPDATE visits SET status = 'confirmed' WHERE id > 1")
        visit_ids = find_visits_to_call(conn)
        # Demos save nothing, so they leave nothing in MongoDB either
        log = MongoLog(run_id) if options.save else NoLog()
        graph = build_graph(conn, scripted_phones(show=True), extractor, faq, log)
        with start_trace(options, run_id, visit_ids) as trace:
            state = run_graph(graph, visit_ids, ask_human)
            if trace:
                trace.end(outputs={"results": state["results"], "final_schedule": state["final_schedule"]})
        if trace:
            print(f"Trace id: {trace.id}")

        print("\nCALL RESULTS")
        for result in state["results"]:
            print(f"  visit {result['visit_id']:<3} {result['outcome']:<12} {result['reason']}")
        print_report(conn)
        print(f"\nSaved. To see the logs: python -m app.show_logs {run_id}" if options.save else "\nThis was a demo, so the changes are undone.")
    finally:
        if not options.save:
            conn.rollback()
        conn.close()


if __name__ == "__main__":
    main()
