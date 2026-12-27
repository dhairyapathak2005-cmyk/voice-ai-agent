"""Run all 10 customers, check the 8 test cases and write docs/test_results.md.

Database changes are undone at the end.
Run: python -m app.make_test_results --real-llm
"""
import argparse
import sys
from datetime import date
from itertools import groupby
from pathlib import Path

from app.calling_agent import MESSAGES as CALL_MESSAGES
from app.db import connect_postgres
from app.detail_agent import MESSAGES as DETAIL_MESSAGES
from app.graph import build_graph, find_visits_to_call
from app.llm import MODEL
from app.run_all import make_llms, run_graph, scripted_human, scripted_phones
from app.scenarios import SCRIPTS
from app.setup_db import rebuild

RESULTS_FILE = Path(__file__).parent.parent / "docs" / "test_results.md"

SLOTS = ("9-11", "11-1", "2-4", "4-6")
CUSTOMER_TRANSLATIONS = {"गीज़र से जलने की बदबू आ रही है": "There is a burning smell from the geyser"}

# case: (visit, pytest test, what must be true after the run)
# "status" and "slot" are the final values, after the human's choice.
CASES = {
    1: (3, "test_calling_agent.py::test_wrong_key_repeats_menu_twice_then_human",
        {"outcome": "wrong_key", "responses": ["wrong_key"] * 3, "status": "needs_human", "slot": "9-11"}),
    2: (4, "test_calling_agent.py::test_no_answer_twice_is_unconfirmed_and_keeps_slot",
        {"outcome": "no_answer", "responses": ["no_answer"] * 2, "status": "unconfirmed", "slot": "11-1"}),
    3: (2, "test_detail_agent.py::test_not_home_overrides_confirmation",
        {"outcome": "completed", "responses": ["confirm"] + ["free_text"] * 3, "status": "rescheduled", "slot": "4-6"}),
    4: (6, "test_detail_agent.py::test_vague_time_offers_only_free_slots",
        {"outcome": "completed", "responses": ["reschedule"] + ["free_text"] * 2, "status": "rescheduled", "slot": "2-4"}),
    5: (8, "test_detail_agent.py::test_full_slot_says_so_and_offers_free_slots",
        {"outcome": "completed", "responses": ["reschedule"] + ["free_text"] * 2, "status": "rescheduled", "slot": "11-1"}),
    6: (7, "test_detail_agent.py::test_burning_smell_is_urgent_without_the_llm",
        {"outcome": "urgent", "responses": ["confirm", "free_text"], "status": "confirmed", "slot": "2-4", "is_urgent": True}),
    7: (10, "test_detail_agent.py::test_unknown_answer_goes_to_human",
        {"outcome": "question", "responses": ["confirm"] + ["free_text"] * 2, "status": "confirmed", "slot": "4-6"}),
    8: (9, "test_detail_agent.py::test_do_not_call_again",
        {"outcome": "do_not_call", "responses": ["confirm", "free_text"], "status": "cancelled", "slot": None, "do_not_call": True}),
}


def read_saved(conn, visit_id, outcome):
    """What the database holds for a visit after the run."""
    status, is_urgent, do_not_call, slot, reason = conn.execute(
        "SELECT v.status, v.is_urgent, c.do_not_call, s.slot, v.decision_reason FROM visits v "
        "JOIN customers c ON c.id = v.customer_id "
        "LEFT JOIN schedule s ON s.visit_id = v.id AND s.status = 'booked' WHERE v.id = %s", (visit_id,)
    ).fetchone()
    responses = [row[0] for row in conn.execute(
        "SELECT response_type FROM call_responses WHERE visit_id = %s ORDER BY id", (visit_id,)
    )]
    saved = {"outcome": outcome, "responses": responses, "status": status, "slot": slot,
             "is_urgent": is_urgent, "do_not_call": do_not_call}
    return saved, reason


def describe_saved(saved):
    counts = ", ".join(f"{name} x{len(list(group))}" for name, group in groupby(saved["responses"]))
    lines = [f"`call_responses`: {counts}", f"`visits.status`: {saved['status']}",
             f"`schedule`: {saved['slot'] + ' booked' if saved['slot'] else 'slot freed'}"]
    lines += [f"`{flag}`: true" for flag in ("is_urgent", "do_not_call") if saved[flag]]
    return "<br>".join(lines)


