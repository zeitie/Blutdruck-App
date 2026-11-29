import io
from datetime import date, datetime, time, timezone

from openpyxl import Workbook, load_workbook

from .api import (
    DB_TIME_FORMAT,
    FUTURE_TOLERANCE,
    _iso_z,
    _parse_iso,
    _to_db_time,
    _utcnow,
)

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SHEET_MESSWERTE = "Messwerte"
TEMPLATE_FILENAME = "blutdruck-vorlage.xlsx"

HEADERS = (
    "datum",
    "zeit",
    "sys",
    "dia",
    "puls",
    "beschwerden",
    "medikament",
    "anzahl",
    "typ",
    "aktiv",
    "nv",
)
LEGACY_HEADERS = ("zeitpunkt",)
KNOWN_HEADERS = HEADERS + LEGACY_HEADERS

ANLEITUNG = [
    ["Blutdruck-App - Excel-Vorlage fuer die Messwert-Erfassung"],
    [""],
    ["Arbeitsblatt 'Messwerte', eine Zeile pro Messung:"],
    ["  datum        Datum der Messung als Excel-Datum oder Text JJJJ-MM-TT (z.B. 2026-11-20)."],
    ["  zeit         Uhrzeit als Excel-Uhrzeit oder Text SS:MM[:SS] (z.B. 08:30). Leer = 00:00."],
    ["               Datum und Uhrzeit ohne Zeitzone gelten als UTC. Sind beide Spalten leer,"],
    ["               wird der Zeitpunkt des Imports verwendet (max. 5 Minuten Zukunft erlaubt)."],
    ["               (Aeltere Dateien mit der Spalte 'zeitpunkt' als ISO-8601-Text werden"],
    ["               weiterhin importiert.)"],
    ["  sys          oberer Blutdruck in mmHg, ganze Zahl 40-300 (Pflicht)."],
    ["  dia          unterer Blutdruck in mmHg, ganze Zahl 25-200 (Pflicht). sys muss groesser als dia sein."],
    ["  puls         Puls in Schlaegen/min, ganze Zahl 20-250 (optional)."],
    ["  beschwerden  Freitext, z.B. Flimmern oder Herzrasen (optional, max. 2000 Zeichen)."],
    ["  medikament   Name des eingenommenen Medikaments (optional). Steht hier ein Name, wird eine"],
    ["               Tabletteneinnahme erfasst - entweder in derselben Zeile wie der Messwert oder in"],
    ["               einer Folgezeile mit leeren sys/dia-Spalten (Einnahme zum vorherigen Messwert)."],
    ["  anzahl       Anzahl der Einnahmen, nicht-negative Zahl (optional)."],
    ["  typ          Art der Einnahme, z.B. Tablette (optional)."],
    ["  aktiv        1 = aktiv, 0 = deaktiviert (optional, Standard 1)."],
    ["  nv           'x', 'X' oder 1 = nicht verwenden: der Messwert wird importiert, aber in"],
    ["               Statistiken und Diagrammen nicht beruecksichtigt. Leer = verwenden."],
    [""],
    ["Die Beispielzeilen in diesem Arbeitsblatt vor dem Import bitte loeschen."],
    [""],
    ["Export-Dateien der App verwenden dasselbe Format und koennen wieder importiert werden."],
]

EXAMPLE_ROWS = [
    [date(2026, 11, 20), time(8, 30), 128, 82, 64, "leichtes Flimmern", "Ramipril 5 mg", 1, "Tablette", 1, None],
    [None, None, None, None, None, None, "Metoprolol 47,5 mg", 0.5, "Tablette", None, None],
    [date(2026, 11, 19), time(7, 45), 135, 85, None, "Messfehler?", None, None, None, 1, "x"],
]


class ExcelImportError(ValueError):
    pass


def _to_bytes(wb):
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _add_anleitung(wb):
    ws = wb.create_sheet("Anleitung")
    for row in ANLEITUNG:
        ws.append(row)


def _set_datetime_formats(ws, row_number):
    ws.cell(row_number, 1).number_format = "YYYY-MM-DD"
    ws.cell(row_number, 2).number_format = "HH:MM:SS"


