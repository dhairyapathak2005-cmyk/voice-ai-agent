"""Show one saved call document, and the cases that were sent to a human.

Run: python -m app.show_logs [run_id]     (without a run_id: the latest run)
"""
import json
import sys

from pymongo.errors import PyMongoError

from app import db


def as_text(document):
    return json.dumps(document, ensure_ascii=False, indent=2, default=str)


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # so Windows can print Hindi
    with db.connect_mongo() as client:
        database = client[db.MONGO_DATABASE]
        try:
            latest = database.decisions.find_one(sort=[("saved_at", -1)])
        except PyMongoError as error:
            sys.exit(f"MongoDB is not working ({type(error).__name__}). Start it: docker compose up -d --wait")
        run_id = sys.argv[1] if len(sys.argv) > 1 else latest and latest["run_id"]

        # Prefer a call where the LLM extracted something
        call = database.calls.find_one({"run_id": run_id, "extracted": {"$ne": []}}) or database.calls.find_one({"run_id": run_id})
        if call is None:
            sys.exit("No saved calls found. First run: python -m app.run_all --save  (this resets the mock data)")
        print(f"ONE SAVED DOCUMENT (collection: calls)\n{as_text(call)}")

        query = {"run_id": run_id, "agent": "decision_agent", "decision": "human"}
        cases = list(database.decisions.find(query).sort("_id", 1))
        print(f"\nCASES SENT TO A HUMAN\ndb.decisions.find({json.dumps(query)})")
        for case in cases:
            print(f"  visit {case['visit_id']:<3} {case['customer']:<14} {case['reason']}")
        print(f"  {len(cases)} cases")


if __name__ == "__main__":
    main()
