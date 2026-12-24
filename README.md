# Blutdruck-App

Browser-App im Linux-Docker-Container, nur im Intranet (keine eingehende
Internetverbindung), SQLite-Datenbank, Webserver mit automatisch generiertem
Self-Signed-SSL-Zertifikat.

> [!WARNING]
> **Proof of Concept (PoC) – kein produktionsreifes Medizinprodukt.**
>
> Diese App ist ein Prototyp, mit dem das Konzept erprobt wird. Sie enthält
> **keine Sicherheitsmaßnahmen**: keinen Login, keine Benutzer- oder
> Rechteverwaltung, keine Verschlüsselung der Datenbank, kein Rate-Limiting und
> keine Härtung des Webservers. Ein **Penetrationstest der Web-Oberfläche hat
> nicht stattgefunden**. Die SQLite-Datei enthält Gesundheitsdaten im Klartext.
>
> Die Nutzung erfolgt **auf eigene Gefahr** und **ohne Anspruch auf
> Schadensersatz**. Es wird keine Gewähr für Funktion, Richtigkeit der
> Auswertungen, Verfügbarkeit oder Sicherheit der gespeicherten Daten
> übernommen; eine Haftung für Schäden – insbesondere Datenverlust,
> Fehlbedienung oder Konsequenzen aus angezeigten Werten – ist ausgeschlossen,
> soweit gesetzlich zulässig. Die angezeigten Werte ersetzen **keine ärztliche
> Beratung**.
>
> Nur in einem vertrauenswürdigen Netzsegment betreiben, **niemals ins Internet
> stellen** (siehe [`docs/TRUENAS-25.04.md`](docs/TRUENAS-25.04.md), Abschnitt 10).
> Was fehlt und in welcher Reihenfolge es nachgezogen werden soll, steht in
> [`docs/SICHERHEIT.md`](docs/SICHERHEIT.md).

## Phase 1: Grundgerüst

- Flask-App mit SQLite-Schema (`app/schema.sql`)
- Gunicorn hinter HTTPS (Port 443)
- Self-Signed-Zertifikat wird beim Container-Start erzeugt und im
  Volume `./certs` persistiert
- Datenbank liegt im Volume `./data`

## Inbetriebnahme

```bash
docker compose build
docker compose up -d
docker compose logs -f
```

Danach im Intranet aufrufen: `https://<host>/` (Health-Check: `https://<host>/health`).

Beim ersten Start wird das Zertifikat generiert; der SHA-256-Fingerprint steht
in den Logs (`docker compose logs blutdruck-app`). Die Browser-Zertifikatsausnahme
muss einmalig bestätigt werden.

### Betrieb auf TrueNAS SCALE 25.04

Für den Betrieb als **Custom App** auf TrueNAS SCALE 25.04 (Fangtooth) gibt es eine
eigene Anleitung mit Beispiel-Konfiguration:

- Anleitung: [`docs/TRUENAS-25.04.md`](docs/TRUENAS-25.04.md)
  (Voraussetzungen, Image-Bereitstellung über GHCR, Datasets, Installation per
  YAML **und** per Assistent, Portal/Zertifikat, Updates, Backup, Fehlersuche)
- Beispiel-YAML: [`deploy/truenas/blutdruck-app.yaml`](deploy/truenas/blutdruck-app.yaml)
- Registry-Push: [`.github/workflows/image.yml`](.github/workflows/image.yml)
  (Tag `v1.0.0` pusht `ghcr.io/<owner>/blutdruck-app:1.0.0`)

Wichtig dabei: SQLite-Datei immer auf einem **lokalen ZFS-Dataset** (nie auf
SMB/NFS) und einen freien Host-Port verwenden – 443 ist auf TrueNAS von der
WebGUI belegt (Beispiel nutzt 8443).

## Web-Oberfläche

`GET /` liefert die Bedienoberfläche (Vanilla-JS, keine externen CDN-Ressourcen –
läuft vollständig offline im Intranet). Aufbau:

1. **Personenleiste** (oben): Person auswählen, anlegen („Neu“), ändern
   („Bearbeiten“), löschen („Löschen“, kaskadiert alle Messwerte). Max. 5 Personen.
2. **Personendaten**: Stammdaten der gewählten Person (Name, Geburtsjahr,
   Hausarzt mit Telefon/E-Mail) in einer Zeile; das Formular erscheint bei
   „Neu“/„Bearbeiten“.
