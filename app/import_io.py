"""Import von Messwerten aus Excel (.xlsx) oder CSV.

Gemeinsame Pipeline: Datei -> Zeilen (Werte-Dict) -> ``build_actions`` aus
``excel_io`` -> Aktionen (Messwert/Einnahme). Nur das Einlesen unterscheidet
sich zwischen xlsx und csv.
"""

import csv
import io
import zipfile
from collections import Counter

from .excel_io import (
    KNOWN_HEADERS,
    ExcelImportError,
    build_actions,
    parse_measurements_workbook,
)

CSV_EXTENSIONS = (".csv", ".txt", ".tsv")
XLSX_EXTENSIONS = (".xlsx", ".xlsm")

# Kandidaten in Pruefreihenfolge (Haeufigkeit entscheidet, Gleichstand: diese Reihenfolge)
SEPARATOR_CANDIDATES = (";", "\t", "|", ",")
ENCODINGS = ("utf-8-sig", "utf-8", "cp1252")
HEADER_ALIASES = {
    "datum": ("datum", "date"),
    "zeit": ("zeit", "time", "uhrzeit"),
}


class ImportFormatError(ExcelImportError):
    """Datei/Format/Trenner konnte nicht bestimmt werden (400)."""


def detect_kind(filename, data):
    """Dateityp anhand Endung und Inhalt (xlsx = ZIP-Signatur 'PK')."""
    name = (filename or "").lower()
    if data[:2] == b"PK":
        return "xlsx"
    if name.endswith(CSV_EXTENSIONS):
        return "csv"
    if name.endswith(XLSX_EXTENSIONS):
        return "xlsx"
    # Inhalt entscheidet: Textdateien mit Trennzeichen sind CSV
    try:
        data[:4000].decode("utf-8-sig")
    except UnicodeDecodeError:
        return "xlsx"
    return "csv"


def _decode(data, encoding=None):
    if encoding:
        try:
            return data.decode(encoding), encoding
        except (LookupError, UnicodeDecodeError) as exc:
            raise ImportFormatError(f"Datei ist nicht als {encoding} lesbar.") from exc
    for candidate in ENCODINGS:
        try:
            return data.decode(candidate), candidate
        except UnicodeDecodeError:
            continue
    raise ImportFormatError("Datei ist weder UTF-8 noch Windows-1252 lesbar.")


def _count_outside_quotes(line, separator):
    if separator not in line:
        return 0
    count = 0
    in_quotes = False
    for char in line:
        if char == '"':
            in_quotes = not in_quotes
        elif char == separator and not in_quotes:
            count += 1
    return count


def detect_separator(text):
    """Trenner bestimmen: haeufigster Kandidat mit gleichbleibender Anzahl."""
    lines = [line for line in text.splitlines() if line.strip()][:20]
    if not lines:
        raise ImportFormatError("Datei ist leer.")
    # Haeufigster Wert gewinnt: Kopfzeile und Datenzeilen duerfen sich in der
    # Spaltenzahl unterscheiden (z. B. fehlende abschliessende Trennzeichen).
    best = None
    for index, candidate in enumerate(SEPARATOR_CANDIDATES):
        counts = Counter(_count_outside_quotes(line, candidate) for line in lines)
        count, frequency = max(counts.items(), key=lambda item: (item[1], item[0]))
        if count < 1 or frequency / len(lines) < 0.5:
            continue
        score = (frequency, count, -index)
        if best is None or score > best[0]:
            best = (score, candidate)
    if best is None:
        raise ImportFormatError(
            "Trennzeichen nicht erkannt - bitte manuell angeben "
            "(z. B. ',', ';', Tab oder '|')."
        )
    return best[1]


def _normalize_header(name):
    text = (name or "").strip().lower().lstrip("\ufeff")
    for canonical, aliases in HEADER_ALIASES.items():
        if text in aliases:
            return canonical
    return text


def _number_hint(raw, decimal_comma):
    text = (raw or "").strip()
    if not text:
        return None
    if decimal_comma and "," in text and "." not in text:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def looks_like_export(kind, data, header_names=None):
    """Heuristik: stammt die Datei aus einem Export dieser App?

    Exporte enthalten die Zusatzspalte ``hinweis`` (Konflikt-Markierung).
    """
    if kind == "csv":
        return any(_normalize_header(name) == "hinweis" for name in (header_names or []))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for name in archive.namelist():
                if name.endswith(".xml") and b"hinweis" in archive.read(name):
                    return True
    except (zipfile.BadZipFile, KeyError):
        return False
    return False


