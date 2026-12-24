# Plan: Datenaustausch (Excel/CSV) und Zeitraum-Schnellauswahl

**Status: umgesetzt am 20.12.2026** — Entscheidungen des Nutzers sind eingearbeitet,
die Spezifikation unten beschreibt das tatsächliche Verhalten (Referenz).

## Umgesetzt

| Punkt | Stand | Dateien |
|---|---|---|
| Excel-Export mit zwei Blättern (`Messwerte`, `Statistik`, dazu `Info`) | fertig | `app/excel_io.py`, `app/excel_api.py` |
| Statistik-Blatt: Kennzahlen, Bereichstabelle **von sehr hoch nach sehr niedrig**, Spalte `Anteil %`, Abschlusszeile `Gesamt` | fertig | `app/excel_io.py` |
| `Anteil`-Spalte auch in Web-Tabelle und PDF | fertig | `app/static/app.js`, `app/report_pdf.py` |
| CSV-Import (Trenner `;` Tab `\|` `,`, Dezimalkomma, UTF-8/BOM/cp1252, deutsche Datumsformate) | fertig | `app/import_io.py` |
| Import-Vorschau ohne Schreiben, inkl. Duplikat-/Konflikterkennung | fertig | `app/import_service.py`, `app/excel_api.py` |
| Manuelle Formateinstellung (Trenner, Kodierung, Spaltenzuordnung) | fertig | `app/import_io.py`, Import-Karte im UI |
| Import-Modi `keep` / `overwrite` (Konflikte legen immer zusätzlich an) | fertig | `app/import_service.py` |
| Import im Web-UI (Datei → Vorschau → Modus → Import) | fertig | `app/templates/index.html`, `app/static/app.js` |
| Schnellauswahl 7 Tage / 14 Tage / 4 Wochen / 3 Monate / 6 Monate / frei | fertig | `app/analysis.py` (`7d`, `14d`), Toolbar im UI |
| Tests | 84 pytest-Tests grün | `tests/test_export_stats.py`, `tests/test_import_csv.py`, `tests/test_analysis.py` |

## Entscheidungen (20.12.2026)

| Frage | Entscheidung | Umsetzung |
|---|---|---|
| Dezimalkomma in CSV | erlaubt, wenn der Trenner ≠ `,` ist | Auto-Erkennung setzt `decimal_comma` entsprechend; bei Trenner `,` gilt `.` als Dezimaltrenner |
| Excel-Export | eine Datei mit zwei Blättern | `parts=values,stats` (Default), `parts=values` = altes Verhalten |
| `Gesamt`-Zeile | n + Min/Ø/Max für Sys/Dia + Puls Ø, **direkt aus den Einzelwerten** | `kennzahlen(stats_rows)` in `app/analysis.py` |
| Spalte `Anteil %` | ja, in Excel, Web und PDF | `share` in `analysis/stufen_breakdown` |
| Duplikate | in der Vorschau markieren, Nutzer entscheidet | `duplicate_of` je Zeile, `mode=keep\|overwrite` |
| Konflikt (gleicher Zeitpunkt, andere Werte) | **zusätzlichen Datensatz anlegen**, farblich markieren, Nutzer löscht manuell | Status `conflict`, Zeile gelb im UI, Import legt immer neu an |
| `overwrite` und 24-h-Regel | Import-Updates dürfen die Regel umgehen | `_overwrite_measurement()` schreibt direkt, Zähler `updated` |
| Zuordnung | Import in die gerade verwendete Person | `POST /api/persons/<id>/measurements/import` |
| Person per Import anlegen | später (Parkplatz) | — |

## Endpunkte (Ist)

| Methode | Pfad | Beschreibung |
|---|---|---|
| GET | `/api/persons/<id>/measurements/export.xlsx?parts=values,stats&from=&to=&aktiv=&nv=` | Excel mit wählbaren Blättern |
| POST | `/api/persons/<id>/measurements/import/preview` (multipart `file`, optional `separator`, `encoding`, `columns`) | Trockenlauf: erkanntes Format, Zeilen mit Status, Zähler; schreibt nichts |
| POST | `/api/persons/<id>/measurements/import` (`file` + optional `mode=keep\|overwrite`, `separator`, `encoding`, `columns`) | schreibt; Antwort `{imported, updated, intakes, skipped, mode}` |
| GET | `/api/persons/<id>/analysis/…?period=7d\|14d\|1w\|4w\|3m\|6m\|9m\|12m` | Kurzzeiträume ergänzt |

## Verhalten im Detail

**Duplikat vs. Konflikt** (gegen die DB der Person, inaktive Messwerte eingeschlossen):
- `duplicate`: gleicher Zeitpunkt (Minute) **und** gleiche `sys`/`dia`
- `conflict`: gleicher Zeitpunkt (Minute), andere Werte
- `keep`: Duplikate werden übersprungen, Konflikte als neuer Datensatz angelegt
- `overwrite`: Duplikate aktualisieren den vorhandenen Messwert (Puls, Beschwerden,
  aktiv, nv; Einnahmen werden ersetzt), Konflikte legen weiterhin neu an

