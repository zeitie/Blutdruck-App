"""PDF-Export fuer Messwerte, Statistik und Verlaufsgrafik."""

import io
import re

from flask import Blueprint, request, send_file

from .analysis import _measurements_in_range, _resolve_range
from .api import _error, _fetch, mark_conflicts
from .report_pdf import PARTS, build_report

report_bp = Blueprint("report", __name__, url_prefix="/api")

PDF_MIME = "application/pdf"


def _parse_parts():
    raw = request.args.get("parts")
    if not raw:
        return list(PARTS), None
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        return list(PARTS), None
    unknown = [part for part in parts if part not in PARTS]
    if unknown:
        return None, _error(
            "parts muss eine Kombination aus " + ", ".join(PARTS) + " sein.", 400
        )
    return parts, None


def _filename(person, from_dt, to_dt):
    name = f"{person['vorname']}-{person['nachname']}".strip("-")
    umlauts = {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "Ä": "Ae",
        "Ö": "Oe",
        "Ü": "Ue",
        "ß": "ss",
    }
    for source, target in umlauts.items():
        name = name.replace(source, target)
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", name)
    name = name.strip("-") or "person"
    return f"blutdruck-{name}-{from_dt:%Y%m%d}-{to_dt:%Y%m%d}.pdf"


@report_bp.get("/persons/<int:person_id>/report.pdf")
def person_report(person_id):
    person = _fetch("persons", person_id)
    if person is None:
        return _error("Person nicht gefunden.", 404)

    parts, err = _parse_parts()
    if err:
        return err

    rng, err = _resolve_range()
    if err:
        return err
    from_dt, to_dt = rng

    rows = _measurements_in_range(person_id, from_dt, to_dt)
    data = build_report(
        person, rows, from_dt, to_dt, parts, conflict_flags=mark_conflicts(rows)
    )
    return send_file(
        io.BytesIO(data),
        mimetype=PDF_MIME,
        as_attachment=True,
        download_name=_filename(person, from_dt, to_dt),
    )
