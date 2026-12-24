# Sicherheit: Ist-Zustand und geplante Maßnahmen

Die App ist derzeit ein **Proof of Concept (PoC)**. Dieses Dokument hält fest,
was bewusst **fehlt**, und in welcher Reihenfolge die Sicherheitsmaßnahmen
nachgezogen werden sollen. Nichts davon ist umgesetzt — der PoC-Hinweis in der
[`README`](../README.md) bleibt gültig, bis alle P1-Punkte erledigt sind.

## Ist-Zustand (bewusst offen)

| Aspekt | Stand |
|---|---|
| Authentifizierung | **keine** — jede Person im Netz erreicht alle Daten |
| Benutzer/Rollen | **keine** — keine Trennung nach Person oder Rechten |
| Transportverschlüsselung | TLS, aber **selbstsigniert** (Browser-Warnung) |
| Datenbank | SQLite im Klartext, unverschlüsseltes Dateisystem |
| Container | läuft als **root**, keine Capability-/Syscall-Einschränkung |
| Sicherheits-Header | keine (keine CSP, kein HSTS, kein `X-Content-Type-Options`) |
| CSRF-Schutz | keiner (JSON-API ohne Token-Prüfung) |
| Rate-Limiting | keins — unbegrenzte Login-/API-Versuche (kein Login vorhanden) |
| Audit-Log | keins — Änderungen sind nicht personenbezogen nachvollziehbar |
| Abhängigkeiten | keine automatischen Scans in CI |
| Penetrationstest | **nicht erfolgt** |

## Geplante Maßnahmen

Priorität: **P1** = vor jedem Dauerbetrieb mit echten Daten, **P2** = vor
Mehrbenutzer-/Fernzugriff, **P3** = Nachweis und Dauerbetrieb.
Aufwand: S ≈ bis 1 Tag, M ≈ 1–3 Tage, L ≈ mehr als 3 Tage.

| # | Maßnahme | Prio | Aufwand | Status |
|---|---|---|---|---|
| 1 | Login + Sessions | P1 | M | offen |
| 2 | CSRF-Schutz | P1 | S | offen |
| 3 | Sicherheits-Header / CSP | P1 | S | offen |
| 4 | Vertrauenswürdiges TLS-Zertifikat | P1 | S | offen |
| 5 | Container-Härtung (non-root, read-only, Cap-Drop) | P2 | M | offen |
| 6 | Verschlüsselung der Datenablage | P2 | S–M | offen |
| 7 | Verschlüsselte Backups + Restore-Test | P2 | M | offen |
| 8 | Rate-Limiting und Lockout | P2 | S | offen |
| 9 | Audit-Log | P3 | M | offen |
| 10 | Dependency-/Image-Scanning in CI | P3 | S | offen |
| 11 | Security-Review / Penetrationstest | P3 | L | offen |

### 1. Login + Sessions (P1)

- Benutzertabelle (`users`) mit `argon2`- oder `scrypt`-Hash
  (`werkzeug.security` ist bereits verfügbar, kein neues Paket nötig).
- Session-Cookie: `HttpOnly`, `Secure`, `SameSite=Lax`, `SESSION_COOKIE_NAME`
  ohne sprechenden Default, Timeout (z. B. 8 h Inaktivität, 30 Tage absolut).
- Alle Routen außer `/health` und `/static/*` erfordern eine Session;
  `/health` bleibt für den Container-Healthcheck offen.
- Logout-Endpunkt, „Passwort ändern"-Funktion, Schutz gegen Session-Fixation
  (Session-ID beim Login neu ausstellen).
- **Akzeptanz:** Ohne Login liefert `/` und jede `/api/…`-Route `401`; mit Login
  funktioniert die Oberfläche unverändert; `curl` ohne Cookie kommt nicht an Daten.

### 2. CSRF-Schutz (P1)

- Token pro Session (Double-Submit-Cookie oder serverseitig gespeichert), das
  für alle `POST`/`PUT`/`PATCH`/`DELETE`-Aufrufe mitgeschickt werden muss.
- Zusätzlich `Origin`/`Referer`-Prüfung als zweite Barriere.
- **Akzeptanz:** Ein Request ohne gültiges Token wird mit `403` abgewiesen,
  auch wenn eine gültige Session-Cookie vorhanden ist.

### 3. Sicherheits-Header / CSP (P1)

- `Content-Security-Policy: default-src 'self'` (die Oberfläche nutzt externe
  `app.js`/`style.css` und inline erzeugte SVG-Charts — Inline-Styles ggf. über
  Nonce oder `style-src 'self' 'unsafe-inline'` übergangsweise erlauben),
  `frame-ancestors 'none'`.
- `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`,
  `Permissions-Policy: geolocation=(), camera=(), microphone=()`,
  `X-Frame-Options: DENY`.
- `Strict-Transport-Security` erst nach Schritt 4 (echtes Zertifikat).
- **Akzeptanz:** Header sind in jeder Antwort enthalten (Test im CI),
  CSP-Verstöße tauchen in der Browser-Konsole nicht auf.

