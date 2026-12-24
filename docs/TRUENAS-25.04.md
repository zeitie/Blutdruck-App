# Blutdruck-App als Custom App in TrueNAS SCALE 25.04

Anleitung zum Betrieb der Blutdruck-App als **Custom App** auf TrueNAS SCALE 25.04
(Fangtooth), getestet gegen `TrueNAS-25.04.2.6`.

Offizielle Referenz zu den Eingabefeldern:
<https://www.truenas.com/docs/scale/25.04/scaleuireference/apps/installcustomappscreens/>

- Beispiel-YAML: [`deploy/truenas/blutdruck-app.yaml`](../deploy/truenas/blutdruck-app.yaml)
- Image bauen: [`Dockerfile`](../Dockerfile), Registry-Push: [`.github/workflows/image.yml`](../.github/workflows/image.yml)

**Platzhalter in dieser Anleitung**

| Platzhalter | Bedeutung | Beispiel |
|---|---|---|
| `TRUENAS` | Hostname des NAS | `USER@TRUENAS` (SSH-Login) |
| `TRUENAS.local` | DNS-Name für den Browser-Aufruf | `https://TRUENAS.local:8443` |
| `USER` | Login-Name auf dem NAS | `/mnt/…`, `USER@TRUENAS` |
| `NVME1` | Apps-Pool des NAS | `NVME1/Apps/…` |
| `192.168.1.10` | IP des NAS im LAN | `https://192.168.1.10:8443` |

---

## 1. Was die App im Container braucht

| Aspekt | Wert |
|---|---|
| Prozess | Gunicorn (2 Worker × 4 Threads) hinter TLS |
| Port im Container | **443** (`BLUTDRUCK_PORT` änderbar) |
| Persistente Daten | SQLite-Datei in `/app/data` |
| Zertifikat | `/app/certs/cert.pem` + `key.pem` (wird beim ersten Start selbst erzeugt) |
| Externe Dienste | **keine** – kein SMTP, keine Cloud, kein CDN, kein Bluetooth |
| Laufzeit-User | `root` (im Image nicht überschrieben) |

Zwei Dinge sind entscheidend:

1. **SQLite-Datei nie auf SMB/NFS legen.** Auf einem CIFS-Mount bricht SQLite beim
   Anlegen der Datenbank mit `database is locked` ab (0-Byte-Datei + `-journal`).
   Im Container ist `/app/data` deshalb ein **lokales ZFS-Dataset**.
2. **Host-Port ≠ 443.** TrueNAS belegt 443 für die eigene WebGUI. Die App wird auf
   einen freien Port gemappt (Beispiel: **8443**).

---

## 2. Voraussetzungen (Prüfliste)

- [ ] Apps-Feature aktiv, Apps-Pool vorhanden
      (Beispielsystem: Pool `NVME1`, Apps-Dataset `NVME1/ix-apps`)
- [ ] freier Host-Port, z. B. 8443
      – TrueNAS „Default Ports“ beachten; auf dem Beispielsystem ist 8443 frei
- [ ] Image in einer Registry erreichbar (GHCR oder Docker Hub) **oder** lokal geladen
- [ ] zwei Datasets für Daten und Zertifikate
- [ ] DNS-/IP-Name für den Aufruf im Browser (z. B. `TRUENAS.local`)

Kurzcheck per API (read-only):

```bash
midclt call system.version                 # TrueNAS-Version
midclt call docker.config | jq '{pool,dataset}'   # Apps-Pool (hier NVME1 / NVME1/ix-apps)
midclt call app.query | jq -r '.[] | "\(.name) \(.state)"'
ss -tlnp | grep -c ':8443'                 # 0 = Port frei
```

---

## 3. Schritt 1 – Image bereitstellen

TrueNAS zieht das Image aus einer Registry; auf dem NAS wird **nicht** gebaut.

### Variante A – GitHub Actions (empfohlen)

