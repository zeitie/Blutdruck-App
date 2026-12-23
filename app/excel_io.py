import io
from datetime import date, datetime, time, timezone

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from .analysis import kennzahlen, stufen_breakdown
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
SHEET_STATISTIK = "Statistik"
EXPORT_PARTS = ("values", "stats")
CONFLICT_FILLS = {"conflict": "FFF4DE", "duplicate": "F3F4F6"}
CONFLICT_LABELS = {"conflict": "Konflikt", "duplicate": "doppelt"}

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
# Export haengt eine Spalte an, die beim Import ignoriert wird
EXPORT_HEADERS = HEADERS + ("hinweis",)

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


def _fill_measurements_sheet(ws, measurement_rows, intake_rows, conflict_flags=None):
    """Blatt 'Messwerte' fuellen.

    Mit ``conflict_flags`` (Dict id -> "conflict"/"duplicate") bekommen die Zeilen
    eine farbige Hinterlegung und eine zusaetzliche Spalte ``hinweis``.
    """
    has_hint = conflict_flags is not None
    ws.append(list(EXPORT_HEADERS if has_hint else HEADERS))
    fill = None
    intakes_by_measurement = {}
    for row in intake_rows:
        intakes_by_measurement.setdefault(row["measurement_id"], []).append(row)
    for row in measurement_rows:
        dt = datetime.strptime(row["zeitpunkt"], DB_TIME_FORMAT)
        flag = (conflict_flags or {}).get(row["id"])
        extra = [CONFLICT_LABELS.get(flag)] if has_hint else []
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
                *extra,
            ]
        )
        _set_datetime_formats(ws, ws.max_row)
        if flag:
            fill = PatternFill(
                start_color=CONFLICT_FILLS[flag],
                end_color=CONFLICT_FILLS[flag],
                fill_type="solid",
            )
            for cell in ws[ws.max_row]:
                cell.fill = fill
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


def _add_info_sheet(wb, person, measurement_rows):
    info = wb.create_sheet("Info")
    info.append(["Person", f"{person['vorname']} {person['nachname']}"])
    info.append(["Erstellt am (UTC)", _iso_z(_utcnow().strftime("%Y-%m-%d %H:%M:%S"))])
    info.append(["Anzahl Messwerte", len(measurement_rows)])
    return info


def _add_statistik_sheet(wb, person, stats_rows, period_label):
    """Zweites Arbeitsblatt: Kennzahlen, Bereiche mit Anteil und Zeile 'Gesamt'."""
    ws = wb.create_sheet(SHEET_STATISTIK)
    bold = Font(bold=True)

    for cell in ("A1",):
        ws[cell].font = Font(bold=True, size=14)
    ws["A1"] = "Statistik - Blutdruck"
    ws["A2"] = "Person"
    ws["B2"] = f"{person['vorname']} {person['nachname']}".strip()
    if person["geburtsjahr"]:
        ws["A3"] = "Geburtsjahr"
        ws["B3"] = person["geburtsjahr"]
        next_row = 4
    else:
        next_row = 3
    ws.cell(next_row, 1, "Zeitraum")
    ws.cell(next_row, 2, period_label)
    ws.cell(next_row + 1, 1, "Messungen im Zeitraum")
    ws.cell(next_row + 1, 2, len(stats_rows))
    ws.cell(next_row + 2, 1, "Erstellt am (UTC)")
    ws.cell(next_row + 2, 2, _iso_z(_utcnow().strftime("%Y-%m-%d %H:%M:%S")))

    uebersicht = kennzahlen(stats_rows)
    row = next_row + 4
    ws.cell(row, 1, "Kennzahlen").font = bold
    row += 1
    for column, title in enumerate(
        ("Kennzahl", "Minimum", "Maximum", "Durchschnitt", "Messungen"), start=1
    ):
        ws.cell(row, column, title).font = bold
    for label, key, digits in (
        ("Systolisch", "sys", 1),
        ("Diastolisch", "dia", 1),
        ("Puls", "puls", 1),
    ):
        row += 1
        agg = uebersicht[key]
        ws.cell(row, 1, label)
        if agg["count"]:
            ws.cell(row, 2, agg["min"])
            ws.cell(row, 3, agg["max"])
            ws.cell(row, 4, agg["mean"]).number_format = "0.0" if digits else "0"
            ws.cell(row, 5, agg["count"])
        else:
            for column in range(2, 5):
                ws.cell(row, column, "-")
            ws.cell(row, 5, 0)

    row += 3
    ws.cell(row, 1, "Nach Blutdruckbereichen").font = bold
    row += 1
    headers = (
        "Bereich",
        "n",
        "Anteil %",
        "Sys Min",
        "Sys Ø",
        "Sys Max",
        "Dia Min",
        "Dia Ø",
        "Dia Max",
        "Puls Ø",
    )
    for column, title in enumerate(headers, start=1):
        ws.cell(row, column, title).font = bold

    # Anzeige von oben (sehr hoch) nach unten (sehr niedrig), danach die Summe
    for entry in reversed(stufen_breakdown(stats_rows)):
        row += 1
        ws.cell(row, 1, entry["label"])
        ws.cell(row, 2, entry["count"])
        ws.cell(row, 3, entry["share"]).number_format = "0.0"
        if entry["count"]:
            ws.cell(row, 4, entry["sys"]["min"])
            ws.cell(row, 5, entry["sys"]["mean"]).number_format = "0.0"
            ws.cell(row, 6, entry["sys"]["max"])
            ws.cell(row, 7, entry["dia"]["min"])
            ws.cell(row, 8, entry["dia"]["mean"]).number_format = "0.0"
            ws.cell(row, 9, entry["dia"]["max"])
            ws.cell(row, 10, entry["puls"]["mean"]).number_format = "0.0"
        else:
            for column in range(4, 11):
                ws.cell(row, column, "-")

    row += 1
    total = uebersicht
    ws.cell(row, 1, "Gesamt").font = bold
    ws.cell(row, 2, len(stats_rows)).font = bold
    ws.cell(row, 3, 100.0 if stats_rows else 0.0).number_format = "0.0"
    if total["sys"]["count"]:
        ws.cell(row, 4, total["sys"]["min"])
        ws.cell(row, 5, total["sys"]["mean"]).number_format = "0.0"
        ws.cell(row, 6, total["sys"]["max"])
        ws.cell(row, 7, total["dia"]["min"])
        ws.cell(row, 8, total["dia"]["mean"]).number_format = "0.0"
        ws.cell(row, 9, total["dia"]["max"])
        ws.cell(row, 10, total["puls"]["mean"]).number_format = "0.0"
    else:
        for column in range(4, 11):
            ws.cell(row, column, "-")

    ws.column_dimensions["A"].width = 24
    for column in "BCDEFGHIJ":
        ws.column_dimensions[column].width = 12
    return ws