3. **Messung erfassen**: Button „+ Neue Messung“ öffnet ein modales Eingabefenster
   (Zeitpunkt mit Default „jetzt“, Puls, Systolisch, Diastolisch, Beschwerden sowie
   optional eine Medikamenteneinnahme; der Blutdruckbereich wird live angezeigt).
   Beim Öffnen wird die Liste „Messwerte“ aufgeklappt. Nach dem Speichern schließt
   sich das Fenster, die Liste wird neu geladen und das Ergebnis geprüft: identische
   Messungen (gleiche Minute, gleiche Werte) werden vor dem Speichern rückgefragt,
   Konflikte (gleiche Minute, andere Werte) werden als Warnung gemeldet.
4. **Messwerte**: Tabelle der Messungen im Zeitraum, **ein-/ausklappbar** über die
   Überschrift (Standard: eingeklappt, Zähler bleibt sichtbar). Zeilen mit
   **identischem Zeitpunkt** (Minute) sind farblich markiert und mit `Konflikt`
   (andere Werte) bzw. `doppelt` (gleiche Werte) gekennzeichnet. Bearbeiten/Löschen
   ist innerhalb von 24 h möglich. Die Aktionen sind **Icon-Buttons** (Stift =
   bearbeiten, Papierkorb = löschen, Schloss = für die Statistik sperren/freigeben);
   der Text erscheint beim Überfahren als Tooltip. Bearbeiten und Löschen sind außerhalb
   der 24-Stunden-Frist deaktiviert (ausgegraut, Tooltip nennt die Frist), **Sperren ist
   immer möglich**: ein gesperrter Messwert bleibt in der Liste sichtbar, wird aber
   ausgegraut, mit `gesperrt` gekennzeichnet und aus Statistik, Diagrammen sowie den
   PDF-/Excel-Auswertungen ausgeschlossen.
5. **Statistik**: Kopfzeile mit der **Zeitraum**-Auswahl (`7 Tage · 14 Tage · 4 Wochen ·
   3 Monate · 6 Monate · frei` sowie frei von/bis; gilt für Messwertliste, Statistik,
   Diagramme, PDF- und Excel-Export; Default: letzte 4 Wochen). Darunter
   **Zusammenfassung** (Kennzahlen Ø, Min, Max, Anzahl für Systolisch, Diastolisch, Puls),
   **Tabelle „Gruppiert nach Blutdruckbereichen“** (von `sehr hoch (Grad 2+)` bis
   `sehr niedrig`, mit n, Anteil, Min, Ø, Max je Bereich) und **Verlauf-Diagramme**
   (Inline-SVG, Systolisch/Diastolisch sowie Puls, inkl. Werte-Tooltip pro Messpunkt).
6. **Export**: PDF (Einzelwerte / Statistik / Verlaufsgrafik wählbar) und Excel
   (Blätter `Messwerte` und/oder `Statistik` wählbar) für den gewählten Zeitraum.
7. **Import (Excel oder CSV)**: Datei auswählen → Vorschau mit Status je Zeile
   (`neu`, `Duplikat`, `Konflikt`, `Fehler`) → bei Bedarf manuelle Einstellungen
   (Trennzeichen, Kodierung, Spaltenzuordnung) → „Originale behalten" oder
   „Mit Import überschreiben" → Import starten.

## REST-API (Phase 2: Personen & Medikamente)

Alle Endpunkte liefern/erwarten JSON. Fehler: `{"error": "..."}` mit 400 (Validierung), 404 (nicht gefunden), 409 (max. 5 Personen erreicht).

| Methode | Pfad | Beschreibung |
|---|---|---|
| GET | `/api/persons` | alle Personen (max. 5 insgesamt) |
| POST | `/api/persons` | Person anlegen (`nachname`, `vorname` Pflicht; `geburtsjahr`, Hausarzt-Felder, `rezept_email_vorlage`, `bluetooth_device_id`, `aktiv` optional) |
| GET | `/api/persons/<id>` | Person lesen |
| PUT | `/api/persons/<id>` | Person aktualisieren ( partielle Felder) |
| DELETE | `/api/persons/<id>` | Person löschen (kaskadiert Medikamente, Messungen, Erinnerungen) |
| GET | `/api/persons/<id>/medications` | Medikamentenliste einer Person |
| POST | `/api/persons/<id>/medications` | Medikament anlegen (`name` Pflicht; `einheit`, `verordnung`, `bestand`, `bestand_melde_schwelle`, `aktiv` optional) |
| GET | `/api/medications/<id>` | Medikament lesen |
| PUT | `/api/medications/<id>` | Medikament aktualisieren (partielle Felder) |
| DELETE | `/api/medications/<id>` | Medikament löschen |

