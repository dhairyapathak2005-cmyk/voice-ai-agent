"""Decision agent: decides every visit, then fills free slots from the waiting list.

Plain Python rules, no LLM. Run it once, after all the calls are finished.
Running it again is safe and gives the same result.

Run: python -m app.decision_agent
"""
import sys

from app.db import connect_postgres
from app.logs import MongoLog, new_run_id
from app.visits import free_places, free_slot


def decide(visit):
    """Return (decision, reason) for one visit. The first rule that matches wins."""
    slot_note = f"Slot {visit['slot']} is kept." if visit["slot"] else "They have no slot."

    # What a human chose comes before every other rule
    if visit["human_choice"] == "free":
        return "free", "Human freed the slot."
    if visit["human_choice"] == "keep" and visit["slot"] and visit["status"] != "cancelled":
        return "keep", f"Human kept the {visit['slot']} slot."
    if visit["human_choice"] == "callback":
        slot_note += " A human will call back."

    if visit["is_urgent"]:
        return "human", f"URGENT safety problem. {slot_note}"
    if visit["status"] == "cancelled":
        return "free", "Customer cancelled, so the slot is free."
    if visit["status"] in ("needs_human", "unconfirmed"):
        return "human", f"{visit['human_reason'] or 'Needs a human.'} {slot_note}"
    if visit["do_not_call"]:
        return "human", f"Customer asked not to be called. {slot_note}"
    if visit["slot"] is None:
        return "human", "The visit has no slot."
    if visit["status"] == "confirmed":
        return "keep", f"Customer confirmed {visit['slot']}."
    if visit["status"] == "rescheduled":
        return "keep", f"Customer moved to {visit['slot']}."
    if visit["waiting_reason"]:
        return "keep", visit["waiting_reason"]  # we booked this one from the waiting list
    return "human", f"The call was not finished. {slot_note}"


def decide_visits(conn):
    rows = conn.execute(
        """
        SELECT v.id, v.status, v.is_urgent, v.human_reason, v.human_choice, c.do_not_call, s.slot, w.decision_reason
        FROM visits v
        JOIN customers c ON c.id = v.customer_id
        LEFT JOIN schedule s ON s.visit_id = v.id AND s.status = 'booked' AND s.visit_date = CURRENT_DATE + 1
        LEFT JOIN waiting_list w ON w.visit_id = v.id
        WHERE EXISTS (SELECT 1 FROM schedule WHERE visit_id = v.id AND visit_date = CURRENT_DATE + 1)
        ORDER BY v.id
        """
    ).fetchall()
    names = ("id", "status", "is_urgent", "human_reason", "human_choice", "do_not_call", "slot", "waiting_reason")
    for row in rows:
        visit = dict(zip(names, row))
        decision, reason = decide(visit)
        if decision == "free":
            free_slot(conn, visit["id"], reason)  # does nothing if it is already free
        save_decision(conn, visit["id"], decision, reason)


def save_decision(conn, visit_id, decision, reason):
    conn.execute(
        "UPDATE visits SET decision = %s, decision_reason = %s WHERE id = %s", (decision, reason, visit_id)
    )


def choose_place(preferred_slot, places, wanted_by_others):
    """Pick a (slot, technician_id) from the free places, or None.

    wanted_by_others lists the slots that the other waiting customers prefer.
    """
    if preferred_slot:
        places = [place for place in places if place[0] == preferred_slot]
    if not places:
        return None
    if preferred_slot:
        return places[0]

    def cost(place):
        wanted = wanted_by_others.count(place[0])
        available = sum(1 for slot, _ in places if slot == place[0])
        return (wanted >= available, wanted)  # best: nobody wants it. Next best: enough places for everyone.

    return min(places, key=cost)  # min() keeps the earliest slot if there is a tie


def fill_from_waiting_list(conn):
    waiting = conn.execute(
        """
        SELECT w.id, w.customer_id, w.appliance, w.problem, w.preferred_slot, to_char(w.added_at, 'DD Mon'), c.do_not_call
        FROM waiting_list w JOIN customers c ON c.id = w.customer_id
        WHERE w.status = 'waiting'
        ORDER BY w.added_at, w.id
        """
    ).fetchall()

    for position, (waiting_id, customer_id, appliance, problem, preferred, since, do_not_call) in enumerate(waiting):
        place = None
        if do_not_call:
            reason = "Skipped: customer asked not to be called."
        else:
            wanted_by_others = [row[4] for row in waiting[position + 1:] if row[4] and not row[6]]
            place = choose_place(preferred, free_places(conn), wanted_by_others)
            if place:
                reason = f"From the waiting list (since {since}): {'wanted ' + preferred if preferred else 'any slot was fine'}."
            else:
                reason = f"Still waiting: {preferred + ' is full' if preferred else 'no slot is free'} tomorrow."

        if place:
            book_waiting_customer(conn, waiting_id, customer_id, appliance, problem, place, reason)
        conn.execute("UPDATE waiting_list SET decision_reason = %s WHERE id = %s", (reason, waiting_id))


