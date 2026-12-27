"""Shared by all tests. The Docker databases must be running.

Each test rebuilds the mock data inside a transaction and then undoes it,
so running the tests never changes your saved data.
"""
from types import SimpleNamespace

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


@pytest.fixture(autouse=True)
def waits(request, monkeypatch):
    """Fake-LLM tests never really wait. They record how long they would have waited."""
    recorded = []
    if "real_llm" not in request.keywords:
        # Only in app.llm: the MongoDB driver needs the real time.sleep
        monkeypatch.setattr("app.llm.time", SimpleNamespace(sleep=recorded.append))
    return recorded
