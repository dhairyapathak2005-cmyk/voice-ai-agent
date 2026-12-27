"""Show the Stage 1 results. Changes nothing.

Run: python -m app.show_db
"""
import psycopg

from app.db import connect_mongo, connect_postgres, read_sql


def main():
    with connect_mongo() as mongo:
        mongo.admin.command("ping")
        print("MongoDB: connected")

    with connect_postgres() as conn:
        print("PostgreSQL: connected\n\nCOUNTS")
        for table in ("visits", "technicians", "waiting_list"):
            count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            print(f"  {table:<13} {count}")

        print("\nTOMORROW'S SCHEDULE BY TECHNICIAN")
        for name, slot, customer, appliance, status in conn.execute(read_sql("tomorrow_schedule.sql")):
            print(f"  {name:<8} {slot:<6} {customer:<14} {appliance:<16} {status}")

        print("\nDOUBLE-BOOKING ATTEMPT (copy an existing booking)")
        try:
            # A new visit, so that only the technician's slot can clash.
            conn.execute(
                """
                WITH new_visit AS (
                    INSERT INTO visits (customer_id, appliance) VALUES (11, 'Refrigerator') RETURNING id
                )
                INSERT INTO schedule (technician_id, visit_id, visit_date, slot)
                SELECT s.technician_id, new_visit.id, s.visit_date, s.slot
                FROM new_visit, (SELECT * FROM schedule WHERE status = 'booked' ORDER BY id LIMIT 1) s
                """
            )
            print("  PROBLEM: the double booking was accepted!")
        except psycopg.errors.UniqueViolation as error:
            print(f"  REJECTED by PostgreSQL: {error}")
        finally:
            conn.rollback()


if __name__ == "__main__":
    main()
