"""Logs in MongoDB. Two collections, and every document has a run_id.

calls:     one document per call, with the transcript and the extracted JSON
decisions: one document per decision of an agent or a human, with the reason
"""
import uuid
from datetime import datetime, timezone

from pymongo.errors import PyMongoError

from app import db


def new_run_id():
    return f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"


class NoLog:
    """Used by demos and tests: saves nothing."""

    def save_call(self, visit_id, transcript, result):
        pass

    def save_decisions(self, agent, decisions):
        pass


class MongoLog:
    """If MongoDB is down, it warns once and the calls continue without logs."""

    def __init__(self, run_id):
        self.run_id = run_id
        self.client = db.connect_mongo()
        self.working = True

    def save_call(self, visit_id, transcript, result):
        """result: {"outcome", "next_step", "reason", "extracted"}"""
        self._save("calls", [{"visit_id": visit_id, **result, "transcript": transcript}])

    def save_decisions(self, agent, decisions):
        """decisions: [{"visit_id", "decision", "reason", ...}]"""
        self._save("decisions", [{"agent": agent, **decision} for decision in decisions])

    def _save(self, collection, documents):
        if not self.working or not documents:
            return
        now = datetime.now(timezone.utc)
        documents = [{"run_id": self.run_id, **document, "saved_at": now} for document in documents]
        try:
            self.client[db.MONGO_DATABASE][collection].insert_many(documents)
        except PyMongoError as error:
            self.working = False
            print(f"  [WARNING: MongoDB is not working ({type(error).__name__}). Continuing without logs.]")
