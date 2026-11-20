from datetime import datetime

from flask import Blueprint, jsonify, request

from .db import get_db

api_bp = Blueprint("api", __name__, url_prefix="/api")

MAX_PERSONS = 5

PERSON_FIELDS = (
    "nachname",
    "vorname",
    "geburtsjahr",
    "hausarzt_name",
    "hausarzt_telefon",
    "hausarzt_email",
    "rezept_email_vorlage",
    "bluetooth_device_id",
    "aktiv",
)

PERSON_TEXT_FIELDS = (
    "hausarzt_name",
    "hausarzt_telefon",
    "hausarzt_email",
    "rezept_email_vorlage",
    "bluetooth_device_id",
)

MEDICATION_FIELDS = (
    "name",
    "einheit",
    "verordnung",
    "bestand",
    "bestand_melde_schwelle",
    "aktiv",
)


def _error(message, status):
    return jsonify({"error": message}), status


def _person_exists(person_id):
    row = get_db().execute(
        "SELECT 1 FROM persons WHERE id=?", (person_id,)
    ).fetchone()
    return row is not None


def _medication_exists(medication_id):
    row = get_db().execute(
        "SELECT 1 FROM medications WHERE id=?", (medication_id,)
    ).fetchone()
    return row is not None


def _fetch(table, row_id):
    return get_db().execute(
        f"SELECT * FROM {table} WHERE id=?", (row_id,)
    ).fetchone()


def _insert(table, columns, values):
    db = get_db()
    placeholders = ", ".join("?" for _ in columns)
    cur = db.execute(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})", values
    )
    db.commit()
    return cur.lastrowid


def _update(table, row_id, cleaned):
    db = get_db()
    assignments = ", ".join(f"{key}=?" for key in cleaned)
    db.execute(
        f"UPDATE {table} SET {assignments} WHERE id=?",
        (*cleaned.values(), row_id),
    )
    db.commit()


def _delete(table, row_id):
    db = get_db()
    db.execute(f"DELETE FROM {table} WHERE id=?", (row_id,))
    db.commit()


def _validate_person_payload(data, partial=False):
    if not isinstance(data, dict):
        return None, "JSON-Objekt erwartet."
    unknown = set(data) - set(PERSON_FIELDS)
    if unknown:
        return None, "Unbekannte Felder: " + ", ".join(sorted(unknown))
    cleaned = {}
    for key in ("nachname", "vorname"):
        if key in data:
            value = data[key]
            if not isinstance(value, str) or not value.strip():
                return None, f"{key} darf nicht leer sein."
            cleaned[key] = value.strip()
        elif not partial:
            return None, f"{key} ist erforderlich."
    if "geburtsjahr" in data and data["geburtsjahr"] is not None:
        year = data["geburtsjahr"]
        if (
            not isinstance(year, int)
            or isinstance(year, bool)
            or not 1900 <= year <= datetime.now().year
        ):
            return None, "geburtsjahr muss eine Jahreszahl zwischen 1900 und heute sein."
        cleaned["geburtsjahr"] = year
    for key in PERSON_TEXT_FIELDS:
        if key in data:
            value = data[key]
            if value is not None and not isinstance(value, str):
                return None, f"{key} muss ein Text sein."
            cleaned[key] = value.strip() if isinstance(value, str) else None
    if cleaned.get("hausarzt_email") and "@" not in cleaned["hausarzt_email"]:
        return None, "hausarzt_email ist keine gueltige E-Mail-Adresse."
    if "aktiv" in data:
        cleaned["aktiv"] = 1 if data["aktiv"] in (True, 1, "1") else 0
    if partial and not cleaned:
        return None, "Keine Felder zum Aktualisieren."
    return cleaned, None


def _validate_medication_payload(data, partial=False):
    if not isinstance(data, dict):
        return None, "JSON-Objekt erwartet."
    unknown = set(data) - set(MEDICATION_FIELDS)
    if unknown:
        return None, "Unbekannte Felder: " + ", ".join(sorted(unknown))
    cleaned = {}
    if "name" in data:
        value = data["name"]
        if not isinstance(value, str) or not value.strip():
            return None, "name darf nicht leer sein."
        cleaned["name"] = value.strip()
    elif not partial:
        return None, "name ist erforderlich."
    for key in ("einheit", "verordnung"):
        if key in data:
            value = data[key]
            if value is not None and not isinstance(value, str):
                return None, f"{key} muss ein Text sein."
            cleaned[key] = value.strip() if isinstance(value, str) else None
    for key in ("bestand", "bestand_melde_schwelle"):
        if key in data:
            value = data[key]
            if value is not None and (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or value < 0
            ):
                return None, f"{key} muss eine nicht-negative Zahl sein."
            cleaned[key] = value
    if "aktiv" in data:
        cleaned["aktiv"] = 1 if data["aktiv"] in (True, 1, "1") else 0
    if partial and not cleaned:
        return None, "Keine Felder zum Aktualisieren."
    return cleaned, None