**Aufbau der Oberfläche (verbindliche Reihenfolge):** Kopf „Blutdruck-App“ →
Personendaten → Button „+ Neue Messung“ (modales `<dialog>`, klappt „Messwerte“ auf) →
Messwerte (ein-/ausklappbar, Standard eingeklappt) → Statistik (Kopfzeile mit
Zeitraum-Auswahl, dann Zusammenfassung → Bereichstabelle → Verlauf-Diagramme) →
Export → Import. Das Eingabeformular liegt im Dialog, nicht mehr in einer eigenen Karte.

**Messwerte-Aktionen (Icons):** Spalte „Aktionen“ enthält drei Icon-Buttons mit
Tooltip (`data-tip`, eigener Tooltip-Layer, damit nichts abgeschnitten wird):
Stift = bearbeiten, Papierkorb = löschen (beide nur innerhalb von 24 h; außerhalb
deaktiviert mit Frist im Tooltip), Schloss = **sperren/freigeben** — jederzeit möglich
(`PUT /api/measurements/<id>/lock` mit `{"nv": 1|0}`). Gesperrte Datensätze bleiben in
der Liste, werden ausgegraut (`tr.row-locked`) und mit Badge `gesperrt` markiert; sie
zählen in keiner Auswertung mit (`nv=0`-Filter in `analysis._measurements_in_range`).

**Duplikatprüfung bei der Eingabe:** Vor dem Speichern wird clientseitig geprüft, ob im
geladenen Zeitraum bereits eine Messung mit gleicher Minute und gleichen Werten existiert
→ Rückfrage, ob trotzdem ein zusätzlicher Datensatz angelegt werden soll. Nach dem
Speichern wird das Ergebnis gemeldet (identisch → Warnung, gleiche Minute mit anderen
Werten → Konflikt-Warnung), weil die Konfliktmarkierung serverseitig gruppenbezogen ist.

**Anzeige nach dem Import:** Zeilen mit identischem Zeitpunkt (Minute) werden überall
markiert — Grundlage ist `api.mark_conflicts()`:

| Ausgabe | Markierung |
|---|---|
| Messwertliste (Web) | gelbe Zeile, linker Balken, Badge `Konflikt`/`doppelt`, Zähler in der Kartenübersicht |
| PDF (Einzelwerte) | farbige Tabellenzeile + Spalte `Hinweis` |
| Excel (Blatt `Messwerte`) | farbige Zeile (`FFF4DE` bzw. `F3F4F6`) + Zusatzspalte `hinweis` (beim Import ignoriert) |

`conflict` = gleicher Zeitpunkt mit anderen Werten, `duplicate` = gleicher Zeitpunkt mit
gleichen Werten. Der Einzelabruf `/api/measurements/<id>` bleibt ohne das Feld.

**Keine Duplikate beim Re-Import:** Identische Zeilen werden nie doppelt angelegt —
weder gegen die Datenbank (`duplicate`, Modus `keep` überspringt) noch **innerhalb einer
Datei** (`duplicate_in_file`, nur die erste Zeile zählt) noch bei **Einnahmezeilen**
(gleicher `medikament`/`anzahl`/`typ` am selben Messwert wird nicht wiederholt).
Ein versehentlich erneut importierter Excel-Export erzeugt damit 0 neue Datensätze;
`meta.export_file` erkennt eigene Exporte an der Zusatzspalte `hinweis` und die
Oberfläche weist darauf hin.

**CSV-Einlesen:** Trenner-Erkennung über den häufigsten Kandidaten (`;` Tab `|` `,`),
Kopfzeile Pflicht (Spaltennamen case-insensitiv, `Datum`/`Uhrzeit` als Aliasse),
Datumsformate `JJJJ-MM-TT`, `TT.MM.JJJJ`, `TT.MM.JJ`, `TT/MM/JJJJ`, Excel-Seriennummer;
verirrte Werte in `anzahl`/`typ` ohne `medikament` blockieren einen Messwert nicht.

**Schnellauswahl:** Chips setzen `von`/`bis` (7/14/28 Tage bzw. 3/6 Monate zurück),
`frei` gibt die Datumsfelder frei; manuelle Datumsänderung setzt die Markierung auf
`frei`. Die API-Parameter `7d`/`14d` stehen zusätzlich für direkte API-Aufrufe bereit.

## Parkplatz (Ideen für später)

- **Person per Import anlegen** (wahlweise gleich mit Datensätzen)
- Erinnerungen/Rezept-Versand (`reminders`-Tabelle existiert bereits, ohne Logik)

## Sicherheit (geplant)

Die App ist ein Proof of Concept ohne Login, ohne Härtung und ohne Penetrationstest.
Die geplanten Sicherheitsmaßnahmen sind priorisiert (P1–P3) in
[`docs/SICHERHEIT.md`](docs/SICHERHEIT.md) festgehalten: Login + Sessions, CSRF,
Sicherheits-Header, vertrauenswürdiges TLS-Zertifikat, Container-Härtung,
Verschlüsselung der Datenablage, verschlüsselte Backups, Rate-Limiting,
Audit-Log, Dependency-Scanning und externer Security-Review.
