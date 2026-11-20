from flask import Blueprint, current_app, jsonify

from .db import get_db

bp = Blueprint("main", __name__)


@bp.get("/health")
def health():
    db = get_db()
    db.execute("SELECT 1")
    return jsonify({"status": "ok", "database": current_app.config["DATABASE"]})


@bp.get("/")
def index():
    return (
        "<!doctype html><html lang='de'><head><meta charset='utf-8'>"
        "<title>Blutdruck-App</title></head><body>"
        "<h1>Blutdruck-App</h1>"
        "<p>Grundgerüst läuft (Phase 1).</p>"
        "<p><a href='/health'>Health-Check</a></p>"
        "</body></html>"
    )
