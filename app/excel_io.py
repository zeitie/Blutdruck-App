import io
from datetime import datetime, timezone

from openpyxl import Workbook, load_workbook

from .api import FUTURE_TOLERANCE, _iso_z, _parse_iso, _to_db_time, _utcnow

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SHEET_MESSWERTE = "Messwerte"
TEMPLATE_FILENAME = "blutdruck-vorlage.xlsx"

HEADERS = (
    "zeitpunkt",
    "sys",
    "dia",
    "puls",
    "beschwerden",
    "medikament",
    "anzahl",
    "typ",
    "aktiv",
)

ANLEITUNG = [
    ["Blutdruck-App - Excel-Vorlage fuer die Messwert-Erfassung"],
    [""],
    ["Arbeitsblatt 'Messwerte', eine Zeile pro Messung:"],
    ["  zeitpunkt    Messzeitpunkt als ISO-8601-Text, z.B. 2026-11-20T08:30:00+01:00 oder 2026-11-20 08:30 (UTC)."],
    ["               Leer lassen = Zeitpunkt des Imports. Darf hoechstens 5 Minuten in der Zukunft liegen."],
    ["               Excel-Datumszellen werden als UTC interpretiert."],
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
    [""],
    ["Die Beispielzeilen in diesem Arbeitsblatt vor dem Import bitte loeschen."],
    [""],
    ["Export-Dateien der App verwenden dasselbe Format und koennen wieder importiert werden."],
]

EXAMPLE_ROWS = [
    ["2026-11-20T08:30:00+01:00", 128, 82, 64, "leichtes Flimmern", "Ramipril 5 mg", 1, "Tablette", 1],
    [None, None, None, None, None, "Metoprolol 47,5 mg", 0.5, "Tablette", None],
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


def build_template_bytes():
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_MESSWERTE
    ws.append(list(HEADERS))
    for row in EXAMPLE_ROWS:
        ws.append(row)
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
        ws.append(
            [
                _iso_z(row["zeitpunkt"]),
                row["sys"],
                row["dia"],
                row["puls"],
                row["beschwerden"],
                None,
                None,
                None,
                row["aktiv"],
            ]
        )
        for intake in intakes_by_measurement.get(row["id"], []):
            ws.append(
                [
                    None,
                    None,
                    None,
                    None,
                    None,
                    intake["medikament"],
                    intake["anzahl"],
                    intake["typ"],
                    None,
                ]
            )
    info = wb.create_sheet("Info")
    info.append(["Person", f"{person['vorname']} {person['nachname']}"])
    info.append(["Erstellt am (UTC)", _iso_z(_utcnow().strftime("%Y-%m-%d %H:%M:%S"))])
    info.append(["Anzahl Messwerte", len(measurement_rows)])
    return _to_bytes(wb)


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


def _parse_cell_time(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    if isinstance(value, str):
        return _parse_iso(value)
    raise ValueError("zeitpunkt muss ein ISO-8601-Text oder ein Datum sein.")


def _parse_aktiv(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return 1
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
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


def _parse_row(row_number, values):
    sys_raw = values.get("sys")
    dia_raw = values.get("dia")
    medikament = _as_text(values.get("medikament"))
    has_sys = sys_raw is not None and not (isinstance(sys_raw, str) and not sys_raw.strip())
    has_dia = dia_raw is not None and not (isinstance(dia_raw, str) and not dia_raw.strip())

    intake = None
    if medikament or values.get("anzahl") is not None or values.get("typ") is not None:
        anzahl_raw = values.get("anzahl")
        anzahl = None
        if anzahl_raw is not None and not (
            isinstance(anzahl_raw, str) and not anzahl_raw.strip()
        ):
            if (
                isinstance(anzahl_raw, bool)
                or not isinstance(anzahl_raw, (int, float))
            ):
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
    puls = _as_int(values.get("puls")) if values.get("puls") is not None else None
    if values.get("puls") is not None and puls is None:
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

    zeitpunkt = values.get("zeitpunkt")
    try:
        parsed = _parse_cell_time(zeitpunkt)
    except ValueError:
        return None, "zeitpunkt muss ein ISO-8601-Datum sein."
    if parsed is not None:
        if parsed > datetime.now(timezone.utc) + FUTURE_TOLERANCE:
            return None, "zeitpunkt darf nicht in der Zukunft liegen."
        cleaned["zeitpunkt"] = _to_db_time(parsed)

    aktiv = _parse_aktiv(values.get("aktiv"))
    if aktiv is None:
        return None, "aktiv muss 0 oder 1 sein."
    cleaned["aktiv"] = aktiv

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
            if isinstance(name, str) and name.strip().lower() in HEADERS:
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
            if all(
                value is None or (isinstance(value, str) and not value.strip())
                for value in values.values()
            ):
                continue
            action, err = _parse_row(row_number, values)
            if err:
                errors.append({"row": row_number, "error": err})
            else:
                actions.append(action)
        return actions, errors
    finally:
        wb.close()