### 4. Vertrauenswürdiges TLS-Zertifikat (P1)

- Variante A: internes CA-Zertifikat (z. B. TrueNAS-eigene CA) auf den Clients
  importieren.
- Variante B: Reverse Proxy auf dem NAS mit Let's-Encrypt-Zertifikat (DNS-01)
  vor die App, App lauscht nur auf `127.0.0.1`.
- Automatische Erneuerung + Neustart des Containers bei Zertifikatswechsel.
- **Akzeptanz:** Aufruf ohne Browser-Warnung, Zertifikatsablauf überwacht.

### 5. Container-Härtung (P2)

- `USER` im Dockerfile (feste UID, z. B. 1000) statt root; `/app/data` und
  `/app/certs` müssen dann dieser UID gehören.
- `read_only: true` plus `tmpfs: /tmp` (SQLite braucht Schreibzugriff nur auf
  `/app/data`).
- `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`,
  `pids_limit`, `mem_limit`, `cpus`.
- Image per **Digest** pinnen statt Tag.
- **Akzeptanz:** Container läuft mit `uid != 0`; `docker inspect` zeigt die
  Einschränkungen; Healthcheck weiterhin `healthy`.

### 6. Verschlüsselung der Datenablage (P2)

- Einfachster Weg: **ZFS-Verschlüsselung** auf dem Dataset
  `NVME1/Apps/blutdruck-app` (keine App-Änderung, Schlüssel liegt beim NAS).
- Optional zusätzlich SQLCipher für Defense-in-Depth (Passphrase über
  Umgebungsvariable/Secret, nie im Image).
- **Akzeptanz:** Ohne Schlüssel ist die `.db`-Datei nicht lesbar (Test mit
  Kopie auf einem fremden System).

### 7. Verschlüsselte Backups + Restore-Test (P2)

- Snapshots sind vorhanden (Task `NVME1/Apps/blutdruck-app`, täglich, 30 Tage),
  aber unverschlüsselt und nur lokal.
- Externes Ziel mit `restic`/`borg` (verschlüsselt), Aufbewahrung definieren.
- **Restore-Test dokumentieren** (einmal durchgespielt, mit Datum).
- **Akzeptanz:** Wiederherstellung aus dem Backup auf ein leeres System in
  unter 30 Minuten, dokumentiert.

### 8. Rate-Limiting und Lockout (P2)

- Begrenzung pro IP für Login-Versuche (z. B. 5/Minute, 20/Stunde) und
  allgemein für Schreibzugriffe.
- Konto-Sperre nach n Fehlversuchen mit Zeitfenster, Log-Eintrag.
- **Akzeptanz:** Brute-Force-Test gegen den Login läuft ins Limit, ohne den
  Dienst zu blockieren.

### 9. Audit-Log (P3)

- Tabelle `audit` mit `zeitpunkt`, `user_id`, `aktion`, `objekt`, `objekt_id`,
  `alt`/`neu` (oder nur Diff-Hash) für Anlegen/Ändern/Löschen/Sperren.
- Aufbewahrungsfrist definieren, Exportmöglichkeit.
- **Akzeptanz:** Jede Änderung an Messwerten ist einer Person zuzuordnen.

### 10. Dependency- und Image-Scanning im CI (P3)

- `pip-audit` (bzw. `safety`) gegen `requirements`/Lockfile.
- `trivy image` gegen das gebaute GHCR-Image, Abbruch bei `HIGH`/`CRITICAL`.
- Dependabot für Pip-Abhängigkeiten und GitHub Actions.
- **Akzeptanz:** CI schlägt bei bekannten Schwachstellen fehl; Fixes laufen als PR.

### 11. Security-Review / Penetrationstest (P3)

- Selbst-Check entlang OWASP ASVS Level 1 (Authentifizierung, Session,
  Zugriffskontrolle, Validierung, Fehlerbehandlung, Logging).
- Externer Penetrationstest der Web-Oberfläche und der API.
- Ergebnisse und behobene Findings hier dokumentieren.
- **Akzeptanz:** Testbericht liegt vor, kritische Findings behoben; erst danach
  darf der PoC-Hinweis als „aufgehoben" markiert werden.

## Reihenfolge (Vorschlag)

1. **Stufe „Privatbetrieb absichern"**: 1, 2, 3, 4 → danach ist der Zugriff
   authentifiziert, die Übertragung sauber und die Oberfläche gehärtet.
2. **Stufe „robuster Betrieb"**: 5, 6, 7, 8 → Container, Datenablage, Backups,
   Missbrauchsschutz.
3. **Stufe „nachweisbar sicher"**: 9, 10, 11 → Auditierbarkeit, Scans, externer
   Test.

Die Schritte 1 und 2 greifen direkt in die App ein (`app/routes.py`,
`app/api.py`, `app/templates/index.html`, `app/static/app.js`) und brauchen
Anpassungen an den Tests — Aufwand realistisch eher **M** als **S**.
