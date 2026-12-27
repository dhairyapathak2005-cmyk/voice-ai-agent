"""You play the customer: the menu first, then the detail questions. Saves for real.

Run: python -m app.talk <visit_id>
"""
import sys

from app.calling_agent import call_customer
from app.db import connect_postgres
from app.detail_agent import collect_details
from app.llm import make_extractor
from app.logs import MongoLog, new_run_id
from app.phone import TypedPhone
from app.rag import make_faq


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.talk <visit_id>")
    sys.stdout.reconfigure(encoding="utf-8")  # so Windows can print Hindi
    visit_id = int(sys.argv[1])
    print("Loading the FAQ search...")
    faq = make_faq()
    print("Press Enter on an empty line for no answer.")
    with connect_postgres(autocommit=True) as conn:
        try:
            phone = TypedPhone()
            result = call_customer(conn, visit_id, phone)
        except ValueError as error:
            sys.exit(f"{error} To reset the mock data: python -m app.setup_db")
        if result.next_step == "detail_agent":
            rescheduling = result.outcome == "reschedule"
            result = collect_details(conn, visit_id, phone, make_extractor(), faq, rescheduling)
        MongoLog(new_run_id()).save_call(visit_id, phone.transcript, {
            "outcome": result.outcome,
            "next_step": result.next_step,
            "reason": result.reason,
            "extracted": [details.model_dump() for details in getattr(result, "extracted", [])],
        })
        print(f"  Result:   {result.outcome} -> {result.next_step}. {result.reason}")


if __name__ == "__main__":
    main()