def build_template_bytes():
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_MESSWERTE
    ws.append(list(HEADERS))
    for row in EXAMPLE_ROWS:
        ws.append(row)
        _set_datetime_formats(ws, ws.max_row)
    _add_anleitung(wb)
    return _to_bytes(wb)


def write_template(path):
    with open(path, "wb") as handle:
        handle.write(build_template_bytes())


def build_measurements_bytes(person, measurement_rows, intake_rows):
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_MESSWERTE
    ws.append(list(HEADERS))
    intakes_by_measurement = {}
    for row in intake_rows:
        intakes_by_measurement.setdefault(row["measurement_id"], []).append(row)
    for row in measurement_rows:
        dt = datetime.strptime(row["zeitpunkt"], DB_TIME_FORMAT)
        ws.append(
            [
                dt.date(),
                dt.time(),
                row["sys"],
                row["dia"],
                row["puls"],
                row["beschwerden"],
                None,
                None,
                None,
                row["aktiv"],
                "X" if row["nv"] else None,
            ]
        )
        _set_datetime_formats(ws, ws.max_row)
        for intake in intakes_by_measurement.get(row["id"], []):
            ws.append(
                [
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    intake["medikament"],
                    intake["anzahl"],
                    intake["typ"],
                    None,
                    None,
                ]
            )
    info = wb.create_sheet("Info")
    info.append(["Person", f"{person['vorname']} {person['nachname']}"])
    info.append(["Erstellt am (UTC)", _iso_z(_utcnow().strftime("%Y-%m-%d %H:%M:%S"))])
    info.append(["Anzahl Messwerte", len(measurement_rows)])
    return _to_bytes(wb)


def _is_empty(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _as_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            as_float = float(value.strip())
        except ValueError:
            return None
        if as_float.is_integer():
            return int(as_float)
    return None


def _as_text(value):
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _parse_date_cell(value):
    if _is_empty(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value.strip())
    raise ValueError("datum muss ein Datum oder Text im Format JJJJ-MM-TT sein.")


def _parse_time_cell(value):
    if _is_empty(value):
        return None
    if isinstance(value, datetime):
        return value.time().replace(tzinfo=None)
    if isinstance(value, time):
        return value.replace(tzinfo=None)
    if isinstance(value, str):
        return time.fromisoformat(value.strip())
    raise ValueError("zeit muss eine Uhrzeit oder Text im Format SS:MM[:SS] sein.")


def _parse_nv(value):
    if _is_empty(value):
        return 0
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (int, float)):
        if value in (0, 1):
            return int(value)
        raise ValueError("nv darf nur x, X, 0 oder 1 sein.")
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("x", "1", "true"):
            return 1
        if text in ("0", "false"):
            return 0
    raise ValueError("nv darf nur x, X, 0 oder 1 sein.")


def _parse_aktiv(value):
    if _is_empty(value):
        return 1
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (int, float)):
        if value in (0, 1):
            return int(value)
        return None
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "ja", "wahr", "true", "aktiv"):
            return 1
        if text in ("0", "nein", "falsch", "false", "inaktiv"):
            return 0
    return None


def _resolve_zeitpunkt(values):
    try:
        datum = _parse_date_cell(values.get("datum"))
        zeit = _parse_time_cell(values.get("zeit"))
    except ValueError as exc:
        return None, str(exc)
    if datum is None and zeit is None and not _is_empty(values.get("zeitpunkt")):
        try:
            parsed = _parse_iso(values["zeitpunkt"])
        except ValueError:
            return None, "zeitpunkt muss ein ISO-8601-Datum sein."
    elif datum is not None:
        parsed = datetime.combine(datum, zeit or time(0, 0), tzinfo=timezone.utc)
    elif zeit is not None:
        return None, "datum fehlt, wenn zeit angegeben ist."
    else:
        return None, None
    if parsed > datetime.now(timezone.utc) + FUTURE_TOLERANCE:
        return None, "zeitpunkt darf nicht in der Zukunft liegen."
    return _to_db_time(parsed), None