def _resolve_columns(header, override):
    """Spaltenzuordnung manuell: Ziel -> Kopfzeilenname (oder 1-basierter Index)."""
    columns = {}
    normalized = [_normalize_header(name) for name in header]
    for target, source in override.items():
        if target not in KNOWN_HEADERS:
            raise ImportFormatError(f"Unbekannte Zielspalte: {target}")
        if isinstance(source, int) or (isinstance(source, str) and source.strip().isdigit()):
            index = int(source) - 1
        else:
            key = _normalize_header(str(source))
            if key not in normalized:
                raise ImportFormatError(
                    f"Spalte '{source}' kommt in der Kopfzeile nicht vor."
                )
            index = normalized.index(key)
        if not 0 <= index < len(header):
            raise ImportFormatError(f"Spaltennummer fuer '{target}' liegt ausserhalb.")
        columns[target] = index
    return columns


def _header_names(text, separator):
    try:
        return next(csv.reader(io.StringIO(text), delimiter=separator, quotechar='"'))
    except StopIteration:
        return []


def parse_csv_rows(text, separator=";", decimal_comma=False, override=None):
    """CSV-Text -> (Zeilen als Werte-Dicts, Kopfzeilen-Mapping)."""
    reader = csv.reader(io.StringIO(text), delimiter=separator, quotechar='"')
    try:
        header = next(reader)
    except StopIteration as exc:
        raise ImportFormatError("Datei ist leer.") from exc
    if override:
        columns = _resolve_columns(header, override)
    else:
        columns = {}
        for index, name in enumerate(header):
            canonical = _normalize_header(name)
            if canonical in KNOWN_HEADERS and canonical not in columns:
                columns[canonical] = index
    if "sys" not in columns or "dia" not in columns:
        raise ImportFormatError(
            "Kopfzeile muss mindestens die Spalten 'sys' und 'dia' enthalten "
            "(Format wie die Excel-Vorlage)."
        )

    numbered = []
    for row_number, row in enumerate(reader, start=2):
        values = {}
        for name, index in columns.items():
            raw = row[index].strip() if index < len(row) else ""
            if name in ("anzahl",) and raw:
                number = _number_hint(raw, decimal_comma)
                values[name] = number if number is not None else raw
            else:
                values[name] = raw or None
        numbered.append((row_number, values))
    return numbered, columns


def _parse_xlsx(data):
    try:
        actions, errors = parse_measurements_workbook(data)
    except ExcelImportError as exc:
        raise ImportFormatError(str(exc)) from exc
    return actions, errors, {
        "format": "xlsx",
        "export_file": looks_like_export("xlsx", data),
    }


def _parse_csv(data, separator, encoding, override=None):
    text, used_encoding = _decode(data, encoding)
    if separator == "auto" or separator is None:
        separator = detect_separator(text)
    if separator == "\\t":
        separator = "\t"
    if len(separator) != 1:
        raise ImportFormatError("Trennzeichen muss ein einzelnes Zeichen sein.")
    # Dezimalkomma nur zulaessig, wenn der Trenner nicht selbst ',' ist
    decimal_comma = separator != ","
    numbered, columns = parse_csv_rows(text, separator, decimal_comma, override)
    actions, errors = build_actions(numbered)
    return actions, errors, {
        "format": "csv",
        "separator": separator,
        "encoding": used_encoding,
        "decimal_comma": decimal_comma,
        "columns": sorted(columns),
        "export_file": looks_like_export("csv", data, _header_names(text, separator)),
    }


def parse_import(data, filename=None, separator=None, encoding=None, columns=None):
    """Datei einlesen und in Aktionen wandeln.

    Rueckgabe: ``(actions, errors, meta)``. ``meta`` beschreibt das erkannte
    Format, damit die Oberflaeche es anzeigen kann. ``columns`` erlaubt eine
    manuelle Spaltenzuordnung (``{"sys": "Systole", "dia": 3}``).
    """
    kind = detect_kind(filename, data)
    if kind == "xlsx":
        return _parse_xlsx(data)
    return _parse_csv(data, separator, encoding, columns)
