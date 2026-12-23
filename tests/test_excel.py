import io
from datetime import date, datetime, time

import pytest
from openpyxl import Workbook, load_workbook

from app import create_app
from app.excel_io import EXPORT_HEADERS, HEADERS, XLSX_MIME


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


def make_workbook(rows, headers=HEADERS):
    wb = Workbook()
    ws = wb.active
    ws.title = "Messwerte"
    ws.append(list(headers))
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
    assert HEADERS[-1] == "nv"
    assert "Anleitung" in wb.sheetnames


def test_export_measurements(client):
    person = make_person(client)
    m1 = make_measurement(
        client, person["id"], zeitpunkt="2026-11-20T08:15:00+01:00", beschwerden="Flimmern"
    )
    m2 = make_measurement(client, person["id"], sys=140, dia=90, puls=70, nv=1)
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
    # Export haengt die Spalte 'hinweis' an (Konflikt-Markierung, beim Import ignoriert)
    assert rows[0] == EXPORT_HEADERS
    body = rows[1:]
    assert len(body) == 3
    first = body[0]
    assert first[0] == datetime(2026, 11, 20)
    assert first[1] == time(7, 15)
    assert first[2] == 128 and first[3] == 82 and first[4] == 64
    assert first[5] == "Flimmern" and first[9] == 1 and first[10] is None
    intake_row = body[1]
    assert intake_row[2] is None and intake_row[3] is None
    assert intake_row[6] == "Ramipril 5 mg" and intake_row[7] == 1 and intake_row[8] == "Tablette"
    assert body[2][2] == 140 and body[2][3] == 90
    assert body[2][10] == "X"
    assert wb["Info"]["B1"].value == "Max Mustermann"
    assert m2["nv"] == 1


def test_export_nv_filter_and_404(client):
    person = make_person(client)
    make_measurement(client, person["id"], zeitpunkt="2026-11-01T08:00:00Z")
    make_measurement(client, person["id"], zeitpunkt="2026-11-20T08:00:00Z", nv=1)
    resp = client.get(
        f"/api/persons/{person['id']}/measurements/export.xlsx?from=2026-11-10T00:00:00Z"
    )
    assert resp.status_code == 200
    body = list(read_workbook(resp.data)["Messwerte"].iter_rows(values_only=True))[1:]
    assert len(body) == 1
    assert body[0][2] == 128 and body[0][10] == "X"
    resp = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx?nv=0")
    body = list(read_workbook(resp.data)["Messwerte"].iter_rows(values_only=True))[1:]
    assert len(body) == 1 and body[0][10] is None
    assert client.get("/api/persons/99/measurements/export.xlsx").status_code == 404
    assert (
        client.get(
            f"/api/persons/{person['id']}/measurements/export.xlsx?nv=5"
        ).status_code
        == 400
    )


def test_import_datum_zeit_and_nv(client):
    person = make_person(client)
    data = make_workbook(
        [
            [date(2026, 11, 20), time(8, 30), 128, 82, 64, "Flimmern", "Ramipril 5 mg", 1, "Tablette", 1, None],
            [None, None, None, None, None, None, "Metoprolol", 0.5, "Tablette", None, None],
            [date(2026, 11, 21), time(7, 45), 135, 85, None, None, None, None, None, 0, "x"],
            ["2026-11-22", "06:15:00", 130, 84, 60, None, None, None, None, 1, "X"],
        ]
    )
    resp = post_import(client, person["id"], data)
    assert resp.status_code == 201, resp.get_json()
    body = resp.get_json()
    assert body["imported"] == 3
    assert body["intakes"] == 2
    assert body["skipped"] == []

    measurements = client.get(f"/api/persons/{person['id']}/measurements").get_json()
    assert len(measurements) == 3
    first = next(m for m in measurements if m["sys"] == 128)
    assert first["zeitpunkt"] == "2026-11-20T08:30:00Z"
    assert first["beschwerden"] == "Flimmern"
    assert first["nv"] == 0
    intakes = client.get(f"/api/measurements/{first['id']}/intakes").get_json()
    assert {i["medikament"] for i in intakes} == {"Ramipril 5 mg", "Metoprolol"}
    second = next(m for m in measurements if m["sys"] == 135)
    assert second["aktiv"] == 0
    assert second["nv"] == 1
    assert second["zeitpunkt"] == "2026-11-21T07:45:00Z"
    third = next(m for m in measurements if m["sys"] == 130)
    assert third["zeitpunkt"] == "2026-11-22T06:15:00Z"
    assert third["nv"] == 1