def _parse_row(row_number, values):
    sys_raw = values.get("sys")
    dia_raw = values.get("dia")
    medikament = _as_text(values.get("medikament"))
    has_sys = not _is_empty(sys_raw)
    has_dia = not _is_empty(dia_raw)

    intake = None
    if medikament or not _is_empty(values.get("anzahl")) or not _is_empty(values.get("typ")):
        anzahl_raw = values.get("anzahl")
        anzahl = None
        if not _is_empty(anzahl_raw):
            if isinstance(anzahl_raw, bool) or not isinstance(anzahl_raw, (int, float)):
                try:
                    anzahl = float(str(anzahl_raw).strip())
                except ValueError:
                    return None, "anzahl muss eine nicht-negative Zahl sein."
            else:
                anzahl = float(anzahl_raw)
            if anzahl < 0:
                return None, "anzahl muss eine nicht-negative Zahl sein."
        typ = _as_text(values.get("typ"))
        intake = {"medikament": medikament, "anzahl": anzahl, "typ": typ}
        if intake["medikament"] is None:
            return None, "medikament darf nicht leer sein."

    if not has_sys and not has_dia:
        if intake is not None:
            return {"row": row_number, "measurement": None, "intake": intake}, None
        return None, "sys und dia fehlen."
    if not has_sys or not has_dia:
        return None, "sys und dia sind erforderlich."

    sys_value = _as_int(sys_raw)
    dia_value = _as_int(dia_raw)
    if sys_value is None:
        return None, "sys muss eine ganze Zahl sein."
    if dia_value is None:
        return None, "dia muss eine ganze Zahl sein."
    if not 40 <= sys_value <= 300:
        return None, "sys muss zwischen 40 und 300 liegen."
    if not 25 <= dia_value <= 200:
        return None, "dia muss zwischen 25 und 200 liegen."
    if sys_value <= dia_value:
        return None, "sys muss groesser als dia sein."

    cleaned = {"sys": sys_value, "dia": dia_value}
    puls = None if _is_empty(values.get("puls")) else _as_int(values.get("puls"))
    if not _is_empty(values.get("puls")) and puls is None:
        return None, "puls muss eine ganze Zahl zwischen 20 und 250 sein."
    if puls is not None and not 20 <= puls <= 250:
        return None, "puls muss eine ganze Zahl zwischen 20 und 250 sein."
    if puls is not None:
        cleaned["puls"] = puls

    beschwerden_text = _as_text(values.get("beschwerden"))
    if beschwerden_text is not None:
        if len(beschwerden_text) > 2000:
            return None, "beschwerden darf max. 2000 Zeichen haben."
        cleaned["beschwerden"] = beschwerden_text

    zeitpunkt, err = _resolve_zeitpunkt(values)
    if err:
        return None, err
    if zeitpunkt is not None:
        cleaned["zeitpunkt"] = zeitpunkt

    aktiv = _parse_aktiv(values.get("aktiv"))
    if aktiv is None:
        return None, "aktiv muss 0 oder 1 sein."
    cleaned["aktiv"] = aktiv

    try:
        cleaned["nv"] = _parse_nv(values.get("nv"))
    except ValueError as exc:
        return None, str(exc)

    return {"row": row_number, "measurement": cleaned, "intake": intake}, None


def parse_measurements_workbook(data):
    try:
        wb = load_workbook(filename=io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ExcelImportError("Datei ist keine gueltige Excel-Datei (.xlsx).") from exc
    try:
        if SHEET_MESSWERTE in wb.sheetnames:
            ws = wb[SHEET_MESSWERTE]
        else:
            ws = wb.worksheets[0]
        rows = ws.iter_rows(values_only=True)
        try:
            header = next(rows)
        except StopIteration:
            raise ExcelImportError("Arbeitsblatt ist leer.")
        columns = {}
        for idx, name in enumerate(header or []):
            if isinstance(name, str) and name.strip().lower() in KNOWN_HEADERS:
                columns[name.strip().lower()] = idx
        if "sys" not in columns or "dia" not in columns:
            raise ExcelImportError(
                "Kopfzeile muss mindestens die Spalten 'sys' und 'dia' enthalten."
            )
        actions = []
        errors = []
        for row_number, row in enumerate(rows, start=2):
            values = {
                name: (row[idx] if idx < len(row) else None)
                for name, idx in columns.items()
            }
            if all(_is_empty(value) for value in values.values()):
                continue
            action, err = _parse_row(row_number, values)
            if err:
                errors.append({"row": row_number, "error": err})
            else:
                actions.append(action)
        return actions, errors
    finally:
        wb.close()