def book_waiting_customer(conn, waiting_id, customer_id, appliance, problem, place, reason):
    """Create the visit and its booking together: both are saved, or neither."""
    slot, technician_id = place
    with conn.transaction():
        # The status stays 'pending', because we have not called this customer yet.
        visit_id = conn.execute(
            "INSERT INTO visits (customer_id, appliance, problem, decision, decision_reason) "
            "VALUES (%s, %s, %s, 'keep', %s) RETURNING id",
            (customer_id, appliance, problem, reason),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO schedule (technician_id, visit_id, visit_date, slot, reason) "
            "VALUES (%s, %s, CURRENT_DATE + 1, %s, 'From the waiting list')",
            (technician_id, visit_id, slot),
        )
        conn.execute("UPDATE waiting_list SET status = 'scheduled', visit_id = %s WHERE id = %s", (visit_id, waiting_id))


def run_decisions(conn):
    """Everything is saved together, or nothing is."""
    with conn.transaction():
        # A second run started at the same moment waits here until this one ends.
        conn.execute("SELECT pg_advisory_xact_lock(5)")
        decide_visits(conn)
        fill_from_waiting_list(conn)


def apply_human_choices(conn, choices):
    """Save the human's choices, then decide and refill again. choices: [{"visit_id": 7, "choice": "keep"}]

    "keep" and "free" settle the visit. "callback" leaves it on the human list with its slot.
    """
    with conn.transaction():
        for item in choices:
            conn.execute(
                "UPDATE visits SET human_choice = %s WHERE id = %s AND decision = 'human'",
                (item["choice"], item["visit_id"]),
            )
        # A visit that has lost its slot cannot be kept, so it stays with the human.
        conn.execute(
            "UPDATE visits v SET status = 'confirmed' WHERE human_choice = 'keep' AND decision = 'human' "
            "AND EXISTS (SELECT 1 FROM schedule WHERE visit_id = v.id AND status = 'booked')"
        )
        conn.execute("UPDATE visits SET status = 'cancelled' WHERE human_choice = 'free' AND decision = 'human'")
        run_decisions(conn)


def get_report(conn):
    """Return (schedule, human list, waiting list)."""
    schedule = conn.execute(
        """
        SELECT t.name, slots.slot, c.name, v.decision, v.decision_reason
        FROM technicians t
        CROSS JOIN unnest(ARRAY['9-11', '11-1', '2-4', '4-6']) WITH ORDINALITY AS slots (slot, position)
        LEFT JOIN schedule s ON s.technician_id = t.id AND s.slot = slots.slot
                            AND s.visit_date = CURRENT_DATE + 1 AND s.status = 'booked'
        LEFT JOIN visits v    ON v.id = s.visit_id
        LEFT JOIN customers c ON c.id = v.customer_id
        ORDER BY t.id, slots.position
        """
    ).fetchall()
    humans = conn.execute(
        """
        SELECT v.id, c.name, v.decision_reason
        FROM visits v JOIN customers c ON c.id = v.customer_id
        WHERE v.decision = 'human'
          AND EXISTS (SELECT 1 FROM schedule WHERE visit_id = v.id AND visit_date = CURRENT_DATE + 1)
        ORDER BY v.is_urgent DESC, v.id
        """
    ).fetchall()
    waiting = conn.execute(
        """
        SELECT c.name, w.preferred_slot, w.decision_reason
        FROM waiting_list w JOIN customers c ON c.id = w.customer_id
        WHERE w.status = 'waiting' ORDER BY w.added_at, w.id
        """
    ).fetchall()
    return schedule, humans, waiting


def get_decisions(conn):
    """Every decision with its reason, for the MongoDB log. Urgent first."""
    rows = conn.execute(
        """
        SELECT v.id, c.name, v.decision, v.decision_reason
        FROM visits v JOIN customers c ON c.id = v.customer_id
        WHERE EXISTS (SELECT 1 FROM schedule WHERE visit_id = v.id AND visit_date = CURRENT_DATE + 1)
        ORDER BY v.is_urgent DESC, v.id
        """
    ).fetchall()
    rows += [(None, name, "wait", reason) for name, _, reason in get_report(conn)[2]]
    return [dict(zip(("visit_id", "customer", "decision", "reason"), row)) for row in rows]


def print_report(conn):
    schedule, humans, waiting = get_report(conn)
    print("\nTOMORROW'S FINAL SCHEDULE")
    for technician, slot, customer, decision, reason in schedule:
        if customer is None:
            customer, reason = "(free)", "Nobody suitable is waiting."
        elif decision == "human":
            reason = "Held for the human list. " + reason
        print(f"  {technician:<7} {slot:<5} {customer:<14} {reason}")

    print("\nHUMAN LIST (urgent first)")
    for visit_id, customer, reason in humans:
        print(f"  visit {visit_id:<3} {customer:<14} {reason}")
    if not humans:
        print("  (empty)")

    print("\nSTILL ON THE WAITING LIST")
    for customer, preferred_slot, reason in waiting:
        print(f"  {customer:<14} wants {preferred_slot or 'any slot':<9} {reason}")
    if not waiting:
        print("  (empty)")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    with connect_postgres() as conn:
        run_decisions(conn)
        conn.commit()
        MongoLog(new_run_id()).save_decisions("decision_agent", get_decisions(conn))
        print_report(conn)


if __name__ == "__main__":
    main()
