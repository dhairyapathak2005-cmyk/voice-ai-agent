"""Calling agent: plays the 1/2/3 menu and saves every response. No LLM.

Run: python -m app.calling_agent [visit_id]
"""
import sys
from dataclasses import dataclass

from app.db import connect_postgres
from app.phone import TypedPhone

MAX_WRONG_KEYS = 3  # first try + 2 repeats of the menu
MAX_NO_ANSWERS = 2  # first call + 1 retry

KEYS = {"1": "confirm", "2": "cancel", "3": "reschedule"}

MESSAGES = {
    "en": {
        "menu": "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule.",
        "confirm": "Thank you. Your visit tomorrow ({slot}) is confirmed.",
        "cancel": "Your visit has been cancelled. Thank you for telling us.",
        "reschedule": "Sure, let us find another time for your visit.",
        "wrong_key": "Sorry, that is not a valid choice.",
        "human": "Sorry, we could not understand your choice. A team member will contact you.",
    },
    "hi": {
        "menu": "कल की विज़िट कन्फ़र्म करने के लिए 1, रद्द करने के लिए 2, और समय बदलने के लिए 3 दबाएँ।",
        "confirm": "धन्यवाद। कल ({slot}) की आपकी विज़िट कन्फ़र्म हो गई है।",
        "cancel": "आपकी विज़िट रद्द कर दी गई है। बताने के लिए धन्यवाद।",
        "reschedule": "ज़रूर, आपकी विज़िट के लिए दूसरा समय तय करते हैं।",
        "wrong_key": "माफ़ कीजिए, यह विकल्प सही नहीं है।",
        "human": "माफ़ कीजिए, हम आपका विकल्प समझ नहीं पाए। हमारी टीम आपसे संपर्क करेगी।",
    },
}


@dataclass
class CallResult:
    outcome: str    # confirm, cancel, reschedule, wrong_key, no_answer or do_not_call
    next_step: str  # detail_agent, decision_agent or human
    reason: str


def find_visit(conn, visit_id):
    """Return (language, do_not_call, slot) for a visit that is still to be confirmed."""
    row = conn.execute(
        """
        SELECT c.language, c.do_not_call, s.slot
        FROM visits v
        JOIN customers c ON c.id = v.customer_id
        JOIN schedule s  ON s.visit_id = v.id AND s.status = 'booked'
        WHERE v.id = %s AND v.status = 'pending' AND s.visit_date = CURRENT_DATE + 1
        """,
        (visit_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Visit {visit_id} is not a pending visit for tomorrow.")
    return row


def save_response(conn, visit_id, attempt, response_type, raw_input):
    conn.execute(
        "INSERT INTO call_responses (visit_id, attempt, response_type, raw_input) VALUES (%s, %s, %s, %s)",
        (visit_id, attempt, response_type, raw_input),
    )


def set_status(conn, visit_id, status):
    conn.execute("UPDATE visits SET status = %s WHERE id = %s", (status, visit_id))


def free_slot(conn, visit_id):
    conn.execute(
        "UPDATE schedule SET status = 'cancelled', reason = 'Customer cancelled' "
        "WHERE visit_id = %s AND status = 'booked'",
        (visit_id,),
    )


def call_customer(conn, visit_id, phone):
    """Call one customer and return a CallResult.

    conn.transaction() makes related changes succeed or fail together,
    for example saving "cancel" and freeing the slot.
    """
    language, do_not_call, slot = find_visit(conn, visit_id)
    messages = MESSAGES[language]

    if do_not_call:
        set_status(conn, visit_id, "needs_human")
        return CallResult("do_not_call", "human", "Customer asked not to be called, so no call was made.")

    attempt = 0
    wrong_keys = 0
    no_answers = 0
    while True:
        attempt += 1
        reply = phone.ask(messages["menu"])
        response_type = "no_answer" if reply is None else KEYS.get(reply, "wrong_key")
        wrong_keys += response_type == "wrong_key"
        no_answers += response_type == "no_answer"

        with conn.transaction():
            save_response(conn, visit_id, attempt, response_type, reply)
            if response_type == "confirm":
                set_status(conn, visit_id, "confirmed")
            elif response_type == "cancel":
                set_status(conn, visit_id, "cancelled")
                free_slot(conn, visit_id)
            elif wrong_keys == MAX_WRONG_KEYS:
                set_status(conn, visit_id, "needs_human")
            elif no_answers == MAX_NO_ANSWERS:
                set_status(conn, visit_id, "unconfirmed")

        if response_type == "confirm":
            phone.say(messages["confirm"].format(slot=slot))
            return CallResult("confirm", "detail_agent", "Customer pressed 1.")
        if response_type == "cancel":
            phone.say(messages["cancel"])
            return CallResult("cancel", "decision_agent", "Customer pressed 2, so the slot is free.")
        if response_type == "reschedule":
            # The old slot is kept until the customer agrees a new one.
            phone.say(messages["reschedule"])
            return CallResult("reschedule", "detail_agent", "Customer pressed 3.")
        if wrong_keys == MAX_WRONG_KEYS:
            phone.say(messages["human"])
            return CallResult("wrong_key", "human", f"Wrong key {wrong_keys} times.")
        if no_answers == MAX_NO_ANSWERS:
            return CallResult("no_answer", "human", f"No answer {no_answers} times; slot kept.")
        if response_type == "wrong_key":
            phone.say(messages["wrong_key"])


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # so Windows can print Hindi
    # autocommit: each response is saved at once, even if the program stops later
    with connect_postgres(autocommit=True) as conn:
        if len(sys.argv) > 1:
            visit_ids = [int(sys.argv[1])]
        else:
            visit_ids = [row[0] for row in conn.execute("SELECT id FROM visits WHERE status = 'pending' ORDER BY id")]
        for visit_id in visit_ids:
            print(f"\nVisit {visit_id} (press Enter on an empty line for no answer)")
            try:
                result = call_customer(conn, visit_id, TypedPhone())
            except ValueError as error:
                print(f"  {error} To reset the mock data: python -m app.setup_db")
                continue
            print(f"  Result:   {result.outcome} -> {result.next_step}. {result.reason}")


if __name__ == "__main__":
    main()