Der Workflow [`.github/workflows/image.yml`](../.github/workflows/image.yml) baut und
pusht das Image bei einem Tag `v*` (oder manuell per „Run workflow“):

```bash
git tag v1.0.0
git push origin v1.0.0
```

Ergebnis: `ghcr.io/zeitie/blutdruck-app:1.0.0` und `…:latest`.

Damit TrueNAS **ohne Login** ziehen darf, muss das GHCR-Paket public sein:
<https://github.com/users/zeitie/packages/container/blutdruck-app/settings> →
*Danger Zone* → *Change package visibility* → *Public* (Bestätigung: `zeitie/blutdruck-app` eintippen).

> **Zwei getrennte Schalter:** Die Sichtbarkeit des *Repositories*
> (`github.com/zeitie/Blutdruck-App`) hat **keinen** Einfluss auf das *Paket* in
> der Container Registry. Ein öffentliches Repo mit privatem Paket führt weiterhin
> zu `unauthorized` beim Pull. Anonym prüfbar:
>
> ```bash
> curl -s "https://ghcr.io/token?scope=repository:zeitie/blutdruck-app:pull&service=ghcr.io"
> # public: {"token":"…"}
> # privat: {"errors":[{"code":"UNAUTHORIZED",…}]}
> ```
>
> Falls die Einstellungsseite im Browser nicht auftaucht, per API umschalten
> (PAT mit `read:packages` + `write:packages`):
>
> ```bash
> curl -X PATCH -H "Authorization: Bearer $GH_TOKEN" \
>   -H "Accept: application/vnd.github+json" \
>   https://api.github.com/user/packages/container/blutdruck-app \
>   -d '{"visibility":"public"}'
> ```

> Hinweis: Der Registry-Name ist immer klein geschrieben, auch wenn das Repo
> `Blutdruck-App` heißt → `ghcr.io/zeitie/blutdruck-app`.

### Variante B – lokal bauen und pushen

```bash
podman build --format docker -t ghcr.io/zeitie/blutdruck-app:1.0.0 .
echo "$GHCR_TOKEN" | podman login ghcr.io -u zeitie --password-stdin   # PAT mit write:packages
podman push ghcr.io/zeitie/blutdruck-app:1.0.0
```

`--format docker` ist wichtig, sonst verwirft Podman den `HEALTHCHECK` aus dem
Dockerfile („HEALTHCHECK is not supported for OCI image format“).

### Variante C – ohne Registry (Offline)

Nur sinnvoll, wenn das NAS nicht ins Internet darf. Erfordert einen Eingriff per
SSH auf dem NAS (also außerhalb von WebGUI/API):

```bash
# Workstation
podman save -o blutdruck-app-1.0.0.tar ghcr.io/zeitie/blutdruck-app:1.0.0
scp blutdruck-app-1.0.0.tar USER@TRUENAS:/mnt/NVME1/Apps/

# NAS (SSH)
sudo docker load -i /mnt/NVME1/Apps/blutdruck-app-1.0.0.tar
```

Im YAML/Assistenten dann die Pull-Policy auf
„Never pull image even if it's not present on host“ setzen.

---

## 4. Schritt 2 – Datasets anlegen

WebGUI: **Datasets** → `NVME1` → `Apps` → **Add Dataset**

| Name | Zweck | Empfehlung |
|---|---|---|
| `blutdruck-app` | Eltern-Dataset | Compression `LZ4`, Record Size `128K` |
| `blutdruck-app/data` | SQLite-Datei | ohne Quota |
| `blutdruck-app/certs` | Zertifikat + Schlüssel | ohne Quota |

Ergebnis (Beispielsystem): `/mnt/NVME1/Apps/blutdruck-app/data` und
`/mnt/NVME1/Apps/blutdruck-app/certs`.

Per API wäre das äquivalent (nur mit ausdrücklicher Freigabe):

