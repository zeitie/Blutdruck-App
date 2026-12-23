from datetime import datetime, timedelta, timezone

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

MEASUREMENT_FIELDS = ("sys", "dia", "puls", "beschwerden", "zeitpunkt", "aktiv", "nv")

INTAKE_FIELDS = ("medikament", "anzahl", "typ")


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _parse_iso(value):
    if not isinstance(value, str):
        raise ValueError("Datum muss ein Text sein.")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _to_db_time(dt):
    """Zeitstempel in das DB-Format (UTC, ohne Zeitzone) bringen.

    Naive Zeitstempel gelten als UTC - sonst wuerde die lokale Zeitzone
    des Hosts die Zeitraum-Filter verschieben.
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime(DB_TIME_FORMAT)


def _iso_z(db_str):
    dt = datetime.strptime(db_str, DB_TIME_FORMAT).replace(tzinfo=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _created_at(row):
    return datetime.strptime(row["created_at"], DB_TIME_FORMAT)


def _measurement_dict(row):
    result = dict(row)
    until = _created_at(row) + EDIT_WINDOW
    result["zeitpunkt"] = _iso_z(result["zeitpunkt"])
    result["created_at"] = _iso_z(result["created_at"])
    result["editable_until"] = until.strftime("%Y-%m-%dT%H:%M:%SZ")
    result["editable"] = _utcnow() <= until
    return result


def _require_editable(measurement_row):
    until = _created_at(measurement_row) + EDIT_WINDOW
    if _utcnow() > until:
        return _error(
            "Messwert kann nur innerhalb von 24 Stunden bearbeitet werden.",
            403,
            editable_until=until.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
    return None


EDIT_WINDOW = timedelta(hours=24)
FUTURE_TOLERANCE = timedelta(minutes=5)
DB_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def _error(message, status, **extra):
    return jsonify({"error": message, **extra}), status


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


def _validate_measurement_payload(data, partial=False, existing=None):
    if not isinstance(data, dict):
        return None, "JSON-Objekt erwartet."
    unknown = set(data) - set(MEASUREMENT_FIELDS)
    if unknown:
        return None, "Unbekannte Felder: " + ", ".join(sorted(unknown))
    cleaned = {}
    for key in ("sys", "dia"):
        if key in data:
            value = data[key]
            if not isinstance(value, int) or isinstance(value, bool):
                return None, f"{key} muss eine ganze Zahl sein."
            cleaned[key] = value
        elif not partial:
            return None, f"{key} ist erforderlich."
    for key, low, high in (("sys", 40, 300), ("dia", 25, 200)):
        if key in cleaned and not low <= cleaned[key] <= high:
            return None, f"{key} muss zwischen {low} und {high} liegen."
    if "puls" in data and data["puls"] is not None:
        value = data["puls"]
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or not 20 <= value <= 250
        ):
            return None, "puls muss eine ganze Zahl zwischen 20 und 250 sein."
        cleaned["puls"] = value
    merged_sys = cleaned.get("sys", existing["sys"] if existing else None)
    merged_dia = cleaned.get("dia", existing["dia"] if existing else None)
    if merged_sys is not None and merged_dia is not None and merged_sys <= merged_dia:
        return None, "sys muss groesser als dia sein."
    if "beschwerden" in data:
        value = data["beschwerden"]
        if value is not None and (not isinstance(value, str) or len(value) > 2000):
            return None, "beschwerden muss ein Text mit max. 2000 Zeichen sein."
        cleaned["beschwerden"] = value
    if "zeitpunkt" in data and data["zeitpunkt"] is not None:
        try:
            parsed = _parse_iso(data["zeitpunkt"])
        except ValueError:
            return None, "zeitpunkt muss ein ISO-8601-Datum sein."
        if parsed > datetime.now(timezone.utc) + FUTURE_TOLERANCE:
            return None, "zeitpunkt darf nicht in der Zukunft liegen."
        cleaned["zeitpunkt"] = _to_db_time(parsed)
    if "aktiv" in data:
        cleaned["aktiv"] = 1 if data["aktiv"] in (True, 1, "1") else 0
    if "nv" in data:
        cleaned["nv"] = 1 if data["nv"] in (True, 1, "1") else 0
    if partial and not cleaned:
        return None, "Keine Felder zum Aktualisieren."
    return cleaned, None


def _validate_intake_payload(data, partial=False):
    if not isinstance(data, dict):
        return None, "JSON-Objekt erwartet."
    unknown = set(data) - set(INTAKE_FIELDS)
    if unknown:
        return None, "Unbekannte Felder: " + ", ".join(sorted(unknown))
    cleaned = {}
    if "medikament" in data:
        value = data["medikament"]
        if not isinstance(value, str) or not value.strip():
            return None, "medikament darf nicht leer sein."
        cleaned["medikament"] = value.strip()
    elif not partial:
        return None, "medikament ist erforderlich."
    if "anzahl" in data:
        value = data["anzahl"]
        if value is not None and (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or value < 0
        ):
            return None, "anzahl muss eine nicht-negative Zahl sein."
        cleaned["anzahl"] = value
    if "typ" in data:
        value = data["typ"]
        if value is not None and not isinstance(value, str):
            return None, "typ muss ein Text sein."
        cleaned["typ"] = value.strip() if isinstance(value, str) else None
    if partial and not cleaned:
        return None, "Keine Felder zum Aktualisieren."
    return cleaned, None


CONFLICT_SAME_VALUES = "duplicate"
CONFLICT_DIFFERENT_VALUES = "conflict"


def mark_conflicts(rows):
    """Messungen mit identischem Zeitpunkt (Minute) markieren.

    ``conflict`` = gleicher Zeitpunkt, abweichende Werte (Import-Konflikt),
    ``duplicate`` = gleicher Zeitpunkt und gleiche Werte.
    """
    groups = {}
    for row in rows:
        groups.setdefault(row["zeitpunkt"], []).append(row)
    flags = {}
    for group in groups.values():
        if len(group) < 2:
            continue
        variants = {(row["sys"], row["dia"]) for row in group}
        flag = (
            CONFLICT_DIFFERENT_VALUES if len(variants) > 1 else CONFLICT_SAME_VALUES
        )
        for row in group:
            flags[row["id"]] = flag
    return flags


def _measurement_query(person_id, order="DESC"):
    query = "SELECT * FROM measurements WHERE person_id=?"
    params = [person_id]
    for arg, op in (("from", ">="), ("to", "<=")):
        value = request.args.get(arg)
        if value:
            try:
                parsed = _to_db_time(_parse_iso(value))
            except ValueError:
                return None, None, _error(f"{arg} muss ein ISO-8601-Datum sein.", 400)
            query += f" AND zeitpunkt {op} ?"
            params.append(parsed)
    aktiv = request.args.get("aktiv", "all")
    if aktiv in ("0", "1"):
        query += " AND aktiv=?"
        params.append(int(aktiv))
    elif aktiv != "all":
        return None, None, _error("aktiv muss 0, 1 oder all sein.", 400)
    nv = request.args.get("nv", "all")
    if nv in ("0", "1"):
        query += " AND nv=?"
        params.append(int(nv))
    elif nv != "all":
        return None, None, _error("nv muss 0, 1 oder all sein.", 400)
    query += f" ORDER BY zeitpunkt {order}, id {order}"
    return query, params, None


@api_bp.get("/persons/<int:person_id>/measurements")
def list_measurements(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    query, params, err = _measurement_query(person_id)
    if err:
        return err
    rows = get_db().execute(query, params).fetchall()
    flags = mark_conflicts(rows)
    result = []
    for row in rows:
        measurement = _measurement_dict(row)
        measurement["conflict"] = flags.get(row["id"])
        result.append(measurement)
    return jsonify(result)


@api_bp.post("/persons/<int:person_id>/measurements")
def create_measurement(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    data = request.get_json(silent=True)
    cleaned, err = _validate_measurement_payload(data)
    if err:
        return _error(err, 400)
    columns = ["person_id", "sys", "dia"]
    values = [person_id, cleaned["sys"], cleaned["dia"]]
    for key in ("puls", "beschwerden", "zeitpunkt", "aktiv", "nv"):
        if key in cleaned:
            columns.append(key)
            values.append(cleaned[key])
    measurement_id = _insert("measurements", columns, values)
    return jsonify(_measurement_dict(_fetch("measurements", measurement_id))), 201


@api_bp.get("/measurements/<int:measurement_id>")
def get_measurement(measurement_id):
    row = _fetch("measurements", measurement_id)
    if row is None:
        return _error("Messwert nicht gefunden.", 404)
    return jsonify(_measurement_dict(row))


@api_bp.put("/measurements/<int:measurement_id>")
def update_measurement(measurement_id):
    row = _fetch("measurements", measurement_id)
    if row is None:
        return _error("Messwert nicht gefunden.", 404)
    not_editable = _require_editable(row)
    if not_editable:
        return not_editable
    data = request.get_json(silent=True)
    cleaned, err = _validate_measurement_payload(data, partial=True, existing=row)
    if err:
        return _error(err, 400)
    _update("measurements", measurement_id, cleaned)
    return jsonify(_measurement_dict(_fetch("measurements", measurement_id)))


@api_bp.put("/measurements/<int:measurement_id>/lock")
def set_measurement_lock(measurement_id):
    """Messwert fuer die Statistik sperren bzw. wieder freigeben.

    Sperren ist - anders als Bearbeiten/Loeschen - **jederzeit** erlaubt:
    ``nv=1`` bedeutet "nicht verwertbar", der Datensatz bleibt in der Liste
    erhalten, wird aber in keiner Auswertung (Statistik, Diagramme, PDF/Excel-
    Statistik) beruecksichtigt.
    """
    row = _fetch("measurements", measurement_id)
    if row is None:
        return _error("Messwert nicht gefunden.", 404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "nv" not in data:
        return _error("Feld nv (true/false) ist erforderlich.", 400)
    cleaned, err = _validate_measurement_payload(data, partial=True, existing=row)
    if err:
        return _error(err, 400)
    _update("measurements", measurement_id, cleaned)
    return jsonify(_measurement_dict(_fetch("measurements", measurement_id)))


@api_bp.delete("/measurements/<int:measurement_id>")
def delete_measurement(measurement_id):
    row = _fetch("measurements", measurement_id)
    if row is None:
        return _error("Messwert nicht gefunden.", 404)
    not_editable = _require_editable(row)
    if not_editable:
        return not_editable
    _delete("measurements", measurement_id)
    return "", 204


@api_bp.get("/measurements/<int:measurement_id>/intakes")
def list_intakes(measurement_id):
    if _fetch("measurements", measurement_id) is None:
        return _error("Messwert nicht gefunden.", 404)
    rows = get_db().execute(
        "SELECT * FROM intakes WHERE measurement_id=? ORDER BY id", (measurement_id,)
    ).fetchall()
    return jsonify([dict(row) for row in rows])


@api_bp.post("/measurements/<int:measurement_id>/intakes")
def create_intake(measurement_id):
    row = _fetch("measurements", measurement_id)
    if row is None:
        return _error("Messwert nicht gefunden.", 404)
    not_editable = _require_editable(row)
    if not_editable:
        return not_editable
    data = request.get_json(silent=True)
    cleaned, err = _validate_intake_payload(data)
    if err:
        return _error(err, 400)
    intake_id = _insert(
        "intakes",
        ("measurement_id", "medikament", "anzahl", "typ"),
        (
            measurement_id,
            cleaned["medikament"],
            cleaned.get("anzahl"),
            cleaned.get("typ"),
        ),
    )
    return jsonify(dict(_fetch("intakes", intake_id))), 201


@api_bp.get("/intakes/<int:intake_id>")
def get_intake(intake_id):
    row = _fetch("intakes", intake_id)
    if row is None:
        return _error("Einnahme nicht gefunden.", 404)
    return jsonify(dict(row))


@api_bp.put("/intakes/<int:intake_id>")
def update_intake(intake_id):
    row = _fetch("intakes", intake_id)
    if row is None:
        return _error("Einnahme nicht gefunden.", 404)
    measurement = _fetch("measurements", row["measurement_id"])
    not_editable = _require_editable(measurement)
    if not_editable:
        return not_editable
    data = request.get_json(silent=True)
    cleaned, err = _validate_intake_payload(data, partial=True)
    if err:
        return _error(err, 400)
    _update("intakes", intake_id, cleaned)
    return jsonify(dict(_fetch("intakes", intake_id)))


@api_bp.delete("/intakes/<int:intake_id>")
def delete_intake(intake_id):
    row = _fetch("intakes", intake_id)
    if row is None:
        return _error("Einnahme nicht gefunden.", 404)
    measurement = _fetch("measurements", row["measurement_id"])
    not_editable = _require_editable(measurement)
    if not_editable:
        return not_editable
    _delete("intakes", intake_id)
    return "", 204
