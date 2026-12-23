"""Vorschau und Ausfuehrung des Imports (Duplikat-/Konflikterkennung)."""

from .api import DB_TIME_FORMAT, _fetch, _insert, _utcnow
from .db import get_db

MODE_KEEP = "keep"
MODE_OVERWRITE = "overwrite"
MODES = (MODE_KEEP, MODE_OVERWRITE)


def _by_time_index(person_id, zeitpunkte):
    """Vorhandene Messungen der Person, gruppiert nach Zeitpunkt."""
    if not zeitpunkte:
        return {}
    low, high = min(zeitpunkte), max(zeitpunkte)
    rows = get_db().execute(
        "SELECT id, zeitpunkt, sys, dia FROM measurements"
        " WHERE person_id=? AND zeitpunkt BETWEEN ? AND ?",
        (person_id, low, high),
    ).fetchall()
    index = {}
    for row in rows:
        index.setdefault(row["zeitpunkt"], []).append(row)
    return index


def _classify_measurement(measurement, index, seen=None):
    """Status einer Zeile bestimmen.

    Rueckgabe: ``(status, reference_id, duplicate_in_file)``. ``index`` enthaelt die
    vorhandenen Messungen (DB bzw. bereits angelegte Zeilen dieses Imports),
    ``seen`` die in dieser Datei bereits gesehenen identischen Zeilen
    (Schluessel ``(zeitpunkt, sys, dia)`` -> Zeilennummer).
    """
    zeitpunkt = measurement.get("zeitpunkt")
    if zeitpunkt is None:
        return "new", None, False
    candidates = index.get(zeitpunkt)
    if candidates:
        for candidate in candidates:
            if candidate["sys"] == measurement["sys"] and candidate["dia"] == measurement["dia"]:
                return "duplicate", candidate["id"], False
    key = (zeitpunkt, measurement["sys"], measurement["dia"])
    if seen is not None and key in seen:
        return "duplicate", None, True
    if candidates:
        return "conflict", candidates[0]["id"], False
    return "new", None, False


def build_preview(person_id, actions, errors, meta):
    """Vorschau ohne Schreibzugriff: Status je Zeile plus Zaehler."""
    zeitpunkte = [
        action["measurement"]["zeitpunkt"]
        for action in actions
        if action["measurement"] and action["measurement"].get("zeitpunkt")
    ]
    index = _by_time_index(person_id, zeitpunkte)

    rows = []
    seen = {}
    last_reference_id = None
    summary = {"total": 0, "new": 0, "duplicate": 0, "conflict": 0, "error": 0, "intake": 0}
    for action in actions:
        measurement = action["measurement"]
        intake = action["intake"]
        if measurement is not None:
            status, duplicate_of, in_file = _classify_measurement(measurement, index, seen)
            if measurement.get("zeitpunkt"):
                seen.setdefault(
                    (measurement["zeitpunkt"], measurement["sys"], measurement["dia"]),
                    action["row"],
                )
            rows.append(
                {
                    "row": action["row"],
                    "kind": "measurement",
                    "status": status,
                    "duplicate_of": duplicate_of,
                    "duplicate_in_file": in_file,
                    "error": None,
                    "data": dict(measurement),
                }
            )
            summary[status] += 1
            summary["total"] += 1
            last_reference_id = duplicate_of if status == "duplicate" else None
        if intake is not None:
            status = "new"
            duplicate_of = None
            if last_reference_id is not None and _intake_exists(last_reference_id, intake):
                status = "duplicate"
                duplicate_of = last_reference_id
            rows.append(
                {
                    "row": action["row"],
                    "kind": "intake",
                    "status": status,
                    "duplicate_of": duplicate_of,
                    "duplicate_in_file": False,
                    "error": None,
                    "data": dict(intake),
                }
            )
            summary[status] += 1
            summary["intake"] += 1
            summary["total"] += 1

    for error in errors:
        rows.append(
            {
                "row": error["row"],
                "kind": "error",
                "status": "error",
                "duplicate_of": None,
                "duplicate_in_file": False,
                "error": error["error"],
                "data": None,
            }
        )
        summary["error"] += 1
        summary["total"] += 1

    rows.sort(key=lambda item: (item["row"], item["kind"]))
    return {
        "meta": meta,
        "rows": rows,
        "summary": summary,
        "duplicates_present": summary["duplicate"] > 0,
        "conflicts_present": summary["conflict"] > 0,
    }


def _intake_exists(measurement_id, intake):
    row = get_db().execute(
        "SELECT 1 FROM intakes WHERE measurement_id=? AND medikament=?"
        " AND anzahl IS ? AND typ IS ?",
        (measurement_id, intake["medikament"], intake.get("anzahl"), intake.get("typ")),
    ).fetchone()
    return row is not None