def test_import_legacy_zeitpunkt_column(client):
    person = make_person(client)
    legacy_headers = ("zeitpunkt", "sys", "dia", "puls", "beschwerden", "medikament", "anzahl", "typ", "aktiv", "nv")
    data = make_workbook(
        [["2026-11-20T08:30:00+01:00", 128, 82, 64, None, None, None, None, 1, None]],
        headers=legacy_headers,
    )
    resp = post_import(client, person["id"], data)
    assert resp.status_code == 201, resp.get_json()
    assert resp.get_json()["imported"] == 1
    m = client.get(f"/api/persons/{person['id']}/measurements").get_json()[0]
    assert m["zeitpunkt"] == "2026-11-20T07:30:00Z"


def test_import_defaults_to_import_time_without_datum(client):
    person = make_person(client)
    data = make_workbook([[None, None, 120, 80, None, None, None, None, None, None]])
    resp = post_import(client, person["id"], data)
    assert resp.status_code == 201
    m = client.get(f"/api/persons/{person['id']}/measurements").get_json()[0]
    assert m["zeitpunkt"].endswith("Z")
    assert m["nv"] == 0


def test_import_skips_invalid_rows(client):
    person = make_person(client)
    data = make_workbook(
        [
            [None, None, None, None, None, None, "Metoprolol", 1, None, None, None],
            [date(2026, 11, 20), time(8, 30), 120, 130, None, None, None, None, None, None],
            [date(2026, 11, 20), time(8, 31), 120, 80, 500, None, None, None, None, None],
            [date(2999, 1, 1), time(0, 0), 120, 80, None, None, None, None, None, None],
            [None, time(8, 32), 125, 81, None, None, None, None, None, None],
            [date(2026, 11, 20), time(8, 33), 125, 81, 60, None, None, None, None, "q"],
            [date(2026, 11, 20), time(8, 34), 125, 81, 60, None, None, None, None, None],
        ]
    )
    resp = post_import(client, person["id"], data)
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["imported"] == 1
    assert body["intakes"] == 0
    skipped_rows = [entry["row"] for entry in body["skipped"]]
    assert skipped_rows == [2, 3, 4, 5, 6, 7]


def test_import_all_rows_invalid(client):
    person = make_person(client)
    data = make_workbook([[date(2026, 11, 20), time(8, 30), 120, 130, None, None, None, None, None, None]])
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


def test_nv_excluded_from_analysis(client):
    person = make_person(client)
    make_measurement(client, person["id"], sys=120, dia=80, puls=60)
    make_measurement(client, person["id"], sys=180, dia=110, puls=90, nv=1)
    summary = client.get(
        f"/api/persons/{person['id']}/analysis/summary?from=2000-01-01T00:00:00Z&to=2999-01-01T00:00:00Z"
    ).get_json()
    assert summary["count"] == 1
    assert summary["sys"]["mean"] == 120
    hist = client.get(
        f"/api/persons/{person['id']}/analysis/histogram?from=2000-01-01T00:00:00Z&to=2999-01-01T00:00:00Z"
    ).get_json()
    assert hist["count"] == 1
    ts = client.get(
        f"/api/persons/{person['id']}/analysis/timeseries?from=2000-01-01T00:00:00Z&to=2999-01-01T00:00:00Z"
    ).get_json()
    assert ts["count"] == 1
    assert len(ts["points"]) == 1


def test_export_import_roundtrip(client):
    person = make_person(client)
    m = make_measurement(client, person["id"], zeitpunkt="2026-11-20T08:15:00Z", puls=66)
    make_measurement(client, person["id"], sys=150, dia=95, zeitpunkt="2026-11-21T08:15:00Z", nv=1)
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
    assert body["imported"] == 2
    assert body["intakes"] == 1
    assert body["skipped"] == []
    measurements = client.get(f"/api/persons/{other['id']}/measurements").get_json()
    assert len(measurements) == 2
    first = next(mm for mm in measurements if mm["sys"] == 128)
    assert first["zeitpunkt"] == "2026-11-20T08:15:00Z"
    assert first["puls"] == 66
    assert first["nv"] == 0
    nv_measurement = next(mm for mm in measurements if mm["sys"] == 150)
    assert nv_measurement["nv"] == 1
    intakes = client.get(f"/api/measurements/{first['id']}/intakes").get_json()
    assert intakes[0]["medikament"] == "Ramipril 5 mg"
    assert intakes[0]["anzahl"] == 2