### Messwerte & Tabletteneinnahmen (Phase 3)

Zeiten werden als ISO-8601 (UTC, `Z`) geliefert; `zeitpunkt` bei POST optional (Default: jetzt), max. 5 min Zukunft erlaubt. Jede Messwert-Antwort enthält `editable` und `editable_until` (`created_at` + 24 h).

**24-Stunden-Regel:** PUT/DELETE/Deaktivieren (`aktiv`) eines Messwerts sowie alle Intakes-Endpunkte sind nur innerhalb von 24 h nach Erfassung möglich, danach `403` mit `editable_until`. Serverseitig gegen die Container-Uhr geprüft.

| Methode | Pfad | Beschreibung |
|---|---|---|
| GET | `/api/persons/<id>/measurements?from=&to=&aktiv=&nv=` | Messwerte einer Person (`aktiv`/`nv`: `0`/`1`/`all`, Default `all`) |
| POST | `/api/persons/<id>/measurements` | Messwert anlegen (`sys` 40–300, `dia` 25–200, `sys > dia` Pflicht; `puls` 20–250, `beschwerden`, `zeitpunkt`, `nv` optional) |
| GET | `/api/measurements/<id>` | Messwert lesen |
| PUT | `/api/measurements/<id>` | Messwert ändern oder `{"aktiv": 0/1}` deaktivieren/reaktivieren – nur ≤ 24 h |
| PUT | `/api/measurements/<id>/lock` | `{"nv": 1}` sperrt den Messwert für die Statistik, `{"nv": 0}` gibt ihn wieder frei – **jederzeit**, unabhängig von der 24-h-Regel; der Datensatz bleibt in der Liste, wird aber in keiner Auswertung berücksichtigt |
| DELETE | `/api/measurements/<id>` | Messwert löschen (kaskadiert Intakes) – nur ≤ 24 h |
| GET/POST | `/api/measurements/<id>/intakes` | Tabletteneinnahmen (`medikament` Pflicht, `anzahl` ≥ 0, `typ` optional); POST nur ≤ 24 h |
| GET | `/api/intakes/<id>` | Einnahme lesen |
| PUT/DELETE | `/api/intakes/<id>` | Einnahme ändern/löschen – nur ≤ 24 h des Messwerts |

### Excel-Import und -Export (Phase 5)

Excel-Vorlage zur manuellen Erfassung der Blutdruckdaten (Arbeitsblatt `Messwerte` mit
Kopfzeile `datum, zeit, sys, dia, puls, beschwerden, medikament, anzahl, typ, aktiv, nv` plus
Arbeitsblatt `Anleitung`):

- Download im Repository: [downloads/blutdruck-vorlage.xlsx](downloads/blutdruck-vorlage.xlsx)
  (auf GitHub öffnet die Datei die Download-Ansicht)
- Download aus der laufenden App: `GET /downloads/blutdruck-vorlage.xlsx`
- Neu erzeugen (nach Änderungen am Format): `python scripts/make_template.py`

**CSV-Import:** dieselbe Spaltenstruktur wie die Excel-Vorlage, als `.csv` (Trenner
`;`, Tab, `|` oder `,`; automatisch erkannt oder manuell gesetzt). Dezimalkomma ist
erlaubt, solange der Trenner nicht selbst `,` ist. Kodierung: UTF-8 (mit/ohne BOM),
Fallback Windows-1252. Datum als `JJJJ-MM-TT`, `TT.MM.JJJJ`, `TT.MM.JJ` oder `TT/MM/JJJJ`,
Zeit als `SS:MM[:SS]`; Kopfzeile ist Pflicht.