def _insert_intake(measurement_id, intake):
    """Einnahme anlegen; identische Einnahme am selben Messwert nicht doppeln."""
    if _intake_exists(measurement_id, intake):
        return False
    _insert(
        "intakes",
        ("measurement_id", "medikament", "anzahl", "typ"),
        (measurement_id, intake["medikament"], intake.get("anzahl"), intake.get("typ")),
    )
    return True


def _overwrite_measurement(measurement_id, measurement, intake):
    """Vorhandenen Messwert aktualisieren - bewusst ohne 24-h-Regel.

    Die 24-Stunden-Sperre gilt fuer die manuelle Bearbeitung; eine bewusst
    bestaetigte Import-Korrektur darf sie umgehen.
    """
    db = get_db()
    db.execute(
        "UPDATE measurements SET puls=?, beschwerden=?, aktiv=?, nv=? WHERE id=?",
        (
            measurement.get("puls"),
            measurement.get("beschwerden"),
            measurement.get("aktiv", 1),
            measurement.get("nv", 0),
            measurement_id,
        ),
    )
    db.commit()
    if intake is not None:
        db.execute("DELETE FROM intakes WHERE measurement_id=?", (measurement_id,))
        db.commit()
        _insert_intake(measurement_id, intake)


def apply_import(person_id, actions, mode=MODE_KEEP):
    """Aktionen in die Datenbank schreiben.

    - neue Zeilen: anlegen
    - Duplikate: ``keep`` = ueberspringen, ``overwrite`` = vorhandenen Wert aktualisieren
    - Konflikte (gleicher Zeitpunkt, andere Werte): immer als **zusaetzlicher**
      Datensatz anlegen; der Nutzer loescht den unerwuenschten Eintrag manuell
    """
    if mode not in MODES:
        raise ValueError("mode muss 'keep' oder 'overwrite' sein.")

    zeitpunkte = [
        action["measurement"]["zeitpunkt"]
        for action in actions
        if action["measurement"] and action["measurement"].get("zeitpunkt")
    ]
    index = _by_time_index(person_id, zeitpunkte)

    imported = updated = intakes = 0
    skipped = []
    last_measurement_id = None

    for action in actions:
        measurement = action["measurement"]
        intake = action["intake"]
        row = action["row"]

        if measurement is not None:
            status, reference_id, _in_file = _classify_measurement(measurement, index)
            if status == "duplicate" and mode == MODE_KEEP:
                skipped.append({"row": row, "error": "Duplikat (unveraendert)"})
                last_measurement_id = reference_id
                continue
            if status == "duplicate" and mode == MODE_OVERWRITE:
                _overwrite_measurement(reference_id, measurement, intake)
                updated += 1
                if intake is not None:
                    intakes += 1
                last_measurement_id = reference_id
                continue

            columns = ["person_id", "sys", "dia"]
            values = [person_id, measurement["sys"], measurement["dia"]]
            for key in ("puls", "beschwerden", "zeitpunkt", "aktiv", "nv"):
                if key in measurement:
                    columns.append(key)
                    values.append(measurement[key])
            if "zeitpunkt" not in measurement:
                columns.append("zeitpunkt")
                values.append(_utcnow().strftime(DB_TIME_FORMAT))
            measurement_id = _insert("measurements", columns, values)
            imported += 1
            last_measurement_id = measurement_id
            # Eigene Neu-Anlage in den Index uebernehmen, damit identische Zeilen
            # derselben Datei nicht ein zweites Mal angelegt werden
            if measurement.get("zeitpunkt"):
                index.setdefault(measurement["zeitpunkt"], []).append(
                    {
                        "id": measurement_id,
                        "sys": measurement["sys"],
                        "dia": measurement["dia"],
                    }
                )
            if intake is not None and _insert_intake(measurement_id, intake):
                intakes += 1
            continue

        if intake is not None:
            if last_measurement_id is None:
                skipped.append(
                    {"row": row, "error": "Einnahme ohne vorherigen Messwert in dieser Datei."}
                )
                continue
            if _insert_intake(last_measurement_id, intake):
                intakes += 1
            else:
                skipped.append(
                    {"row": row, "error": "Einnahme bereits vorhanden (unveraendert)"}
                )

    person = _fetch("persons", person_id)
    return {
        "person": person["id"] if person else person_id,
        "imported": imported,
        "updated": updated,
        "intakes": intakes,
        "skipped": skipped,
        "mode": mode,
    }
