"""Shared by all tests. The Docker databases must be running.

Each test rebuilds the mock data inside a transaction and then undoes it,
so running the tests never changes your saved data.
"""
import pytest

from app.db import connect_postgres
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
