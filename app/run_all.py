"""Run all 10 scripted customers through the graph, from the first call to the final schedule.

Run: python -m app.run_all [--real-llm] [--ask] [--save]
"""
import argparse
import sys
import uuid

from langgraph.types import Command

from app.db import connect_postgres
from app.decision_agent import print_report
from app.graph import RECURSION_LIMIT, build_graph, find_visits_to_call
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


def run_graph(graph, visit_ids, ask_human):
    """Run to the end, pausing once for the human if there are human cases."""
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": RECURSION_LIMIT}
    state = graph.invoke({"visits_to_call": visit_ids, "results": []}, config)
    if "__interrupt__" in state:
        choices = ask_human(state["__interrupt__"][0].value)
        state = graph.invoke(Command(resume=choices), config)
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--real-llm", action="store_true", help="use real Gemini (about 12 calls)")
    parser.add_argument("--ask", action="store_true", help="you make the human choices")
    parser.add_argument("--save", action="store_true", help="RESET the mock data, then save the results")
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # so Windows can print Hindi

    if options.real_llm:
        from app.llm import make_extractor
        from app.rag import make_faq  # slow to load, so only when needed

        extractor, faq = make_extractor(), make_faq()
    else:
        extractor, faq = FakeLLM(), FakeFaq()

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
        graph = build_graph(conn, scripted_phones(show=True), extractor, faq)
        state = run_graph(graph, find_visits_to_call(conn), ask_human)

        print("\nCALL RESULTS")
        for result in state["results"]:
            print(f"  visit {result['visit_id']:<3} {result['outcome']:<12} {result['reason']}")
        print_report(conn)
        print("\nSaved." if options.save else "\nThis was a demo, so the changes are undone.")
    finally:
        if not options.save:
            conn.rollback()
        conn.close()


if __name__ == "__main__":
    main()
