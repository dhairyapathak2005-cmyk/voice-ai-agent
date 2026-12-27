"""Scripted demo of every calling-agent path. All changes are undone at the end.

Run: python -m app.demo_calls
"""
import sys

from app.calling_agent import call_customer
from app.db import connect_postgres
from app.phone import ScriptedPhone
from app.setup_db import rebuild

CALLS = [
    ("Confirms (Hindi)", 1, ["1"]),
    ("Cancels (English)", 2, ["2"]),
    ("Reschedules (Hindi)", 3, ["3"]),
    ("Keeps pressing 7 (English)", 4, ["7", "7", "7"]),
    ("Presses 7, then 1 (Hindi)", 5, ["7", "1"]),
    ("Never answers (English)", 6, [None, None]),
    ("Marked do not call (Hindi)", 7, []),
]


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # so Windows can print Hindi
    conn = connect_postgres()
    try:
        rebuild(conn)
        conn.execute("UPDATE customers SET do_not_call = TRUE WHERE id = 7")
        for title, visit_id, replies in CALLS:
            print(f"\n{title} - visit {visit_id}")
            result = call_customer(conn, visit_id, ScriptedPhone(replies, show=True))
            print(f"  Result:   {result.outcome} -> {result.next_step}. {result.reason}")

        print("\nSAVED RESPONSES (visit, attempt, type, input)")
        for row in conn.execute("SELECT visit_id, attempt, response_type, raw_input FROM call_responses ORDER BY id"):
            print("  ", *row)

        print("\nVISITS AFTER THE CALLS (visit, status, slot status)")
        for row in conn.execute(
            "SELECT v.id, v.status, s.status FROM visits v JOIN schedule s ON s.visit_id = v.id "
            "WHERE v.id <= 7 ORDER BY v.id"
        ):
            print("  ", *row)
    finally:
        conn.rollback()
        conn.close()


if __name__ == "__main__":
    main()