def build_measurements_bytes(person, measurement_rows, intake_rows):
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_MESSWERTE
    _fill_measurements_sheet(ws, measurement_rows, intake_rows)
    _add_info_sheet(wb, person, measurement_rows)
    return _to_bytes(wb)


def build_export_bytes(
    person,
    measurement_rows,
    intake_rows,
    stats_rows,
    period_label,
    parts=EXPORT_PARTS,
    conflict_flags=None,
):
    """Export mit waehlbaren Blaettern: Einzelwerte und/oder Statistik."""
    parts = [part for part in EXPORT_PARTS if part in parts]
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_MESSWERTE
    if "values" in parts:
        _fill_measurements_sheet(ws, measurement_rows, intake_rows, conflict_flags)
        _add_info_sheet(wb, person, measurement_rows)
    else:
        wb.remove(ws)
    if "stats" in parts:
        _add_statistik_sheet(wb, person, stats_rows, period_label)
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
        text = value.strip()
        for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%d/%m/%Y"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        raise ValueError(
            "datum muss ein Datum oder Text im Format JJJJ-MM-TT oder TT.MM.JJJJ sein."
        )
    raise ValueError("datum muss ein Datum oder Text im Format JJJJ-MM-TT sein.")


def _parse_time_cell(value):
    if _is_empty(value):
        return None
    if isinstance(value, datetime):
        return value.time().replace(tzinfo=None)
    if isinstance(value, time):
        return value.replace(tzinfo=None)
    if isinstance(value, str):
        text = value.strip()
        try:
            return time.fromisoformat(text)
        except ValueError:
            pass
        for fmt in ("%H:%M", "%H.%M", "%H:%M:%S", "%H.%M:%S"):
            try:
                return datetime.strptime(text, fmt).time()
            except ValueError:
                continue
        raise ValueError("zeit muss eine Uhrzeit oder Text im Format SS:MM[:SS] sein.")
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
    # Einnahme nur bei gefuelltem Medikament: verirrte Werte in 'anzahl'/'typ'
    # (z. B. verrutschte Spalten in CSV) blockieren sonst den Messwert.
    if medikament:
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

    if not has_sys and not has_dia:
        if intake is not None:
            return {"row": row_number, "measurement": None, "intake": intake}, None
        if not _is_empty(values.get("anzahl")) or not _is_empty(values.get("typ")):
            return None, "medikament fehlt, obwohl anzahl/typ angegeben sind."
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
        return build_actions(
            (
                row_number,
                {
                    name: (row[idx] if idx < len(row) else None)
                    for name, idx in columns.items()
                },
            )
            for row_number, row in enumerate(rows, start=2)
        )
    finally:
        wb.close()


def build_actions(numbered_rows):
    """Wertet Zeilen (Zeilennummer, Werte-Dict) zu Aktionen aus.

    Gemeinsame Pipeline fuer Excel- und CSV-Import: liefert
    ``(actions, errors)``; jede Aktion ist
    ``{"row", "measurement": {...}|None, "intake": {...}|None}``.
    """
    actions = []
    errors = []
    for row_number, values in numbered_rows:
        if all(_is_empty(value) for value in values.values()):
            continue
        action, err = _parse_row(row_number, values)
        if err:
            errors.append({"row": row_number, "error": err})
        else:
            actions.append(action)
    return actions, errors