**Duplikate und Konflikte:** Konflikte werden nach dem Import **überall** sichtbar
gemacht — in der Messwertliste farblich (Feld `conflict` der Messwertliste: `conflict` =
gleicher Zeitpunkt mit anderen Werten, `duplicate` = gleicher Zeitpunkt mit gleichen
Werten), im PDF-Export (farbige Zeile + Spalte `Hinweis`) und im Excel-Export (farbige
Zeile + Spalte `hinweis`).
Die Vorschau markiert Zeilen, die bereits in der Datenbank
stehen: `duplicate` (gleicher Zeitpunkt auf die Minute **und** gleiche `sys`/`dia`) und
`conflict` (gleicher Zeitpunkt, andere Werte). Modus `keep` überspringt Duplikate,
Modus `overwrite` aktualisiert den vorhandenen Messwert – Konflikte werden in beiden
Modi als **zusätzlicher** Datensatz angelegt und müssen bei Bedarf manuell gelöscht
werden. Import-Updates sind bewusst von der 24-Stunden-Regel ausgenommen.

**Keine Duplikate durch erneuten Import:** Identische Datensätze bleiben unverändert
(Original behalten) — auch wenn dieselbe Datei mehrfach importiert wird oder ein eigener
Excel-Export versehentlich wieder eingelesen wird. Das gilt für drei Fälle:
1. identisch zu einem vorhandenen Messwert → `duplicate` (Modus `keep` überspringt),
2. **mehrfach identisch innerhalb derselben Datei** → nur die erste Zeile wird angelegt,
   die weiteren gelten als `duplicate` (`duplicate_in_file`),
3. **Einnahmezeilen** werden am selben Messwert nicht doppelt angelegt (gleicher
   `medikament`, `anzahl` und `typ`).

Liegt die Zusatzspalte `hinweis` vor (Export dieser App), meldet die Vorschau das als
`meta.export_file: true`, und die Oberfläche weist darauf hin.

Import-Regeln: eine Zeile pro Messwert; `sys`/`dia` Pflicht (40–300 / 25–200, `sys > dia`).
`datum` (JJJJ-MM-TT) und `zeit` (SS:MM[:SS]) getrennt eingeben; beide leer = Importzeitpunkt,
max. 5 min Zukunft erlaubt, Angaben ohne Zeitzone gelten als UTC (ältere Dateien mit der Spalte
`zeitpunkt` als ISO-8601-Text werden weiterhin importiert). Die letzte Spalte `nv` mit `x`, `X`
oder `1` markiert den Messwert als „nicht verwenden“: er wird importiert, taucht aber nicht in
Statistiken und Diagrammen auf (`nv=0` in der Auswertung, Filter `nv=0/1/all` an Liste und
Export). Eine Zeile mit leerem `sys`/`dia` und Angabe bei `medikament` hängt eine
Tabletteneinnahme an den vorherigen Messwert der Datei. Ungültige Zeilen werden mit Zeilennummer
im Feld `skipped` gemeldet und nicht importiert. Beim Export werden `datum`/`zeit` als eigene
Spalten und `nv` als `X` geschrieben.

| Methode | Pfad | Beschreibung |
|---|---|---|
| GET | `/downloads/blutdruck-vorlage.xlsx` | Excel-Vorlage für die Dateneingabe |
| GET | `/api/persons/<id>/measurements/export.xlsx?parts=values,stats&from=&to=&aktiv=&nv=` | Excel-Datei (gleiche Filter wie die Liste); `parts` wählt die Blätter: `values` (Blatt `Messwerte`, eine Zeile pro Messwert, Einnahmen als Folgezeilen, `nv` als `X`, dazu Blatt `Info`; Zeilen mit gleichem Zeitpunkt sind farbig hinterlegt und tragen in der Zusatzspalte `hinweis` den Text `Konflikt`/`doppelt` — diese Spalte wird beim Import ignoriert) und `stats` (Blatt `Statistik` mit Kennzahlen, Bereichen inkl. `Anteil %` und Zeile `Gesamt`). Default: beide |
| POST | `/api/persons/<id>/measurements/import/preview` | Trockenlauf ohne Schreiben: Multipart-Feld `file` (`.xlsx` oder `.csv`), optional `separator`, `encoding`, `columns` (JSON, z. B. `{"sys": "Systole"}`). Antwort: `{"ok", "needs_manual", "meta", "rows": [{"row", "kind", "status", "duplicate_of", "error", "data"}], "summary"}`; `needs_manual: true` mit `message`, wenn Trenner/Spalten nicht erkannt wurden |
| POST | `/api/persons/<id>/measurements/import` | Import im Multipart-Feld `file` (`.xlsx` oder `.csv`) plus `mode=keep\|overwrite` und denselben optionalen Format-Parametern. Antwort 201: `{"imported", "updated", "intakes", "mode", "skipped": [{"row", "error"}]}`; 400, wenn keine verwertbare Zeile dabei war |

