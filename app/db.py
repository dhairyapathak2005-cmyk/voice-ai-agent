"""Connections to the two databases."""
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()

SQL_DIR = Path(__file__).parent.parent / "sql"

# The defaults match docker-compose.yml (local demo only).
POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://voice:voice@127.0.0.1:5432/voice_agent")
MONGO_URL = os.getenv("MONGO_URL", "mongodb://127.0.0.1:27017")
MONGO_DATABASE = "voice_agent"


def connect_postgres(autocommit=False):
    return psycopg.connect(POSTGRES_URL, connect_timeout=5, autocommit=autocommit)


def connect_mongo():
    return MongoClient(MONGO_URL, serverSelectionTimeoutMS=3000)


def read_sql(filename):
    return (SQL_DIR / filename).read_text(encoding="utf-8")
