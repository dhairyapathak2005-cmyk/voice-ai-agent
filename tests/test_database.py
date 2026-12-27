"""Stage 1 tests. They need the Docker databases to be running.

Each test rebuilds the mock data inside a transaction and then undoes it,
so running the tests never changes your saved data.
"""
import psycopg
import pytest

from app.db import connect_mongo, connect_postgres, read_sql
from app.setup_db import rebuild


@pytest.fixture
def conn():
    connection = connect_postgres()
    try:
        rebuild(connection)
        yield connection
    finally:
        connection.rollback()
        connection.close()


def new_visit(conn):
    return conn.execute(
        "INSERT INTO visits (customer_id, appliance) VALUES (11, 'Refrigerator') RETURNING id"
    ).fetchone()[0]


def book(conn, technician_id, visit_id, slot):
    conn.execute(
        "INSERT INTO schedule (technician_id, visit_id, visit_date, slot) VALUES (%s, %s, CURRENT_DATE + 1, %s)",
        (technician_id, visit_id, slot),
    )


@pytest.mark.parametrize("table, expected", [("visits", 10), ("technicians", 3), ("waiting_list", 4)])
def test_mock_data_counts(conn, table, expected):
    assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == expected


def test_all_visits_are_tomorrow_and_9_to_11_is_full(conn):
    slots = [row[1] for row in conn.execute(read_sql("tomorrow_schedule.sql"))]
    assert len(slots) == 10
    assert slots.count("9-11") == 3


def test_double_booking_is_rejected(conn):
    visit_id = new_visit(conn)
    with pytest.raises(psycopg.errors.UniqueViolation) as error:
        book(conn, technician_id=1, visit_id=visit_id, slot="9-11")
    assert error.value.diag.constraint_name == "one_booking_per_technician_slot"


def test_cancelled_slot_can_be_booked_again(conn):
    conn.execute("UPDATE schedule SET status = 'cancelled' WHERE technician_id = 1 AND slot = '9-11'")
    book(conn, technician_id=1, visit_id=new_visit(conn), slot="9-11")


def test_one_visit_cannot_be_booked_in_two_places(conn):
    with pytest.raises(psycopg.errors.UniqueViolation) as error:
        book(conn, technician_id=3, visit_id=1, slot="2-4")  # visit 1 is already at 9-11
    assert error.value.diag.constraint_name == "one_booking_per_visit"


def test_mongodb_is_reachable():
    with connect_mongo() as mongo:
        assert mongo.admin.command("ping")["ok"] == 1