```bash
midclt call pool.dataset.create '{"name": "NVME1/Apps/blutdruck-app"}'
midclt call pool.dataset.create '{"name": "NVME1/Apps/blutdruck-app/data"}'
midclt call pool.dataset.create '{"name": "NVME1/Apps/blutdruck-app/certs"}'
```

Da der Container als `root` läuft, genügt `root:root`. Wer die App als
Apps-User betreiben will (UID/GID 568), muss das Dataset entsprechend per ACL
freigeben und im Assistenten „Custom User“ setzen bzw. im YAML `user: "568:568"`
ergänzen.

---

## 5. Schritt 3 – App installieren

**Apps → Discover Apps → Custom App** → oben rechts **Install via YAML**
(alternativ der Assistent, siehe 5b).

### 5a) Variante YAML (empfohlen, vollständig)

Feld **Name**: `blutdruck-app`
Feld **Custom Config**: Inhalt von
[`deploy/truenas/blutdruck-app.yaml`](../deploy/truenas/blutdruck-app.yaml)

```yaml
services:
  blutdruck-app:
    image: ghcr.io/zeitie/blutdruck-app:1.0.0
    container_name: blutdruck-app
    restart: unless-stopped
    environment:
      TZ: Europe/Berlin
      BLUTDRUCK_DB_PATH: /app/data/blutdruck.db
      BLUTDRUCK_CERT_DIR: /app/certs
      BLUTDRUCK_CERT_CN: TRUENAS.local
      BLUTDRUCK_CERT_DAYS: "825"
      GUNICORN_WORKERS: "2"
      GUNICORN_THREADS: "4"
    ports:
      - "8443:443"
    volumes:
      - /mnt/NVME1/Apps/blutdruck-app/data:/app/data
      - /mnt/NVME1/Apps/blutdruck-app/certs:/app/certs
    deploy:
      resources:
        limits:
          cpus: "1.0"
          memory: 512M
```

Dann **Save**. TrueNAS prüft die YAML-Syntax, zieht das Image und startet den Container.

Anzupassen sind nur drei Stellen: `image` (eigenes Registry-Ziel + Tag),
`BLUTDRUCK_CERT_CN` (Name, unter dem im Browser aufgerufen wird) und die beiden
`volumes`-Pfade (eigene Datasets). Das Beispiel ist lokal mit
`docker-compose config` validiert und per `compose up` gestartet worden
(Health-Check 200, DB und Zertifikat wurden angelegt).

### 5b) Variante Assistent (Klickfeld für Klickfeld)

| Bereich | Feld | Wert |
|---|---|---|
| Application Name | Application Name | `blutdruck-app` |
| | Version | `1.0.0` (frei wählbar, nach der Installation **nicht** änderbar) |
| Image Configuration | Repository | `ghcr.io/zeitie/blutdruck-app` |
| | Tag | `1.0.0` |
| | Pull Policy | *Always pull image even if present on host* (bei Updates) bzw. Default |
| Container Configuration | Entrypoint | **leer** – das Image bringt `ENTRYPOINT entrypoint.sh` mit |
| | Command | **leer** |
| | Timezone | `Europe/Berlin` |
| | Environment Variables | `BLUTDRUCK_DB_PATH=/app/data/blutdruck.db`, `BLUTDRUCK_CERT_DIR=/app/certs`, `BLUTDRUCK_CERT_CN=TRUENAS.local`, `GUNICORN_WORKERS=2`, `GUNICORN_THREADS=4` |
| | Restart Policy | *Unless Stopped* |
| | Disable Builtin Healthcheck | **nein** (Image-Healthcheck nutzen) |
| | TTY / Stdin | nein / nein |
| Security Context | Privileged | nein |
| | Custom User | nein (= `root` im Container) |
| Network | Host Network | nein |
| | Ports | Container Port `443`, Host Port `8443`, Protokoll `TCP` |
| | Nameservers/DNS | leer (Host-DNS) |
| Portal | Name | `Blutdruck-App` |
| | Protocol | `HTTPS` |
| | Use Node IP | ja |
| | Port | `8443` |
| | Path | `/` |
| Storage | Type | *Host Path* |
| | Mount Path | `/app/data` |
| | Host Path | `/mnt/NVME1/Apps/blutdruck-app/data` |
| | Read Only | nein |
| Storage (2. Eintrag) | Mount Path | `/app/certs` |
| | Host Path | `/mnt/NVME1/Apps/blutdruck-app/certs` |
| | Read Only | nein |
| Resources | Enable Resource Limits | optional: `1` CPU, `512` MB |

