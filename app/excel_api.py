import io
import re
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, send_file

from .api import _error, _fetch, _insert, _measurement_query, _person_exists
from .db import get_db
from .excel_io import (
    XLSX_MIME,
    ExcelImportError,
    build_measurements_bytes,
    parse_measurements_workbook,
)

excel_bp = Blueprint("excel", __name__, url_prefix="/api")


@excel_bp.get("/persons/<int:person_id>/measurements/export.xlsx")
def export_measurements(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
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
    payload = build_measurements_bytes(person, rows, intake_rows)
    slug = re.sub(r"[^a-z0-9]+", "-", person["nachname"].lower()).strip("-") or "person"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return send_file(
        io.BytesIO(payload),
        mimetype=XLSX_MIME,
        as_attachment=True,
        download_name=f"blutdruck-{slug}-{stamp}.xlsx",
    )


@excel_bp.post("/persons/<int:person_id>/measurements/import")
def import_measurements(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    file = request.files.get("file")
    if file is None or not file.filename:
        return _error("Excel-Datei im Feld 'file' fehlt (multipart/form-data).", 400)
    try:
        actions, errors = parse_measurements_workbook(file.read())
    except ExcelImportError as exc:
        return _error(str(exc), 400)
    imported = 0
    intakes = 0
    last_measurement_id = None
    for action in actions:
        measurement = action["measurement"]
        if measurement is not None:
            columns = ["person_id", "sys", "dia"]
            values = [person_id, measurement["sys"], measurement["dia"]]
            for key in ("puls", "beschwerden", "zeitpunkt", "aktiv", "nv"):
                if key in measurement:
                    columns.append(key)
                    values.append(measurement[key])
            last_measurement_id = _insert("measurements", columns, values)
            imported += 1
        intake = action["intake"]
        if intake is not None:
            if last_measurement_id is None:
                errors.append(
                    {
                        "row": action["row"],
                        "error": "Einnahme ohne vorherigen Messwert in dieser Datei.",
                    }
                )
                continue
            _insert(
                "intakes",
                ("measurement_id", "medikament", "anzahl", "typ"),
                (
                    last_measurement_id,
                    intake["medikament"],
                    intake["anzahl"],
                    intake["typ"],
                ),
            )
            intakes += 1
    if imported == 0 and errors:
        return _error("Keine Messwert-Zeile konnte importiert werden.", 400, skipped=errors)
    errors.sort(key=lambda entry: entry["row"])
    return (
        jsonify(
            {
                "imported": imported,
                "intakes": intakes,
                "skipped": errors,
                "filename": file.filename,
            }
        ),
        201,
    )
