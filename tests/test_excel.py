import io

import pytest
from openpyxl import Workbook, load_workbook

from app import create_app
from app.excel_io import HEADERS, XLSX_MIME


@pytest.fixture
def app(tmp_path):
    return create_app({"DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


def make_person(client, **overrides):
    payload = {"nachname": "Mustermann", "vorname": "Max"}
    payload.update(overrides)
    resp = client.post("/api/persons", json=payload)
    assert resp.status_code == 201
    return resp.get_json()


def make_measurement(client, person_id, **overrides):
    payload = {"sys": 128, "dia": 82, "puls": 64}
    payload.update(overrides)
    resp = client.post(f"/api/persons/{person_id}/measurements", json=payload)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def make_workbook(rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Messwerte"
    ws.append(list(HEADERS))
    for row in rows:
        ws.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def post_import(client, person_id, data, filename="messwerte.xlsx"):
    return client.post(
        f"/api/persons/{person_id}/measurements/import",
        data={"file": (io.BytesIO(data), filename)},
        content_type="multipart/form-data",
    )


def read_workbook(data):
    return load_workbook(io.BytesIO(data), read_only=True, data_only=True)


def test_template_download(client):
    resp = client.get("/downloads/blutdruck-vorlage.xlsx")
    assert resp.status_code == 200
    assert resp.headers["Content-Type"] == XLSX_MIME
    assert "blutdruck-vorlage.xlsx" in resp.headers["Content-Disposition"]
    assert resp.data[:2] == b"PK"
    wb = read_workbook(resp.data)
    ws = wb["Messwerte"]
    assert next(ws.iter_rows(values_only=True)) == HEADERS
    assert "Anleitung" in wb.sheetnames


def test_export_measurements(client):
    person = make_person(client)
    m1 = make_measurement(
        client, person["id"], zeitpunkt="2026-11-20T08:15:00+01:00", beschwerden="Flimmern"
    )
    m2 = make_measurement(client, person["id"], sys=140, dia=90, puls=70)
    resp = client.post(
        f"/api/measurements/{m1['id']}/intakes",
        json={"medikament": "Ramipril 5 mg", "anzahl": 1, "typ": "Tablette"},
    )
    assert resp.status_code == 201

    resp = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx")
    assert resp.status_code == 200
    assert resp.headers["Content-Type"] == XLSX_MIME
    assert "attachment" in resp.headers["Content-Disposition"]
    wb = read_workbook(resp.data)
    ws = wb["Messwerte"]
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == HEADERS
    body = rows[1:]
    assert len(body) == 3
    first = body[0]
    assert first[0] == "2026-11-20T07:15:00Z"
    assert first[1] == 128 and first[2] == 82 and first[3] == 64
    assert first[4] == "Flimmern" and first[8] == 1
    intake_row = body[1]
    assert intake_row[1] is None and intake_row[2] is None
    assert intake_row[5] == "Ramipril 5 mg" and intake_row[6] == 1 and intake_row[7] == "Tablette"
    assert body[2][1] == 140 and body[2][2] == 90
    assert wb["Info"]["B1"].value == "Max Mustermann"
    assert m2["id"] is not None


def test_export_filters_and_404(client):
    person = make_person(client)
    make_measurement(client, person["id"], zeitpunkt="2026-11-01T08:00:00Z")
    make_measurement(client, person["id"], zeitpunkt="2026-11-20T08:00:00Z")
    resp = client.get(
        f"/api/persons/{person['id']}/measurements/export.xlsx?from=2026-11-10T00:00:00Z"
    )
    assert resp.status_code == 200
    wb = read_workbook(resp.data)
    body = list(wb["Messwerte"].iter_rows(values_only=True))[1:]
    assert len(body) == 1
    assert body[0][0] == "2026-11-20T08:00:00Z"
    assert (
        client.get("/api/persons/99/measurements/export.xlsx").status_code == 404
    )
    bad = client.get(
        f"/api/persons/{person['id']}/measurements/export.xlsx?from=kein-datum"
    )
    assert bad.status_code == 400


def test_import_valid_rows(client):
    person = make_person(client)
    data = make_workbook(
        [
            ["2026-11-20T08:30:00+01:00", 128, 82, 64, "Flimmern", "Ramipril 5 mg", 1, "Tablette", 1],
            [None, None, None, None, None, "Metoprolol", 0.5, "Tablette", None],
            ["2026-11-21 07:45", 135, 85, None, None, None, None, None, 0],
        ]
    )
    resp = post_import(client, person["id"], data)
    assert resp.status_code == 201, resp.get_json()
    body = resp.get_json()
    assert body["imported"] == 2
    assert body["intakes"] == 2
    assert body["skipped"] == []

    measurements = client.get(f"/api/persons/{person['id']}/measurements").get_json()
    assert len(measurements) == 2
    first = next(m for m in measurements if m["sys"] == 128)
    assert first["zeitpunkt"] == "2026-11-20T07:30:00Z"
    assert first["beschwerden"] == "Flimmern"
    intakes = client.get(f"/api/measurements/{first['id']}/intakes").get_json()
    assert {i["medikament"] for i in intakes} == {"Ramipril 5 mg", "Metoprolol"}
    second = next(m for m in measurements if m["sys"] == 135)
    assert second["aktiv"] == 0


def test_import_skips_invalid_rows(client):
    person = make_person(client)
    data = make_workbook(
        [
            [None, None, None, None, None, "Metoprolol", 1, None, None],
            ["2026-11-20T08:30:00Z", 120, 130, None, None, None, None, None, None],
            ["2026-11-20T08:31:00Z", 120, 80, 500, None, None, None, None, None],
            ["2999-01-01T00:00:00Z", 120, 80, None, None, None, None, None, None],
            ["2026-11-20T08:32:00Z", 125, 81, 60, None, None, None, None, None],
        ]
    )
    resp = post_import(client, person["id"], data)
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["imported"] == 1
    assert body["intakes"] == 0
    skipped_rows = [entry["row"] for entry in body["skipped"]]
    assert skipped_rows == [2, 3, 4, 5]


def test_import_all_rows_invalid(client):
    person = make_person(client)
    data = make_workbook([["2026-11-20T08:30:00Z", 120, 130, None, None, None, None, None, None]])
    resp = post_import(client, person["id"], data)
    assert resp.status_code == 400
    assert resp.get_json()["skipped"][0]["row"] == 2
    assert client.get(f"/api/persons/{person['id']}/measurements").get_json() == []


def test_import_rejects_bad_file(client):
    person = make_person(client)
    assert post_import(client, person["id"], b"kein excel").status_code == 400
    no_file = client.post(f"/api/persons/{person['id']}/measurements/import", data={})
    assert no_file.status_code == 400
    assert client.post(
        "/api/persons/99/measurements/import",
        data={"file": (io.BytesIO(make_workbook([])), "x.xlsx")},
        content_type="multipart/form-data",
    ).status_code == 404
    wrong_header = Workbook()
    wrong_header.active.append(["foo", "bar"])
    buf = io.BytesIO()
    wrong_header.save(buf)
    resp = post_import(client, person["id"], buf.getvalue())
    assert resp.status_code == 400
    assert "sys" in resp.get_json()["error"]


def test_export_import_roundtrip(client):
    person = make_person(client)
    m = make_measurement(client, person["id"], zeitpunkt="2026-11-20T08:15:00Z", puls=66)
    client.post(
        f"/api/measurements/{m['id']}/intakes",
        json={"medikament": "Ramipril 5 mg", "anzahl": 2, "typ": "Tablette"},
    )
    export = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx")
    assert export.status_code == 200

    other = make_person(client, nachname="Musterfrau", vorname="Erika")
    resp = post_import(client, other["id"], export.data, filename="export.xlsx")
    assert resp.status_code == 201, resp.get_json()
    body = resp.get_json()
    assert body["imported"] == 1
    assert body["intakes"] == 1
    measurements = client.get(f"/api/persons/{other['id']}/measurements").get_json()
    assert measurements[0]["sys"] == 128 and measurements[0]["puls"] == 66
    assert measurements[0]["zeitpunkt"] == "2026-11-20T08:15:00Z"
    intakes = client.get(
        f"/api/measurements/{measurements[0]['id']}/intakes"
    ).get_json()
    assert intakes[0]["medikament"] == "Ramipril 5 mg"
    assert intakes[0]["anzahl"] == 2
