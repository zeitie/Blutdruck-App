"""PDF-Bericht (Protokoll) fuer die Blutdruck-App.

Reines Python via fpdf2 - keine Systembibliotheken, keine externen Dienste.
Die Kerndokument-Schrift Helvetica deckt latin-1 ab; nicht darstellbare
Zeichen werden ersetzt (siehe ``_txt``).
"""

import math
from datetime import datetime, timedelta

from fpdf import FPDF

from .analysis import stufen_breakdown
from .warnstufen import stufe_fuer

PARTS = ("stats", "values", "chart")

DB_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

COLOR_TEXT = (32, 33, 36)
COLOR_MUTED = (110, 115, 122)
COLOR_LINE = (205, 208, 212)
COLOR_HEAD = (232, 236, 242)
COLOR_SYS = (198, 40, 40)
COLOR_DIA = (25, 78, 176)
COLOR_PULS = (30, 122, 69)
COLOR_GRID = (232, 234, 238)

# PoC-Hinweis - steht auf jeder Seite in der Fusszeile
POC_HINWEIS = (
    "Proof of Concept - keine Sicherheitsmassnahmen, kein Penetrationstest - "
    "Nutzung auf eigene Gefahr"
)

CONFLICT_LABELS = {"conflict": "Konflikt", "duplicate": "doppelt"}
CONFLICT_FILLS = {"conflict": (255, 244, 222), "duplicate": (243, 244, 246)}

REPLACEMENTS = {
    "\u2013": "-",
    "\u2014": "-",
    "\u201e": '"',
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
    "\u2026": "...",
    "\u00a0": " ",
    "\u2192": "->",
}


def _txt(value, maxlen=None):
    if value is None:
        text = ""
    else:
        text = str(value)
    for source, target in REPLACEMENTS.items():
        text = text.replace(source, target)
    text = " ".join(text.split())
    text = text.encode("latin-1", "replace").decode("latin-1")
    if maxlen and len(text) > maxlen:
        text = text[: maxlen - 3].rstrip() + "..."
    return text


def _num(value, digits=0):
    if value is None:
        return "-"
    if digits == 0:
        return str(int(round(value)))
    return f"{value:.{digits}f}".replace(".", ",")


def _parse_db_time(value):
    return datetime.strptime(value, DB_TIME_FORMAT)


def _fmt_date(value):
    return _parse_db_time(value).strftime("%d.%m.%Y")


def _fmt_time(value):
    return _parse_db_time(value).strftime("%H:%M")


def _fmt_dt(dt):
    return dt.strftime("%d.%m.%Y %H:%M")


class ReportPDF(FPDF):
    """A4-Hochformat mit Fusszeile und Seitenzahl."""

    def footer(self):
        # PoC-Hinweis auf jeder Seite: keine Sicherheitsmassnahmen, kein Pen-Test
        self.set_y(-18)
        self.set_font("Helvetica", "I", 7)
        self.set_text_color(*COLOR_MUTED)
        self.cell(0, 4, _txt(POC_HINWEIS), align="C")
        self.set_y(-14)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(*COLOR_MUTED)
        self.cell(
            0,
            6,
            _txt(f"Blutdruck-Protokoll - Seite {self.page_no()}/{{nb}}"),
            align="C",
        )
        self.set_text_color(*COLOR_TEXT)


def _table_header(pdf, headers, widths, aligns):
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(*COLOR_HEAD)
    pdf.set_draw_color(*COLOR_LINE)
    for header, width, align in zip(headers, widths, aligns):
        pdf.cell(width, 7, _txt(header), border="B", align=align, fill=True)
    pdf.ln(7)
    pdf.set_font("Helvetica", "", 9)


def _table_row(pdf, cells, widths, aligns, *, bold=False, fill=False, fill_color=None):
    pdf.set_font("Helvetica", "B" if bold else "", 9)
    pdf.set_draw_color(*COLOR_LINE)
    if fill_color is not None:
        pdf.set_fill_color(*fill_color)
        fill = True
    elif fill:
        pdf.set_fill_color(246, 247, 249)
    for cell, width, align in zip(cells, widths, aligns):
        pdf.cell(width, 6.5, _txt(cell), border="B", align=align, fill=fill)
    pdf.ln(6.5)
    pdf.set_font("Helvetica", "", 9)


def _ensure_space(pdf, needed, headers, widths, aligns):
    if pdf.get_y() + needed > pdf.h - 20:
        pdf.add_page()
        _table_header(pdf, headers, widths, aligns)


def _reserve(pdf, needed):
    """Neue Seite, wenn fuer einen ganzen Abschnitt zu wenig Platz bleibt."""
    if pdf.get_y() + needed > pdf.h - 20:
        pdf.add_page()


