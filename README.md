# Blutdruck-App

Browser-App im Linux-Docker-Container, nur im Intranet (keine eingehende
Internetverbindung), SQLite-Datenbank, Webserver mit automatisch generiertem
Self-Signed-SSL-Zertifikat.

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
| GET | `/api/persons/<id>/measurements/export.xlsx?from=&to=&aktiv=&nv=` | Messwerte als Excel-Datei (gleiche Filter wie die Liste; eine Zeile pro Messwert, Einnahmen als Folgezeilen mit leerem `sys`/`dia`, `nv`-Messwerte mit Flag `X`) |
| POST | `/api/persons/<id>/measurements/import` | Excel-Datei im Multipart-Feld `file`; Antwort 201: `{"imported", "intakes", "skipped": [{"row", "error"}]}` |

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
