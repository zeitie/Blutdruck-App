import io

from flask import Blueprint, current_app, jsonify, render_template, send_file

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
    return render_template("index.html")


@bp.get("/downloads/blutdruck-vorlage.xlsx")
def excel_template():
    return send_file(
        io.BytesIO(build_template_bytes()),
        mimetype=XLSX_MIME,
        as_attachment=True,
        download_name=TEMPLATE_FILENAME,
    )
