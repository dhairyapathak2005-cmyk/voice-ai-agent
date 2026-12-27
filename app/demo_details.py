"""Scripted demo of the detail agent with the REAL Gemini model (about 9 small calls).
All database changes are undone at the end.

Run: python -m app.demo_details
"""
import sys

from app.calling_agent import call_customer
from app.db import connect_postgres
from app.detail_agent import collect_details
from app.llm import make_extractor
from app.phone import ScriptedPhone
from app.setup_db import rebuild

CALLS = [
    ("Hinglish, all details at once", 1, ["1", "Machine paani nahi nikal rahi, Hanuman mandir ke paas, 9-11 theek hai"]),
    ("Case 3: will not be home", 2, ["1", "Actually, I will not be home", "4 to 6 is fine",
                                     "Fridge is not cooling, near City Mall"]),
    ("Case 4: vague time (Hindi)", 3, ["3", "एसी ठंडा नहीं कर रहा, स्टेशन के पास। लंच के बाद आ जाना, शायद", "दो से चार"]),
    ("Case 5: slot is full, then still vague", 4, ["3", "Not heating, near the temple. Come at 10 am", "whenever, not sure"]),
    ("Case 6: burning smell (Hindi)", 5, ["1", "मशीन से जलने की बदबू आ रही है"]),
    ("Case 8: do not call again", 6, ["1", "Do not call me again"]),
]


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # so Windows can print Hindi
    extractor = make_extractor()
    conn = connect_postgres()
    try:
        for title, visit_id, replies in CALLS:
            rebuild(conn)  # fresh mock data, so calls do not affect each other
            print(f"\n{title} - visit {visit_id}")
            phone = ScriptedPhone(replies, show=True)
            result = call_customer(conn, visit_id, phone)
            result = collect_details(conn, visit_id, phone, extractor, result.outcome == "reschedule")
            for details in result.extracted:
                print(f"  JSON:     {details.model_dump_json()}")
            print(f"  Result:   {result.outcome} -> {result.next_step}. {result.reason}")
            row = conn.execute(
                "SELECT v.status, v.is_urgent, c.do_not_call, s.slot FROM visits v "
                "JOIN customers c ON c.id = v.customer_id "
                "LEFT JOIN schedule s ON s.visit_id = v.id AND s.status = 'booked' WHERE v.id = %s",
                (visit_id,),
            ).fetchone()
            print("  Saved:    status={}, urgent={}, do_not_call={}, slot={}".format(*row))
    finally:
        conn.rollback()
        conn.close()


if __name__ == "__main__":
    main()
