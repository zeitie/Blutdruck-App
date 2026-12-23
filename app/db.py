import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def get_connection(database):
    conn = sqlite3.connect(database, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _migrate(conn):
    columns = [row[1] for row in conn.execute("PRAGMA table_info(measurements)")]
    if "created_at" not in columns:
        conn.execute(
            "ALTER TABLE measurements ADD COLUMN created_at TEXT NOT NULL DEFAULT ''"
        )
        conn.execute(
            "UPDATE measurements SET created_at = zeitpunkt WHERE created_at = ''"
        )
    if "nv" not in columns:
        conn.execute(
            "ALTER TABLE measurements ADD COLUMN nv INTEGER NOT NULL DEFAULT 0"
        )


def init_db(database):
    Path(database).parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection(database)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        _migrate(conn)
        conn.commit()
    finally:
        conn.close()


def get_db():
    if "db" not in g:
        g.db = get_connection(current_app.config["DATABASE"])
    return g.db


def close_db(_exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()