@api_bp.get("/persons")
def list_persons():
    rows = get_db().execute(
        "SELECT * FROM persons ORDER BY nachname, vorname"
    ).fetchall()
    return jsonify([dict(row) for row in rows])


@api_bp.post("/persons")
def create_person():
    data = request.get_json(silent=True)
    cleaned, err = _validate_person_payload(data)
    if err:
        return _error(err, 400)
    db = get_db()
    count = db.execute("SELECT COUNT(*) AS c FROM persons").fetchone()["c"]
    if count >= MAX_PERSONS:
        return _error(f"Maximal {MAX_PERSONS} Personen moeglich.", 409)
    person_id = _insert(
        "persons",
        (
            "nachname",
            "vorname",
            "geburtsjahr",
            "hausarzt_name",
            "hausarzt_telefon",
            "hausarzt_email",
            "rezept_email_vorlage",
            "bluetooth_device_id",
            "aktiv",
        ),
        (
            cleaned["nachname"],
            cleaned["vorname"],
            cleaned.get("geburtsjahr"),
            cleaned.get("hausarzt_name"),
            cleaned.get("hausarzt_telefon"),
            cleaned.get("hausarzt_email"),
            cleaned.get("rezept_email_vorlage"),
            cleaned.get("bluetooth_device_id"),
            cleaned.get("aktiv", 1),
        ),
    )
    return jsonify(dict(_fetch("persons", person_id))), 201


@api_bp.get("/persons/<int:person_id>")
def get_person(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    return jsonify(dict(_fetch("persons", person_id)))


@api_bp.put("/persons/<int:person_id>")
def update_person(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    data = request.get_json(silent=True)
    cleaned, err = _validate_person_payload(data, partial=True)
    if err:
        return _error(err, 400)
    _update("persons", person_id, cleaned)
    return jsonify(dict(_fetch("persons", person_id)))


@api_bp.delete("/persons/<int:person_id>")
def delete_person(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    _delete("persons", person_id)
    return "", 204


@api_bp.get("/persons/<int:person_id>/medications")
def list_medications(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    rows = get_db().execute(
        "SELECT * FROM medications WHERE person_id=? ORDER BY name", (person_id,)
    ).fetchall()
    return jsonify([dict(row) for row in rows])


@api_bp.post("/persons/<int:person_id>/medications")
def create_medication(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    data = request.get_json(silent=True)
    cleaned, err = _validate_medication_payload(data)
    if err:
        return _error(err, 400)
    medication_id = _insert(
        "medications",
        (
            "person_id",
            "name",
            "einheit",
            "verordnung",
            "bestand",
            "bestand_melde_schwelle",
            "aktiv",
        ),
        (
            person_id,
            cleaned["name"],
            cleaned.get("einheit"),
            cleaned.get("verordnung"),
            cleaned.get("bestand"),
            cleaned.get("bestand_melde_schwelle"),
            cleaned.get("aktiv", 1),
        ),
    )
    return jsonify(dict(_fetch("medications", medication_id))), 201


@api_bp.get("/medications/<int:medication_id>")
def get_medication(medication_id):
    if not _medication_exists(medication_id):
        return _error("Medikament nicht gefunden.", 404)
    return jsonify(dict(_fetch("medications", medication_id)))


@api_bp.put("/medications/<int:medication_id>")
def update_medication(medication_id):
    if not _medication_exists(medication_id):
        return _error("Medikament nicht gefunden.", 404)
    data = request.get_json(silent=True)
    cleaned, err = _validate_medication_payload(data, partial=True)
    if err:
        return _error(err, 400)
    _update("medications", medication_id, cleaned)
    return jsonify(dict(_fetch("medications", medication_id)))


@api_bp.delete("/medications/<int:medication_id>")
def delete_medication(medication_id):
    if not _medication_exists(medication_id):
        return _error("Medikament nicht gefunden.", 404)
    _delete("medications", medication_id)
    return "", 204