## Auswertung, Verlauf und PDF-Export

Zeitraum wahlweise als `period` **oder** `from`/`to` (ISO-8601, beide nicht
kombinierbar). `period`: `7d`, `14d`, `1w` (= `7d`), `4w` (Default), `3m`, `6m`, `9m`, `12m`.
Auswertungen berücksichtigen nur gültige Messungen (`aktiv=1`, `nv=0`).
`by-stufe` liefert je Bereich zusätzlich `share` (Anteil in Prozent) und `gesamt`
(Kennzahlen über alle Messungen, unabhängig von der Bereichsgruppe).

Blutdruckbereiche (`app/warnstufen.py`): sehr niedrig, niedrig, normal,
hochnormal, hoch (Grad 1), sehr hoch (Grad 2+). Eine Messung wird dem höheren
der beiden Werte (Systolisch/Diastolisch) zugeordnet.

| Methode | Pfad | Beschreibung |
|---|---|---|
| GET | `/api/warnstufen` | Definition der Blutdruckbereiche (Label, Farbe, Grenzwerte) |
| GET | `/api/persons/<id>/analysis/summary` | Kennzahlen (Min/Max/Ø/Anzahl) für Sys, Dia, Puls + Gesamtbereich |
| GET | `/api/persons/<id>/analysis/histogram?value=sys\|dia&bin_width=` | Histogramm mit Normalverteilungs-Kurve |
| GET | `/api/persons/<id>/analysis/timeseries?interval_hours=` | Messpunkte über die Zeit für Diagramme |
| GET | `/api/persons/<id>/analysis/by-stufe` | Statistik gruppiert nach Blutdruckbereichen (`stufen` in fester Reihenfolge, `gesamt` über alle Messungen) |
| GET | `/api/persons/<id>/report.pdf?parts=values,stats,chart` | PDF-Protokoll (siehe unten) |

**PDF:** `parts` ist eine Komma-Liste aus `values` (Einzelwerte-Tabelle),
`stats` (Kennzahlen + Tabelle nach Bereichen) und `chart` (Verlaufsgrafik); ohne
Angabe werden alle drei Teile erzeugt. In der Einzelwert-Tabelle sind Zeilen mit
gleichem Zeitpunkt farbig hinterlegt und in der Spalte `Hinweis` als `Konflikt` bzw.
`doppelt` gekennzeichnet. Das PDF enthält Kopf mit Person,
Zeitraum (UTC) und Messungsanzahl sowie Seitenzahlen. Erzeugt mit `fpdf2`
(reines Python, keine Systembibliotheken).

```bash
curl -k -o protokoll.pdf \
  "https://localhost/api/persons/1/report.pdf?period=3m&parts=stats,chart"
```

## Entwicklung / Tests lokal

```bash
pip install -r requirements.txt pytest
python -m pytest
```

## Umgebungsvariablen

| Variable | Standard | Bedeutung |
|---|---|---|
| `BLUTDRUCK_DB_PATH` | `/app/data/blutdruck.db` | Pfad zur SQLite-Datei |
| `BLUTDRUCK_CERT_DIR` | `/app/certs` | Zertifikatsverzeichnis |
| `BLUTDRUCK_CERT_CN` | `blutdruck-app.local` | Common Name des Zertifikats |
| `BLUTDRUCK_CERT_DAYS` | `825` | Gültigkeit des Zertifikats in Tagen |
| `GUNICORN_WORKERS` | `2` | Gunicorn-Worker |

## Lizenz

MIT – siehe [`LICENSE`](LICENSE) (englisch, rechtlich verbindlich) und
[`LICENSE.de`](LICENSE.de) (deutsche Übersetzung zur Information).

Die Software wird im Sinne der MIT-Lizenz „AS IS“ ohne Gewährleistung
bereitgestellt. Ergänzend gilt der **PoC-Hinweis am Anfang dieses Dokuments**:
keine Sicherheitsmaßnahmen, kein Penetrationstest, Nutzung auf eigene Gefahr
und ohne Anspruch auf Schadensersatz. Die geplanten Sicherheitsmaßnahmen
(Login, CSRF, Header, Container-Härtung, Verschlüsselung, Scans, Pen-Test)
listet [`docs/SICHERHEIT.md`](docs/SICHERHEIT.md).