---

## 6. Schritt 4 – Aufruf im Browser

`https://TRUENAS.local:8443` bzw. `https://192.168.1.10:8443`

Beim ersten Start erzeugt der Container ein selbstsigniertes Zertifikat
(CN = `BLUTDRUCK_CERT_CN`, SAN zusätzlich `localhost` und `127.0.0.1`).

Der Browser zeigt deshalb eine Sicherheitswarnung → einmalig „Erweitert →
Trotzdem fortfahren“. Der SHA-256-Fingerabdruck steht beim ersten Start im Log:

```bash
midclt call app.logs blutdruck-app | grep -i fingerprint
```

> Der aufgerufene Name **muss** dem CN/SAN entsprechen. Wird z. B.
> `https://TRUENAS:8443` aufgerufen, das Zertifikat aber für `TRUENAS.local`
> ausgestellt, verwirft der Browser das Zertifikat sofort – im Container-Log steht
> dann `[SSL: SSLV3_ALERT_BAD_CERTIFICATE]`. Abhilfe: entweder die URL an den
> Zertifikatsnamen anpassen, oder `BLUTDRUCK_CERT_CN` auf den aufgerufenen Namen
> setzen, `cert.pem` und `key.pem` im `certs`-Dataset löschen und die App neu
> starten (der Entrypoint erzeugt das Zertifikat dann passend neu).

**Eigenes Zertifikat** statt Selbstsignierung: `cert.pem` und `key.pem`
(vollständige Kette, RSA/ECDSA) vor dem ersten Start in das `certs`-Dataset legen.
Der Entrypoint erkennt vorhandene Dateien und erzeugt dann nichts.

Der Portal-Button in der TrueNAS-Oberfläche (Apps → Blutdruck-App → *Web UI*)
öffnet dieselbe URL.

---

## 7. Schritt 5 – Prüfen

```bash
midclt call app.query | jq -r '.[] | select(.name=="blutdruck-app") | "\(.name) \(.state)"'
curl -sk https://192.168.1.10:8443/health
# {"database":"/app/data/blutdruck.db","status":"ok"}

midclt call app.logs blutdruck-app | tail -20
ls -l /mnt/NVME1/Apps/blutdruck-app/data/blutdruck.db
```

Der Container meldet `healthy`, sobald `/health` über TLS antwortet
(Healthcheck aus dem Dockerfile: alle 30 s, Startphase 10 s).

---

## 8. Betrieb

### Update auf eine neue Version

1. Neues Image bauen/pushen (Tag `v1.1.0` → `…:1.1.0`).
2. **Apps → Blutdruck-App → Edit** → im YAML `image:`-Tag ändern → **Save**.
   (Im Assistenten: Image *Tag* ändern; Repository und Name bleiben.)
3. Daten bleiben erhalten, weil sie in den Datasets liegen.

Das Feld *Version* im Assistenten ist nur ein Anzeige-Wert und nach der
Installation nicht mehr editierbar – für Updates zählt der Image-Tag. Ein
Versuch, `version` per API mitzuschicken, endet mit
`[EINVAL] update.version: Extra inputs are not permitted`; die Oberfläche zeigt
deshalb weiter das Installationslabel (z. B. `1.0.0_custom`), obwohl der
Container bereits mit `1.0.1` läuft (`docker ps` prüfen).

