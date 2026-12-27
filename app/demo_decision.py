"""Demo: 10 scripted calls, then the decision agent, twice.

The LLM's answers are prepared, so no quota is used. All changes are undone at the end.

Run: python -m app.demo_decision
"""
import sys

from app.calling_agent import call_customer
from app.db import connect_postgres
from app.decision_agent import get_report, print_report, run_decisions
from app.detail_agent import collect_details
from app.llm import CallDetails
from app.phone import ScriptedPhone
from app.setup_db import rebuild


def details(intent="give_details", **fields):
    return CallDetails(language="en", intent=intent, is_urgent=False, needs_clarification=False, **fields)


GOOD = {"problem": "Not working", "landmark": "City Mall"}

# (visit, what the customer presses and says, what the LLM would extract)
CALLS = [
    (1, ["1", "Not working, near City Mall"], [details(**GOOD)]),
    (2, ["2"], []),
    (3, ["3", "Not working, near City Mall, 4-6"], [details(preferred_slot="4-6", **GOOD)]),
    (4, [None, None], []),
    (5, ["7", "7", "7"], []),
    (6, ["1", "There is a burning smell"], []),
    (7, ["1", "How much will the repair cost?"], [details("question", question="How much will the repair cost?")]),
    (8, ["1", "Do not call me again"], []),
    (9, ["1", "Not working, near City Mall"], [details(**GOOD)]),
    (10, ["1", "Not working, near City Mall"], [details(**GOOD)]),
]


class PreparedLLM:
    def __init__(self, answers):
        self.answers = list(answers)

    def invoke(self, _, config=None):
        return self.answers.pop(0)


class EmptyFaq:
    def answer(self, question, language):
        return None, f"The FAQ has no answer to: {question}"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    conn = connect_postgres()
    try:
        rebuild(conn)
        print("CALLS")
        for visit_id, replies, answers in CALLS:
            phone = ScriptedPhone(replies)
            result = call_customer(conn, visit_id, phone)
            if result.next_step == "detail_agent":
                rescheduling = result.outcome == "reschedule"
                result = collect_details(conn, visit_id, phone, PreparedLLM(answers), EmptyFaq(), rescheduling)
            print(f"  visit {visit_id:<3} {' / '.join(reply or '(no answer)' for reply in replies):<42} {result.outcome}")

        run_decisions(conn)
        print_report(conn)

        first = get_report(conn)
        run_decisions(conn)
        print("\nRan it again. Same result:", get_report(conn) == first)
    finally:
        conn.rollback()
        conn.close()


if __name__ == "__main__":
    main()
