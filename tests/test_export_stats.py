import io

import pytest
from openpyxl import load_workbook

from app import create_app
from app.excel_io import XLSX_MIME


@pytest.fixture
def app(tmp_path):
    return create_app({"DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def person(client):
    response = client.post(
        "/api/persons",
        json={"nachname": "Mustermann", "vorname": "Erika", "geburtsjahr": 1958},
    )
    assert response.status_code == 201
    return response.get_json()


def make_measurement(client, person_id, *, sys_v=128, dia_v=82, puls=64, zeitpunkt=None, nv=0):
    payload = {"sys": sys_v, "dia": dia_v, "puls": puls, "nv": nv}
    if zeitpunkt:
        payload["zeitpunkt"] = zeitpunkt
    response = client.post(f"/api/persons/{person_id}/measurements", json=payload)
    assert response.status_code == 201
    return response.get_json()


def sheet_rows(sheet):
    return [list(row) for row in sheet.iter_rows(values_only=True)]


def find_row(rows, first_cell):
    for index, row in enumerate(rows):
        if row and row[0] == first_cell:
            return index, row
    raise AssertionError(f"Zeile '{first_cell}' nicht gefunden in {rows}")


def test_export_enthaelt_zwei_blaetter_plus_info(client, person):
    make_measurement(client, person["id"])
    response = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx")
    assert response.status_code == 200
    assert response.headers["Content-Type"] == XLSX_MIME
    workbook = load_workbook(io.BytesIO(response.data))
    assert workbook.sheetnames == ["Messwerte", "Info", "Statistik"]


def test_statistik_blatt_kennzahlen_bereiche_und_gesamt(client, person):
    make_measurement(client, person["id"], sys_v=118, dia_v=78, puls=62, zeitpunkt="2026-12-01T08:00:00Z")
    make_measurement(client, person["id"], sys_v=132, dia_v=86, puls=70, zeitpunkt="2026-12-02T08:00:00Z")
    make_measurement(client, person["id"], sys_v=166, dia_v=101, puls=86, zeitpunkt="2026-12-03T08:00:00Z")

    response = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx?parts=stats")
    assert response.status_code == 200

    workbook = load_workbook(io.BytesIO(response.data))
    assert workbook.sheetnames == ["Statistik"]
    rows = sheet_rows(workbook["Statistik"])

    _, kopf = find_row(rows, "Person")
    assert kopf[1] == "Erika Mustermann"
    _, zeitraum = find_row(rows, "Zeitraum")
    assert zeitraum[1] == "alle Messwerte"
    _, anzahl = find_row(rows, "Messungen im Zeitraum")
    assert anzahl[1] == 3

    # Kennzahlen
    _, sys_row = find_row(rows, "Systolisch")
    assert sys_row[1] == 118 and sys_row[2] == 166
    assert round(sys_row[3], 1) == 138.7
    assert sys_row[4] == 3

    # Bereiche: von sehr hoch (oben) nach sehr niedrig (unten)
    index_hoch, hoch = find_row(rows, "sehr hoch (Grad 2+)")
    index_hoch1, hoch1 = find_row(rows, "hoch (Grad 1)")
    index_hochnormal, hochnormal = find_row(rows, "hochnormal")
    index_normal, normal = find_row(rows, "normal")
    index_niedrig, niedrig = find_row(rows, "sehr niedrig")
    assert index_hoch < index_hoch1 < index_hochnormal < index_normal < index_niedrig
    # 166/101 -> sehr hoch, 132/86 -> hochnormal, 118/78 -> normal
    assert hoch[1] == 1 and hoch1[1] == 0
    assert hochnormal[1] == 1
    assert normal[1] == 1

    # Kopfzeile der Bereichstabelle
    header_row = rows[index_hoch - 1]
    assert header_row[:3] == ["Bereich", "n", "Anteil %"]
    assert header_row[3:6] == ["Sys Min", "Sys Ø", "Sys Max"]

    assert normal[2] == round(100 / 3, 1)
    assert hochnormal[2] == round(100 / 3, 1)
    assert normal[3] == 118 and normal[5] == 118
    assert hochnormal[3] == 132 and hochnormal[5] == 132

    # Gesamt-Zeile direkt aus den Einzelwerten
    index_gesamt, gesamt = find_row(rows, "Gesamt")
    assert index_gesamt == index_niedrig + 1
    assert gesamt[1] == 3
    assert gesamt[3] == 118 and gesamt[5] == 166
    assert round(gesamt[4], 1) == 138.7
    assert round(gesamt[9], 1) == 72.7


def test_statistik_gesamt_ist_mittel_der_einzelwerte(client, person):
    """Das Mittel der Bereiche darf nicht als Gesamt verwendet werden."""
    make_measurement(client, person["id"], sys_v=120, dia_v=80, zeitpunkt="2026-12-01T08:00:00Z")
    make_measurement(client, person["id"], sys_v=120, dia_v=80, zeitpunkt="2026-12-02T08:00:00Z")
    make_measurement(client, person["id"], sys_v=180, dia_v=100, zeitpunkt="2026-12-03T08:00:00Z")

    response = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx?parts=stats")
    rows = sheet_rows(load_workbook(io.BytesIO(response.data))["Statistik"])
    _, gesamt = find_row(rows, "Gesamt")
    assert round(gesamt[4], 1) == 140.0

    header_index = next(
        index for index, row in enumerate(rows) if row and row[0] == "Bereich"
    )
    index_gesamt, gesamt_row = find_row(rows, "Gesamt")
    anteile = [row[2] for row in rows[header_index + 1 : index_gesamt]]
    assert round(sum(anteile), 1) == 100.0


def test_export_teile_auswaehlbar(client, person):
    make_measurement(client, person["id"])

    nur_werte = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx?parts=values")
    assert nur_werte.status_code == 200
    workbook = load_workbook(io.BytesIO(nur_werte.data))
    assert workbook.sheetnames == ["Messwerte", "Info"]

    alles = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx?parts=values,stats")
    assert load_workbook(io.BytesIO(alles.data)).sheetnames == ["Messwerte", "Info", "Statistik"]

    ungueltig = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx?parts=unfug")
    assert ungueltig.status_code == 400
    assert "parts" in ungueltig.get_json()["error"]


def test_export_stats_ignoriert_nv_und_inaktive(client, person):
    make_measurement(client, person["id"], sys_v=120, dia_v=80)
    make_measurement(client, person["id"], sys_v=200, dia_v=120, nv=1)
    make_measurement(client, person["id"], sys_v=190, dia_v=110, zeitpunkt="2026-12-05T08:00:00Z")
    rows = sheet_rows(
        load_workbook(
            io.BytesIO(
                client.get(f"/api/persons/{person['id']}/measurements/export.xlsx?parts=stats").data
            )
        )["Statistik"]
    )
    _, gesamt = find_row(rows, "Gesamt")
    assert gesamt[1] == 2
    assert gesamt[5] == 190


def test_export_zeitraum_label_aus_filter(client, person):
    make_measurement(client, person["id"], zeitpunkt="2026-12-01T08:00:00Z")
    response = client.get(
        f"/api/persons/{person['id']}/measurements/export.xlsx?parts=stats"
        "&from=2026-12-01T00:00:00Z&to=2026-12-31T23:59:59Z"
    )
    rows = sheet_rows(load_workbook(io.BytesIO(response.data))["Statistik"])
    _, zeitraum = find_row(rows, "Zeitraum")
    assert zeitraum[1] == "01.12.2026 bis 31.12.2026 (UTC)"


def test_excel_markiert_konflikte(client, person):
    zeitpunkt = "2026-12-17T08:15:00Z"
    client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 129, "dia": 81, "zeitpunkt": zeitpunkt},
    )
    client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 140, "dia": 90, "zeitpunkt": zeitpunkt},
    )
    client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 120, "dia": 80, "zeitpunkt": "2026-12-18T08:15:00Z"},
    )

    response = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx?parts=values")
    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data))
    sheet = workbook["Messwerte"]

    header = [cell.value for cell in sheet[1]]
    assert header[-1] == "hinweis"
    hinweis_spalte = header.index("hinweis") + 1

    gefuellt = {}
    for row_index in range(2, sheet.max_row + 1):
        cell = sheet.cell(row=row_index, column=1)
        farbe = cell.fill.start_color.rgb if cell.fill and cell.fill.start_color else None
        if farbe in (None, "00000000"):
            farbe = None
        gefuellt[sheet.cell(row=row_index, column=3).value] = (
            sheet.cell(row=row_index, column=hinweis_spalte).value,
            farbe,
        )

    assert gefuellt[129] == ("Konflikt", "00FFF4DE")
    assert gefuellt[140] == ("Konflikt", "00FFF4DE")
    assert gefuellt[120] == (None, None)


def test_excel_export_bleibt_importierbar(client, person):
    zeitpunkt = "2026-12-17T08:15:00Z"
    for sys_v, dia_v in ((129, 81), (140, 90)):
        client.post(
            f"/api/persons/{person['id']}/measurements",
            json={"sys": sys_v, "dia": dia_v, "zeitpunkt": zeitpunkt},
        )
    export = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx")
    anderes = client.post(
        "/api/persons", json={"nachname": "Zweit", "vorname": "Person"}
    ).get_json()
    response = client.post(
        f"/api/persons/{anderes['id']}/measurements/import",
        data={"file": (io.BytesIO(export.data), "export.xlsx")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 201
    assert response.get_json()["imported"] == 2