def _section_title(pdf, title, note=None):
    if pdf.get_y() > pdf.h - 40:
        pdf.add_page()
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(*COLOR_TEXT)
    pdf.cell(0, 7, _txt(title), new_x="LMARGIN", new_y="NEXT")
    if note:
        pdf.set_font("Helvetica", "I", 8)
        pdf.set_text_color(*COLOR_MUTED)
        pdf.cell(0, 4, _txt(note), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(*COLOR_TEXT)
    pdf.ln(1)


def _draw_overview(pdf, rows):
    _reserve(pdf, 45)
    _section_title(pdf, "Kennzahlen im Zeitraum", "Alle gueltigen Messungen (mmHg, Puls in 1/min)")
    headers = ("Kennzahl", "Minimum", "Maximum", "Durchschnitt", "Messungen")
    widths = (46, 30, 30, 40, 34)
    aligns = ("L", "R", "R", "R", "R")
    _table_header(pdf, headers, widths, aligns)

    for label, column in (
        ("Systolisch", "sys"),
        ("Diastolisch", "dia"),
        ("Puls", "puls"),
    ):
        values = [row[column] for row in rows if row[column] is not None]
        if values:
            cells = (
                label,
                _num(min(values)),
                _num(max(values)),
                _num(sum(values) / len(values), 1),
                str(len(values)),
            )
        else:
            cells = (label, "-", "-", "-", "0")
        _table_row(pdf, cells, widths, aligns)

    stufe = None
    sys_values = [row["sys"] for row in rows if row["sys"] is not None]
    dia_values = [row["dia"] for row in rows if row["dia"] is not None]
    if sys_values and dia_values:
        stufe = stufe_fuer(
            round(sum(sys_values) / len(sys_values)),
            round(sum(dia_values) / len(dia_values)),
        )
    if stufe:
        pdf.ln(2)
        pdf.set_font("Helvetica", "", 9)
        grenze = ""
        if stufe["sys"] is not None and stufe["dia"] is not None:
            grenze = f" (ab {stufe['sys']}/{stufe['dia']} mmHg)"
        pdf.cell(
            0,
            6,
            _txt(f"Bereich nach Durchschnitt: {stufe['label']}{grenze}"),
            new_x="LMARGIN",
            new_y="NEXT",
        )


def _draw_stufen(pdf, rows):
    _reserve(pdf, 60)
    _section_title(
        pdf,
        "Statistik nach Blutdruckbereichen",
        "Zuordnung je Messung nach dem hoeheren der beiden Werte; "
        "Spalten Systolisch/Diastolisch in mmHg",
    )
    headers = (
        "Bereich",
        "n",
        "Sys Min",
        "Sys Ø",
        "Sys Max",
        "Dia Min",
        "Dia Ø",
        "Dia Max",
        "Puls Ø",
    )
    widths = (40, 12, 19, 19, 19, 19, 19, 19, 14)
    aligns = ("L", "R", "R", "R", "R", "R", "R", "R", "R")
    _table_header(pdf, headers, widths, aligns)

    for entry in reversed(stufen_breakdown(rows)):
        sys_agg = entry["sys"]
        dia_agg = entry["dia"]
        puls_agg = entry["puls"]
        if not entry["count"]:
            cells = (
                entry["label"],
                "0",
                "-",
                "-",
                "-",
                "-",
                "-",
                "-",
                "-",
            )
        else:
            cells = (
                entry["label"],
                str(entry["count"]),
                _num(sys_agg["min"]),
                _num(sys_agg["mean"], 1),
                _num(sys_agg["max"]),
                _num(dia_agg["min"]),
                _num(dia_agg["mean"], 1),
                _num(dia_agg["max"]),
                _num(puls_agg["mean"], 1),
            )
        _table_row(pdf, cells, widths, aligns, fill=False)


def _mean(values):
    return sum(values) / len(values) if values else None


def _day_boundaries(moment_min, moment_max):
    """Alle Tagesgrenzen (00:00) zwischen zwei Zeitpunkten."""
    day = moment_min.replace(hour=0, minute=0, second=0, microsecond=0)
    if day < moment_min:
        day = day + timedelta(days=1)
    days = []
    while day <= moment_max:
        days.append(day)
        day = day + timedelta(days=1)
    return days


def _series_mean(points, key):
    return _mean([row[key] for row in points if row[key] is not None])


def _draw_series_chart(pdf, rows, series, unit, height):
    keys = [entry[0] for entry in series]
    points = [row for row in rows if all(row[key] is not None for key in keys)]
    if not points:
        pdf.set_font("Helvetica", "I", 9)
        pdf.cell(
            0,
            6,
            _txt("Keine Messwerte im gewaehlten Zeitraum."),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        return

    x_left = pdf.l_margin
    plot_left = x_left + 13
    plot_right = pdf.w - pdf.r_margin - 2
    plot_top = pdf.get_y() + 2
    plot_bottom = plot_top + height - 12
    plot_width = plot_right - plot_left
    plot_height = plot_bottom - plot_top

    values = [row[key] for row in points for key in keys]
    low = int(math.floor((min(values) - 5) / 10.0) * 10)
    high = int(math.ceil((max(values) + 5) / 10.0) * 10)
    if high - low < 40:
        high = low + 40
    step = 20 if high - low <= 120 else 40

    times = [_parse_db_time(row["zeitpunkt"]) for row in points]
    t_min, t_max = min(times), max(times)
    span = (t_max - t_min).total_seconds()

    def _x(moment):
        if span <= 0:
            return plot_left + plot_width / 2.0
        return plot_left + (moment - t_min).total_seconds() / span * plot_width

    def _y(value):
        return plot_bottom - (value - low) / float(high - low) * plot_height

    pdf.set_draw_color(*COLOR_LINE)
    pdf.set_line_width(0.15)
    pdf.rect(plot_left, plot_top, plot_width, plot_height)

    # Tagesgrenzen als sehr duenne senkrechte Linien
    pdf.set_draw_color(*COLOR_GRID)
    pdf.set_line_width(0.1)
    for day in _day_boundaries(t_min, t_max):
        pdf.line(_x(day), plot_top, _x(day), plot_bottom)

    value = low
    while value <= high:
        y = _y(value)
        pdf.set_draw_color(*COLOR_LINE)
        pdf.set_line_width(0.15)
        pdf.line(plot_left, y, plot_right, y)
        pdf.set_font("Helvetica", "", 7)
        pdf.set_text_color(*COLOR_MUTED)
        pdf.set_xy(x_left, y - 2)
        pdf.cell(11, 4, _num(value), align="R")
        value += step

    pdf.set_font("Helvetica", "", 7)
    pdf.set_text_color(*COLOR_MUTED)
    pdf.set_xy(plot_right - 14, plot_top + 1)
    pdf.cell(13, 4, _txt(unit), align="R")

    # Durchschnittslinien (gestrichelt)
    for key, _label, color in series:
        mean = _series_mean(points, key)
        if mean is None:
            continue
        pdf.set_draw_color(*color)
        pdf.set_line_width(0.4)
        pdf.set_dash_pattern(dash=2.5, gap=1.8)
        pdf.line(plot_left, _y(mean), plot_right, _y(mean))
        pdf.set_dash_pattern()

    pdf.set_line_width(0.4)
    for key, _label, color in series:
        pdf.set_draw_color(*color)
        previous = None
        for row, moment in zip(points, times):
            current = (_x(moment), _y(row[key]))
            if previous is not None:
                pdf.line(previous[0], previous[1], current[0], current[1])
            previous = current
        if len(points) == 1:
            pdf.set_fill_color(*color)
            pdf.ellipse(previous[0] - 1, previous[1] - 1, 2, 2, "F")

    pdf.set_text_color(*COLOR_MUTED)
    pdf.set_font("Helvetica", "", 7)
    if span > 0:
        labels = [
            (t_min, plot_left),
            (t_min + (t_max - t_min) / 2, plot_left + plot_width / 2),
            (t_max, plot_right),
        ]
    else:
        labels = [(t_min, plot_left + plot_width / 2)]
    for moment, center in labels:
        pdf.set_xy(center - 14, plot_bottom + 2)
        pdf.cell(28, 4, _txt(moment.strftime("%d.%m.%Y")), align="C")

    pdf.set_text_color(*COLOR_TEXT)
    pdf.set_font("Helvetica", "", 7)
    legend_y = plot_bottom + 8
    offset = 0.0
    for key, label, color in series:
        mean = _series_mean(points, key)
        text = label if mean is None else f"{label} Ø {_num(mean, 1)}"
        width_needed = pdf.get_string_width(_txt(text)) + 20
        pdf.set_draw_color(*color)
        pdf.set_line_width(0.6)
        pdf.line(plot_left + offset, legend_y + 2, plot_left + offset + 8, legend_y + 2)
        pdf.set_xy(plot_left + offset + 10, legend_y)
        pdf.cell(width_needed, 4, _txt(text))
        offset += width_needed

    pdf.set_draw_color(*COLOR_LINE)
    pdf.set_line_width(0.2)
    pdf.set_y(plot_bottom + 14)


def _draw_chart(pdf, rows):
    _reserve(pdf, 90)
    _section_title(
        pdf,
        "Verlauf im Zeitraum",
        "Systolisch (rot) und diastolisch (blau) in mmHg; gestrichelt = Durchschnitt, "
        "duenne Linien = Tagesgrenzen (00:00 UTC)",
    )
    _draw_series_chart(
        pdf,
        rows,
        (("sys", "Systolisch", COLOR_SYS), ("dia", "Diastolisch", COLOR_DIA)),
        "mmHg",
        64,
    )

    if any(row["puls"] is not None for row in rows):
        _reserve(pdf, 78)
        _section_title(
            pdf,
            "Pulsverlauf",
            "Puls in 1/min; gestrichelt = Durchschnitt, duenne Linien = Tagesgrenzen",
        )
        _draw_series_chart(pdf, rows, (("puls", "Puls", COLOR_PULS),), "1/min", 56)


def _draw_values(pdf, rows, conflict_flags=None):
    _reserve(pdf, 40)
    _section_title(
        pdf,
        "Einzelwerte",
        "Neueste Messung zuerst - farbig hinterlegt: gleicher Zeitpunkt wie eine "
        "andere Messung (Konflikt oder doppelter Eintrag)",
    )
    headers = (
        "Datum",
        "Zeit",
        "Sys",
        "Dia",
        "Puls",
        "Bereich",
        "Beschwerden",
        "Hinweis",
    )
    widths = (22, 14, 12, 12, 13, 38, 44, 25)
    aligns = ("L", "L", "R", "R", "R", "L", "L", "L")
    _table_header(pdf, headers, widths, aligns)

    flags = conflict_flags or {}
    for row in reversed(rows):
        _ensure_space(pdf, 8, headers, widths, aligns)
        stufe = stufe_fuer(row["sys"], row["dia"])
        flag = flags.get(row["id"])
        cells = (
            _fmt_date(row["zeitpunkt"]),
            _fmt_time(row["zeitpunkt"]),
            _num(row["sys"]),
            _num(row["dia"]),
            _num(row["puls"]),
            stufe["label"],
            _txt(row["beschwerden"], 34),
            CONFLICT_LABELS.get(flag, ""),
        )
        _table_row(
            pdf,
            cells,
            widths,
            aligns,
            fill_color=CONFLICT_FILLS.get(flag),
        )


def build_report(
    person, rows, from_dt, to_dt, parts=PARTS, compress=True, conflict_flags=None
):
    """Erzeugt das PDF und liefert die Bytes zurueck."""
    parts = [part for part in PARTS if part in parts]

    pdf = ReportPDF(orientation="P", unit="mm", format="A4")
    pdf.compress = compress
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.alias_nb_pages()
    pdf.set_title(_txt(f"Blutdruck-Protokoll {person['vorname']} {person['nachname']}"))
    pdf.set_author(_txt("Blutdruck-App"))
    pdf.add_page()

    name = f"{person['vorname']} {person['nachname']}".strip()
    pdf.set_font("Helvetica", "B", 18)
    pdf.set_text_color(*COLOR_TEXT)
    pdf.cell(0, 10, _txt("Blutdruck-Protokoll"), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 6, _txt(f"Person: {name}"), new_x="LMARGIN", new_y="NEXT")
    if person["geburtsjahr"]:
        pdf.cell(
            0,
            6,
            _txt(f"Geburtsjahr: {person['geburtsjahr']}"),
            new_x="LMARGIN",
            new_y="NEXT",
        )
    pdf.cell(
        0,
        6,
        _txt(f"Zeitraum: {_fmt_dt(from_dt)} bis {_fmt_dt(to_dt)} (UTC)"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.cell(
        0,
        6,
        _txt(f"Messungen im Zeitraum: {len(rows)}"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    if person["hausarzt_name"]:
        pdf.cell(
            0,
            6,
            _txt(f"Hausarzt: {person['hausarzt_name']}"),
            new_x="LMARGIN",
            new_y="NEXT",
        )

    pdf.set_draw_color(*COLOR_LINE)
    pdf.line(pdf.l_margin, pdf.get_y() + 3, pdf.w - pdf.r_margin, pdf.get_y() + 3)
    pdf.ln(8)

    if not rows:
        pdf.set_font("Helvetica", "I", 10)
        pdf.multi_cell(
            0,
            6,
            _txt("Im gewaehlten Zeitraum sind keine gueltigen Messungen vorhanden."),
        )
        return bytes(pdf.output())

    if "stats" in parts:
        _draw_overview(pdf, rows)
        _draw_stufen(pdf, rows)
    if "chart" in parts:
        _draw_chart(pdf, rows)
    if "values" in parts:
        _draw_values(pdf, rows, conflict_flags)

    return bytes(pdf.output())
