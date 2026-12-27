"""Rebuild the PostgreSQL tables and load the mock data.

WARNING: this deletes whatever is in the tables now.
Run: python -m app.setup_db
"""
from app.db import connect_postgres, read_sql


def rebuild(conn):
    """Create tables and mock data. The caller decides whether to commit."""
    conn.execute(read_sql("schema.sql"))
    conn.execute(read_sql("seed.sql"))


if __name__ == "__main__":
    with connect_postgres() as conn:  # commits if there was no error
        rebuild(conn)
    print("Tables created and mock data loaded.")