def describe_speech(phone):
    """What the agent said, without the menu and the opening question. Hindi gets a translation."""
    english = {}
    skip = []
    for messages in (CALL_MESSAGES, DETAIL_MESSAGES):
        for key, text in messages["hi"].items():
            for slot in SLOTS:
                english[text.replace("{slot}", slot)] = messages["en"][key].replace("{slot}", slot)
        for language in messages.values():
            skip += [language[key].split("{")[0] for key in ("menu", "ask_confirmed", "ask_reschedule") if key in language]
    said = [text for text in dict.fromkeys(phone.spoken) if not text.startswith(tuple(skip))]
    said = [f"{text} *({english[text]})*" if text in english else text for text in said]
    return "<br>".join(said) or "Only the menu, because nobody answered."


def describe_customer(replies):
    parts = []
    for reply in replies:
        if reply is None:
            parts.append("*(no answer)*")
        elif len(reply) == 1:
            parts.append(f"presses {reply}")
        else:
            translation = CUSTOMER_TRANSLATIONS.get(reply)
            parts.append(f"“{reply}”" + (f" *({translation})*" if translation else ""))
    return " → ".join(parts)


def make_row(conn, state, get_phone, case):
    visit_id, test, expected = CASES[case]
    result = next(result for result in state["results"] if result["visit_id"] == visit_id)
    saved, final_reason = read_saved(conn, visit_id, result["outcome"])
    passed = saved == {"is_urgent": False, "do_not_call": False, **expected}

    human_case = next((item for item in state["human_queue"] if item["visit_id"] == visit_id), None)
    if human_case:
        choice = next(item["choice"] for item in state["human_choices"] if item["visit_id"] == visit_id)
        decision = f"**Human.** {human_case['reason']}<br>The human chose: **{choice}**."
    else:
        decision = f"**Keep.** {final_reason}"
    cells = [str(case), describe_customer(SCRIPTS[visit_id][1]), describe_speech(get_phone(visit_id)),
             describe_saved(saved), decision, f"`{test.split('::')[1]}`<br>in `tests/{test.split('::')[0]}`",
             "✅ Pass" if passed else "❌ FAIL"]
    return "| " + " | ".join(cells) + " |", passed


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--real-llm", action="store_true", help="use real Gemini (about 12 calls)")
    options = parser.parse_args()
    options.fail_demo = False
    sys.stdout.reconfigure(encoding="utf-8")  # so Windows can print Hindi

    conn = connect_postgres()
    try:
        extractor, faq = make_llms(options)
        rebuild(conn)
        get_phone = scripted_phones(show=False)
        state = run_graph(build_graph(conn, get_phone, extractor, faq), find_visits_to_call(conn), scripted_human)
        rows = [make_row(conn, state, get_phone, case) for case in CASES]
    finally:
        conn.rollback()
        conn.close()

    passed = sum(ok for _, ok in rows)
    llm = f"real Gemini (`{MODEL}`)" if options.real_llm else "the fake LLM"
    command = "python -m app.make_test_results" + (" --real-llm" if options.real_llm else "")
    RESULTS_FILE.write_text(f"""# Results for the 8 test cases

**{passed} of {len(CASES)} passed**, in one run through the whole graph with {llm} on {date.today():%d %B %Y}.

This file is written by `{command}`, which plays the scripted customers
and compares what the database holds with what is expected. Each case is also covered by the
pytest test named in the table, and all 8 together by `test_all_ten_customers_and_all_eight_cases`
in `tests/test_graph.py`.

The menu and the opening question are left out of "What the system said". Hindi has a translation.
"Saved" shows the final values, after the human's choice.

| Case | What the customer did | What the system said | Saved in the database | Final decision | pytest test | Result |
|---|---|---|---|---|---|---|
{chr(10).join(row for row, _ in rows)}
""", encoding="utf-8", newline="\n")
    print(f"{passed} of {len(CASES)} cases passed. Saved {RESULTS_FILE}")
    sys.exit(0 if passed == len(CASES) else 1)


if __name__ == "__main__":
    main()
