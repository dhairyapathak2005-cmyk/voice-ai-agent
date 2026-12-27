"""PostgreSQL steps shared by the agents."""
import psycopg


def save_response(conn, visit_id, attempt, response_type, raw_input):
    conn.execute(
        "INSERT INTO call_responses (visit_id, attempt, response_type, raw_input) VALUES (%s, %s, %s, %s)",
        (visit_id, attempt, response_type, raw_input),
    )


def set_status(conn, visit_id, status):
    conn.execute("UPDATE visits SET status = %s WHERE id = %s", (status, visit_id))


def send_to_human(conn, visit_id, reason, status="needs_human"):
    """The decision agent reads this reason later."""
    conn.execute("UPDATE visits SET status = %s, human_reason = %s WHERE id = %s", (status, reason, visit_id))


def free_slot(conn, visit_id, reason):
    conn.execute(
        "UPDATE schedule SET status = 'cancelled', reason = %s WHERE visit_id = %s AND status = 'booked'",
        (reason, visit_id),
    )


def free_places(conn):
    """Tomorrow's free (slot, technician_id) places, in time order."""
    return conn.execute(
        """
        SELECT slots.slot, t.id
        FROM unnest(ARRAY['9-11', '11-1', '2-4', '4-6']) WITH ORDINALITY AS slots (slot, position)
        CROSS JOIN technicians t
        WHERE NOT EXISTS (
            SELECT 1 FROM schedule s
            WHERE s.technician_id = t.id AND s.slot = slots.slot
              AND s.visit_date = CURRENT_DATE + 1 AND s.status = 'booked'
        )
        ORDER BY slots.position, t.id
        """
    ).fetchall()


def free_slots(conn):
    """Tomorrow's slots with at least one free technician, for example ['2-4', '4-6']."""
    return list(dict.fromkeys(slot for slot, _ in free_places(conn)))


def move_visit(conn, visit_id, slot):
    """Move a visit to a slot. Returns False, changing nothing, if the slot is full."""
    technicians = [technician_id for free, technician_id in free_places(conn) if free == slot]
    if not technicians:
        return False
    try:
        with conn.transaction():
            free_slot(conn, visit_id, "Moved to another slot")
            conn.execute(
                "INSERT INTO schedule (technician_id, visit_id, visit_date, slot, reason) "
                "VALUES (%s, %s, CURRENT_DATE + 1, %s, 'Customer chose this slot')",
                (technicians[0], visit_id, slot),
            )
            set_status(conn, visit_id, "rescheduled")
    except psycopg.errors.UniqueViolation:
        return False  # someone else booked it a moment ago
    return True