#### Update per API (statt WebGUI)

Custom-YAML-Apps verlangen bei `app.update` das Feld `custom_compose_config`
(ein Aufruf nur mit `values` wird mit
`[EINVAL] app_update.custom_compose_config: This field is required` abgewiesen):

```bash
# auf dem NAS als root (midclt)
python3 - <<'PY'
import json, subprocess

cfg = json.loads(subprocess.check_output(["midclt", "call", "app.config", "blutdruck-app"]))
svc = cfg["services"]["blutdruck-app"]
svc["image"] = "ghcr.io/zeitie/blutdruck-app:1.0.1"      # neuen Tag eintragen
subprocess.run(["midclt", "call", "app.update", "blutdruck-app",
                json.dumps({"custom_compose_config": cfg})], check=True)
PY

# Job beobachten und Ergebnis pruefen
midclt call core.get_jobs '[["id","=",1106518]]' | jq -r '.[0].state'
docker ps --filter name=blutdruck --format '{{.Image}} | {{.Status}}'
curl -sk https://127.0.0.1:8443/health
```

Vor dem Update einen Snapshot auslösen (`midclt call pool.snapshottask.run <id>`),
damit ein Restore-Punkt mit dem alten Stand existiert.

### Backup

**Periodische Snapshot-Aufgabe** auf `NVME1/Apps/blutdruck-app` (täglich,
Aufbewahrung 30 Tage): Datenbank und Zertifikate liegen dann konsistent im
Snapshot (ZFS-Snapshots sind atomar, auch bei offener SQLite-Datei). Anlegen über
WebGUI (*Datasets → Snapshots → Add*) oder per API:

```bash
midclt call pool.snapshottask.create '{
  "dataset": "NVME1/Apps/blutdruck-app",
  "recursive": false,
  "lifetime_value": 30,
  "lifetime_unit": "DAY",
  "naming_schema": "auto-%Y-%m-%d_%H-%M",
  "allow_empty": true,
  "schedule": {"minute": "0", "hour": "3", "dom": "*", "month": "*", "dow": "*"},
  "enabled": true
}'

midclt call pool.snapshottask.run <id>   # sofort einen Snapshot erzeugen (Test)
```

Zusätzlich/extern:

```bash
# NAS (SSH) – konsistente Kopie ausserhalb des Containers
sudo docker exec blutdruck-app python -c \
  "import sqlite3; s=sqlite3.connect('/app/data/blutdruck.db'); d=sqlite3.connect('/app/data/backup.db'); s.backup(d); d.close()"
```

Wiederherstellung: App stoppen → Snapshot klonen bzw. Datei
`blutdruck.db` zurückkopieren → App starten.

### Deinstallation

**Apps → Blutdruck-App → Delete** entfernt Container, Netzwerk und Konfiguration.
Die Datasets `blutdruck-app/data` und `blutdruck-app/certs` bleiben bestehen und
müssen bei Bedarf separat gelöscht werden.

---

## 9. Fehlersuche

