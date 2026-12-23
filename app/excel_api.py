import io
import json
import re
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, send_file

from .api import _error, _fetch, _measurement_query, _person_exists, mark_conflicts
from .db import get_db
from .excel_io import EXPORT_PARTS, XLSX_MIME, build_export_bytes
from .import_io import ImportFormatError, parse_import
from .import_service import MODES, MODE_KEEP, apply_import, build_preview

excel_bp = Blueprint("excel", __name__, url_prefix="/api")


def _parse_parts():
    raw = request.args.get("parts")
    if not raw:
        return list(EXPORT_PARTS), None
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        return list(EXPORT_PARTS), None
    unknown = [part for part in parts if part not in EXPORT_PARTS]
    if unknown:
        return None, _error(
            "parts muss eine Kombination aus " + ", ".join(EXPORT_PARTS) + " sein.", 400
        )
    return parts, None


def _period_label():
    from_value = request.args.get("from")
    to_value = request.args.get("to")

    def _fmt(value):
        try:
            text = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return value
        return parsed.strftime("%d.%m.%Y")

    if from_value or to_value:
        return f"{_fmt(from_value) if from_value else 'Anfang'} bis {_fmt(to_value) if to_value else 'heute'} (UTC)"
    return "alle Messwerte"


@excel_bp.get("/persons/<int:person_id>/measurements/export.xlsx")
def export_measurements(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    parts, err = _parse_parts()
    if err:
        return err
    query, params, err = _measurement_query(person_id, order="ASC")
    if err:
        return err
    rows = get_db().execute(query, params).fetchall()
    intake_rows = get_db().execute(
        "SELECT i.* FROM intakes i JOIN measurements m ON i.measurement_id = m.id"
        " WHERE m.person_id=? ORDER BY m.zeitpunkt, m.id, i.id",
        (person_id,),
    ).fetchall()
    person = _fetch("persons", person_id)
    stats_rows = [row for row in rows if row["aktiv"] and not row["nv"]]
    payload = build_export_bytes(
        person,
        rows,
        intake_rows,
        stats_rows,
        _period_label(),
        parts,
        mark_conflicts(rows),
    )
    slug = re.sub(r"[^a-z0-9]+", "-", person["nachname"].lower()).strip("-") or "person"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return send_file(
        io.BytesIO(payload),
        mimetype=XLSX_MIME,
        as_attachment=True,
        download_name=f"blutdruck-{slug}-{stamp}.xlsx",
    )


def _import_options():
    """Optionale Parameter fuer die manuelle Formaterkennung."""
    separator = request.form.get("separator") or request.args.get("separator") or None
    if separator in ("", "auto"):
        separator = None
    encoding = request.form.get("encoding") or request.args.get("encoding") or None
    if encoding in ("", "auto"):
        encoding = None
    columns = request.form.get("columns") or request.args.get("columns") or None
    if isinstance(columns, str):
        try:
            columns = json.loads(columns)
        except json.JSONDecodeError:
            raise ImportFormatError("columns muss ein JSON-Objekt sein.")
    if columns is not None and not isinstance(columns, dict):
        raise ImportFormatError("columns muss ein JSON-Objekt sein.")
    return separator, encoding, columns


def _read_upload():
    file = request.files.get("file")
    if file is None or not file.filename:
        raise ImportFormatError(
            "Datei im Feld 'file' fehlt (multipart/form-data, .xlsx oder .csv)."
        )
    separator, encoding, columns = _import_options()
    return parse_import(
        file.read(), file.filename, separator=separator, encoding=encoding, columns=columns
    )


@excel_bp.post("/persons/<int:person_id>/measurements/import/preview")
def import_preview(person_id):
    """Trockenlauf: zeigt Zeilen, Duplikate, Konflikte und Fehler - ohne Schreiben."""
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    try:
        actions, errors, meta = _read_upload()
    except ImportFormatError as exc:
        return jsonify(
            {
                "ok": False,
                "needs_manual": True,
                "message": str(exc),
                "rows": [],
                "summary": {"total": 0, "new": 0, "duplicate": 0, "conflict": 0, "error": 0},
            }
        )
    preview = build_preview(person_id, actions, errors, meta)
    preview["ok"] = True
    preview["needs_manual"] = False
    return jsonify(preview)


@excel_bp.post("/persons/<int:person_id>/measurements/import")
def import_measurements(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    mode = request.form.get("mode") or request.args.get("mode") or MODE_KEEP
    if mode not in MODES:
        return _error("mode muss 'keep' oder 'overwrite' sein.", 400)
    try:
        actions, errors, _meta = _read_upload()
    except ImportFormatError as exc:
        return _error(str(exc), 400)

    result = apply_import(person_id, actions, mode=mode)
    result["skipped"] = [
        {"row": error["row"], "error": error["error"]} for error in errors
    ] + result["skipped"]
    result["skipped"].sort(key=lambda entry: entry["row"])

    # 400 nur, wenn die Datei keinen einzigen verwertbaren Datensatz enthielt
    if not actions:
        return jsonify(result), 400
    return jsonify(result), 201
