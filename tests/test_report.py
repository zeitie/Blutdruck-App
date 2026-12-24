import zlib
from datetime import datetime, timedelta, timezone

import pytest

from app import create_app
from app.report_pdf import build_report


@pytest.fixture
def app(tmp_path):
    return create_app({"DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


def iso_days_ago(days):
    moment = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    return moment.replace(hour=8, minute=0, second=0).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def person(client):
    response = client.post(
        "/api/persons",
        json={
            "nachname": "Mustermann",
            "vorname": "Max",
            "geburtsjahr": 1962,
            "hausarzt_name": "Dr. Beispiel",
        },
    )
    assert response.status_code == 201
    return response.get_json()


@pytest.fixture
def messungen(client, person):
    person_id = person["id"]
    for sys_v, dia_v, puls, days in (
        (118, 78, 62, 5),
        (132, 86, 71, 4),
        (152, 96, 80, 3),
        (88, 58, 55, 2),
        (170, 104, 88, 1),
    ):
        response = client.post(
            f"/api/persons/{person_id}/measurements",
            json={
                "sys": sys_v,
                "dia": dia_v,
                "puls": puls,
                "zeitpunkt": iso_days_ago(days),
                "beschwerden": "Testnotiz",
            },
        )
        assert response.status_code == 201
    return person_id


def pdf_text(pdf_bytes):
    """Dekodiert die Inhaltsstroeme eines PDFs (zlib-komprimiert)."""
    text = pdf_bytes.decode("latin-1")
    chunks = []
    position = 0
    while True:
        start = text.find("stream", position)
        if start == -1:
            break
        end = text.find("endstream", start)
        if end == -1:
            break
        # Nur fuehrende Zeilenumbrueche entfernen: zlib-Daten duerfen mit
        # 0x0a/0x0d enden, ein strip() wuerde sie abschneiden.
        raw = text[start + len("stream") : end].lstrip("\r\n")
        try:
            chunks.append(
                zlib.decompressobj().decompress(raw.encode("latin-1")).decode("latin-1")
            )
        except zlib.error:
            chunks.append(raw)
        position = end + len("endstream")
    return "\n".join(chunks)


def test_by_stufe_gruppiert_und_zaehlt(client, messungen):
    response = client.get(f"/api/persons/{messungen}/analysis/by-stufe")
    assert response.status_code == 200
    data = response.get_json()

    assert data["count"] == 5
    counts = {entry["label"]: entry["count"] for entry in data["stufen"]}
    assert counts["sehr niedrig"] == 1
    assert counts["niedrig"] == 0
    assert counts["normal"] == 1
    assert counts["hochnormal"] == 1
    assert counts["hoch (Grad 1)"] == 1
    assert counts["sehr hoch (Grad 2+)"] == 1
    assert sum(counts.values()) == 5

    hoch = next(entry for entry in data["stufen"] if entry["label"] == "hoch (Grad 1)")
    assert hoch["sys"]["min"] == 152
    assert hoch["sys"]["max"] == 152
    assert hoch["dia"]["mean"] == 96.0

    assert data["gesamt"]["sys"]["min"] == 88
    assert data["gesamt"]["sys"]["max"] == 170


def test_by_stufe_alle_stufen_vorhanden(client, messungen):
    data = client.get(f"/api/persons/{messungen}/analysis/by-stufe").get_json()
    assert [entry["key"] for entry in data["stufen"]] == [
        "sehr_niedrig",
        "niedrig",
        "normal",
        "hochnormal",
        "hoch",
        "sehr_hoch",
    ]


def test_by_stufe_unbekannte_person(client):
    assert client.get("/api/persons/999/analysis/by-stufe").status_code == 404


def test_by_stufe_zeitraum_filtert(client, messungen):
    # Messungen sind absteigend sortiert: [170 (1 Tag), 88 (2 Tage), ...]
    rows = client.get(f"/api/persons/{messungen}/measurements").get_json()
    params = {"to": rows[1]["zeitpunkt"]}
    response = client.get(f"/api/persons/{messungen}/analysis/by-stufe", query_string=params)
    assert response.status_code == 200
    data = response.get_json()
    assert data["count"] == 4
    assert data["gesamt"]["sys"]["min"] == 88
    assert data["gesamt"]["sys"]["max"] == 152


def test_pdf_enthaelt_alle_teile(client, messungen):
    response = client.get(f"/api/persons/{messungen}/report.pdf")
    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert "attachment" in response.headers["Content-Disposition"]

    pdf = response.get_data()
    assert pdf.startswith(b"%PDF-1.")

    text = pdf_text(pdf)
    assert "Blutdruck-Protokoll" in text
    assert "Mustermann" in text
    assert "Kennzahlen im Zeitraum" in text
    assert "Statistik nach Blutdruckbereichen" in text
    assert "Verlauf im Zeitraum" in text
    assert "Pulsverlauf" in text
    assert "Ø" in text
    assert "Einzelwerte" in text


def test_pdf_bereiche_von_sehr_hoch_nach_sehr_niedrig(client, messungen):
    """Anzeige: sehr hoch oben, sehr niedrig unten."""
    text = pdf_text(client.get(f"/api/persons/{messungen}/report.pdf?parts=stats").get_data())
    # Nur die Tabelle betrachten (der Bereich steht auch in den Kennzahlen davor).
    text = text[text.find("Statistik nach Blutdruckbereichen") :]
    # Klammern sind im PDF-Textstrom escaped, daher ohne Klammern suchen.
    positionen = {
        label: text.find(label)
        for label in ("Grad 2+", "Grad 1", "hochnormal", "sehr niedrig")
    }
    assert all(position >= 0 for position in positionen.values()), positionen
    assert (
        positionen["Grad 2+"]
        < positionen["Grad 1"]
        < positionen["hochnormal"]
        < positionen["sehr niedrig"]
    )
    normal = text.find("normal", positionen["hochnormal"] + len("hochnormal"))
    assert positionen["hochnormal"] < normal < positionen["sehr niedrig"]


def test_pdf_ohne_puls_kein_pulsdiagramm(client, person):
    """Ohne Pulswerte entfaellt das Pulsdiagramm."""
    for sys_v, dia_v in ((120, 80), (130, 85)):
        response = client.post(
            f"/api/persons/{person['id']}/measurements",
            json={"sys": sys_v, "dia": dia_v, "zeitpunkt": iso_days_ago(3)},
        )
        assert response.status_code == 201
    text = pdf_text(client.get(f"/api/persons/{person['id']}/report.pdf?parts=chart").get_data())
    assert "Verlauf im Zeitraum" in text
    assert "Pulsverlauf" not in text


def test_pdf_teile_auswaehlbar(client, messungen):
    nur_werte = client.get(f"/api/persons/{messungen}/report.pdf?parts=values")
    assert nur_werte.status_code == 200
    text = pdf_text(nur_werte.get_data())
    assert "Einzelwerte" in text
    assert "Statistik nach Blutdruckbereichen" not in text
    assert "Verlauf im Zeitraum" not in text

    nur_chart = client.get(f"/api/persons/{messungen}/report.pdf?parts=chart")
    text = pdf_text(nur_chart.get_data())
    assert "Verlauf im Zeitraum" in text
    assert "Pulsverlauf" in text
    assert "Kennzahlen im Zeitraum" not in text
    assert "Statistik nach Blutdruckbereichen" not in text


def test_pdf_parts_validierung(client, messungen):
    response = client.get(f"/api/persons/{messungen}/report.pdf?parts=unfug")
    assert response.status_code == 400
    assert "error" in response.get_json()


def test_pdf_unbekannte_person(client):
    assert client.get("/api/persons/999/report.pdf").status_code == 404


def test_pdf_ohne_messungen(client, person):
    response = client.get(f"/api/persons/{person['id']}/report.pdf")
    assert response.status_code == 200
    text = pdf_text(response.get_data())
    assert "keine gueltigen Messungen" in text


def test_pdf_dateiname_enthaelt_person(client, messungen):
    response = client.get(f"/api/persons/{messungen}/report.pdf")
    assert "blutdruck-Max-Mustermann" in response.headers["Content-Disposition"]


def test_build_report_mit_leeren_messungen(person):
    pdf = build_report(person, [], datetime(2026, 1, 1), datetime(2026, 1, 31))
    assert pdf.startswith(b"%PDF-1.")
    assert b"Blutdruck-Protokoll" in pdf or b"keine" in pdf


def test_pdf_markiert_konflikte(client, person):
    zeitpunkt = "2026-12-17T08:15:00Z"
    for sys_v, dia_v in ((129, 81), (140, 90)):
        response = client.post(
            f"/api/persons/{person['id']}/measurements",
            json={"sys": sys_v, "dia": dia_v, "zeitpunkt": zeitpunkt},
        )
        assert response.status_code == 201

    pdf = client.get(f"/api/persons/{person['id']}/report.pdf?parts=values")
    text = pdf_text(pdf.get_data())
    assert "Hinweis" in text
    assert text.count("Konflikt") >= 2

    # Einzelmessung ohne Zweitwert bleibt ohne Markierung
    client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 120, "dia": 80, "zeitpunkt": "2026-12-18T08:15:00Z"},
    )
    text = pdf_text(
        client.get(f"/api/persons/{person['id']}/report.pdf?parts=values").get_data()
    )
    assert text.count("Konflikt") >= 2


def test_pdf_fusszeile_enthaelt_poc_hinweis(client, messungen):
    """Der PoC-Hinweis steht auf jeder PDF-Seite in der Fusszeile."""
    pdf = client.get(f"/api/persons/{messungen}/report.pdf")
    assert pdf.status_code == 200
    text = pdf_text(pdf.get_data())
    assert "Proof of Concept" in text
    assert "keine Sicherheitsmassnahmen" in text