| Symptom | Ursache | Lösung |
|---|---|---|
| App bleibt `DEPLOYING`, Log zeigt `database is locked` | `/app/data` liegt auf SMB/NFS | Host-Path auf ein lokales ZFS-Dataset zeigen lassen |
| `Bind for 0.0.0.0:8443 failed: port is already allocated` | Port belegt | freien Host-Port wählen (z. B. 8444) und Portal anpassen |
| `unauthorized` beim Pull, obwohl das **Repo** public ist | Paket-Sichtbarkeit ist ein separates Objekt in GHCR | Paket auf public stellen (Abschnitt 3, „Zwei getrennte Schalter“) |
| `unauthorized` beim Pull | Paket privat oder falscher Registry-Pfad | Pfad klein schreiben, Paket public machen oder Registry-Login hinterlegen |
| `manifest unknown` beim Pull | Image-Tag existiert nicht | vorhandene Tags prüfen (`…/tags/list`) oder `:latest` verwenden |
| Container-Log zeigt `SSLV3_ALERT_BAD_CERTIFICATE`, Browser verwirft das Zertifikat | `BLUTDRUCK_CERT_CN` passt nicht zum aufgerufenen Namen | URL an CN angleichen oder `CERT_CN` setzen, `cert.pem`/`key.pem` löschen, App neu starten |
| Seite lädt nicht, Container `healthy` | Aufruf über HTTP statt HTTPS | `https://…:8443` verwenden |
| Browser: `ERR_SSL_PROTOCOL_ERROR` | Port 8443 zeigt auf einen anderen Dienst | Portmapping prüfen (`8443:443`) |
| Zertifikatswarnung bei jedem Aufruf | selbstsigniert | eigenes Zertifikat in `certs` legen oder Warnung akzeptieren |
| `Permission denied` beim Schreiben der DB | „Custom User“ gesetzt, Dataset gehört `root` | ACL auf der Dataset-Wurzel für die UID/GID setzen oder Custom User entfernen |
| App startet, aber Zugriff aus dem LAN fehlt | Port nur auf Loopback/anderer Port | `ports`-Mapping und Portal-Port prüfen |

Logs: **Apps → Blutdruck-App → Logs** oder `midclt call app.logs blutdruck-app`.

---

## 10. Sicherheit / Netz

> Die App ist ein **Proof of Concept**: kein Login, keine Härtung, kein
> Penetrationstest. Nutzung auf eigene Gefahr und ohne Anspruch auf
> Schadensersatz — siehe PoC-Hinweis in der [`README`](../README.md) und die
> geplanten Maßnahmen in [`SICHERHEIT.md`](SICHERHEIT.md).

- Die App ist für **Intranet-Betrieb** gedacht: keine Anmeldung, keine
  Benutzerverwaltung. Also **kein Portforwarding** im Router auf 8443 und keine
  Reverse-Proxy-Veröffentlichung ins Internet.
- Zugriffsschutz über Netzsegment/Firewall (z. B. nur `192.168.1.0/24`).
- Die SQLite-Datei enthält Gesundheitsdaten → Dataset-Rechte restriktiv halten,
  Snapshots/Backups verschlüsselt ablegen (verschlüsseltes Backup-Ziel oder
  verschlüsseltes Eltern-Dataset).
- Aktualisierungen nur über geprüfte Image-Tags (kein `latest` im Produktivbetrieb,
  besser feste Versionsnummern).

---

## 11. Anhang – Umgebungsvariablen

| Variable | Default | Bedeutung |
|---|---|---|
| `BLUTDRUCK_PORT` | `443` | Port im Container (Gunicorn-Bind) |
| `BLUTDRUCK_DB_PATH` | `$BLUTDRUCK_DATA_DIR/blutdruck.db` | Pfad der SQLite-Datei |
| `BLUTDRUCK_DATA_DIR` | `/app/data` | Datenverzeichnis (Basis für den DB-Default) |
| `BLUTDRUCK_CERT_DIR` | `/app/certs` | Verzeichnis für `cert.pem`/`key.pem` |
| `BLUTDRUCK_CERT_CN` | `blutdruck-app.local` | Common Name des selbstsignierten Zertifikats |
| `BLUTDRUCK_CERT_DAYS` | `825` | Gültigkeit in Tagen |
| `GUNICORN_WORKERS` | `2` | Anzahl Worker-Prozesse |
| `GUNICORN_THREADS` | `4` | Threads je Worker |
| `TZ` | – | Zeitzone des Containers (nur Logs/Anzeige; Zeitstempel in der DB sind UTC) |

**Ressourcenbedarf:** ~120 MB RAM im Leerlauf, < 1 GB Plattenplatz inklusive
Zertifikaten; 1 CPU und 512 MB Speicherlimit genügen für eine Familie deutlich.
