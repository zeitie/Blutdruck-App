import io

from flask import Blueprint, current_app, jsonify, send_file

from .db import get_db
from .excel_io import TEMPLATE_FILENAME, XLSX_MIME, build_template_bytes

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
        "<p><a href='/health'>Health-Check</a> | "
        "<a href='/downloads/blutdruck-vorlage.xlsx'>Excel-Vorlage</a></p>"
        "</body></html>"
    )


@bp.get("/downloads/blutdruck-vorlage.xlsx")
def excel_template():
    return send_file(
        io.BytesIO(build_template_bytes()),
        mimetype=XLSX_MIME,
        as_attachment=True,
        download_name=TEMPLATE_FILENAME,
    )
