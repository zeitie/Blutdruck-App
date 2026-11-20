import sqlite3

from app import create_app
from app.db import init_db


def make_app(tmp_path):
    return create_app({"DATABASE": str(tmp_path / "test.db")})


def test_health(tmp_path):
    app = make_app(tmp_path)
    client = app.test_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_index(tmp_path):
    app = make_app(tmp_path)
    client = app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Blutdruck-App" in resp.get_data(as_text=True)


def test_schema_creates_tables(tmp_path):
    db_path = str(tmp_path / "schema.db")
    init_db(db_path)
    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    finally:
        conn.close()
    assert {
        "persons",
        "medications",
        "measurements",
        "intakes",
        "reminders",
    } <= tables
