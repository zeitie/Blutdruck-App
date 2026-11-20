import sqlite3

import pytest

from app import create_app


@pytest.fixture
def app(tmp_path):
    return create_app({"DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


def make_person(client):
    resp = client.post(
        "/api/persons", json={"nachname": "Mustermann", "vorname": "Max"}
    )
    assert resp.status_code == 201
    return resp.get_json()


def make_measurement(client, person_id, **overrides):
    payload = {"sys": 128, "dia": 82, "puls": 64}
    payload.update(overrides)
    resp = client.post(f"/api/persons/{person_id}/measurements", json=payload)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def age_measurement(app, measurement_id, hours):
    conn = sqlite3.connect(app.config["DATABASE"])
    try:
        conn.execute(
            "UPDATE measurements SET created_at = datetime('now', ?) WHERE id=?",
            (f"-{hours} hours", measurement_id),
        )
        conn.commit()
    finally:
        conn.close()


def test_create_measurement(client):
    person = make_person(client)
    m = make_measurement(
        client, person["id"], beschwerden="leichtes Flimmern", zeitpunkt="2026-11-20T08:15:00+01:00"
    )
    assert m["person_id"] == person["id"]
    assert m["sys"] == 128 and m["dia"] == 82 and m["puls"] == 64
    assert m["aktiv"] == 1
    assert m["editable"] is True
    assert m["zeitpunkt"] == "2026-11-20T07:15:00Z"
    assert "editable_until" in m


def test_create_measurement_validation(client):
    person = make_person(client)
    base = f"/api/persons/{person['id']}/measurements"
    assert client.post(base, json={"dia": 80}).status_code == 400
    assert client.post(base, json={"sys": 120, "dia": 130}).status_code == 400
    assert client.post(base, json={"sys": 10, "dia": 5}).status_code == 400
    assert client.post(base, json={"sys": 120, "dia": 80, "puls": 500}).status_code == 400
    assert (
        client.post(base, json={"sys": 120, "dia": 80, "zeitpunkt": "kein-datum"}).status_code
        == 400
    )
    assert (
        client.post(
            base, json={"sys": 120, "dia": 80, "zeitpunkt": "2999-01-01T00:00:00Z"}
        ).status_code
        == 400
    )
    assert client.post(base, json={"sys": 120, "dia": 80, "hack": 1}).status_code == 400
    assert client.post("/api/persons/99/measurements", json={"sys": 120, "dia": 80}).status_code == 404


def test_list_measurements_filters(client):
    person = make_person(client)
    m1 = make_measurement(client, person["id"], zeitpunkt="2026-11-18T08:00:00Z")
    m2 = make_measurement(client, person["id"], zeitpunkt="2026-11-20T08:00:00Z")
    client.put(f"/api/measurements/{m1['id']}", json={"aktiv": 0})

    all_rows = client.get(f"/api/persons/{person['id']}/measurements").get_json()
    assert [r["id"] for r in all_rows] == [m2["id"], m1["id"]]

    active = client.get(
        f"/api/persons/{person['id']}/measurements?aktiv=1"
    ).get_json()
    assert [r["id"] for r in active] == [m2["id"]]

    from_rows = client.get(
        f"/api/persons/{person['id']}/measurements?from=2026-11-19T00:00:00Z"
    ).get_json()
    assert [r["id"] for r in from_rows] == [m2["id"]]

    to_rows = client.get(
        f"/api/persons/{person['id']}/measurements?to=2026-11-19T00:00:00Z&aktiv=all"
    ).get_json()
    assert [r["id"] for r in to_rows] == [m1["id"]]

    assert (
        client.get(f"/api/persons/{person['id']}/measurements?aktiv=9").status_code == 400
    )
    assert (
        client.get(f"/api/persons/{person['id']}/measurements?from=bla").status_code == 400
    )
    assert client.get("/api/persons/99/measurements").status_code == 404


def test_update_and_deactivate_within_24h(client):
    person = make_person(client)
    m = make_measurement(client, person["id"])
    resp = client.put(
        f"/api/measurements/{m['id']}", json={"sys": 135, "beschwerden": "Flimmern", "aktiv": 0}
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["sys"] == 135
    assert body["dia"] == 82
    assert body["aktiv"] == 0
    assert body["editable"] is True
    resp = client.put(f"/api/measurements/{m['id']}", json={"aktiv": 1})
    assert resp.get_json()["aktiv"] == 1
    assert client.put(f"/api/measurements/{m['id']}", json={}).status_code == 400
    assert client.put("/api/measurements/99", json={"sys": 120}).status_code == 404


def test_24h_rule_blocks_edit_delete_and_intakes(app, client):
    person = make_person(client)
    m = make_measurement(client, person["id"])
    intake = client.post(
        f"/api/measurements/{m['id']}/intakes",
        json={"medikament": "Ramipril", "anzahl": 1, "typ": "Tablette"},
    )
    assert intake.status_code == 201
    intake_id = intake.get_json()["id"]

    age_measurement(app, m["id"], 25)

    resp = client.get(f"/api/measurements/{m['id']}")
    assert resp.status_code == 200
    assert resp.get_json()["editable"] is False
    assert "editable_until" in resp.get_json()

    resp = client.put(f"/api/measurements/{m['id']}", json={"sys": 140})
    assert resp.status_code == 403
    assert "24" in resp.get_json()["error"]
    assert "editable_until" in resp.get_json()

    assert client.put(f"/api/measurements/{m['id']}", json={"aktiv": 0}).status_code == 403
    assert client.delete(f"/api/measurements/{m['id']}").status_code == 403
    assert (
        client.post(
            f"/api/measurements/{m['id']}/intakes", json={"medikament": "X"}
        ).status_code
        == 403
    )
    assert client.put(f"/api/intakes/{intake_id}", json={"anzahl": 2}).status_code == 403
    assert client.delete(f"/api/intakes/{intake_id}").status_code == 403

    body = client.get(f"/api/measurements/{m['id']}").get_json()
    assert body["sys"] == 128
    assert client.get(f"/api/measurements/{m['id']}/intakes").get_json()[0]["id"] == intake_id


def test_delete_measurement_cascades_intakes(client):
    person = make_person(client)
    m = make_measurement(client, person["id"])
    intake = client.post(
        f"/api/measurements/{m['id']}/intakes", json={"medikament": "Ramipril"}
    )
    intake_id = intake.get_json()["id"]
    assert client.delete(f"/api/measurements/{m['id']}").status_code == 204
    assert client.get(f"/api/measurements/{m['id']}").status_code == 404
    assert client.get(f"/api/intakes/{intake_id}").status_code == 404


def test_intake_crud_within_24h(client):
    person = make_person(client)
    m = make_measurement(client, person["id"])
    resp = client.post(
        f"/api/measurements/{m['id']}/intakes",
        json={"medikament": "Ramipril", "anzahl": 1, "typ": "Tablette"},
    )
    assert resp.status_code == 201
    intake = resp.get_json()
    assert intake["measurement_id"] == m["id"]

    rows = client.get(f"/api/measurements/{m['id']}/intakes").get_json()
    assert len(rows) == 1 and rows[0]["medikament"] == "Ramipril"

    resp = client.put(f"/api/intakes/{intake['id']}", json={"anzahl": 2})
    assert resp.status_code == 200
    assert resp.get_json()["anzahl"] == 2

    assert client.delete(f"/api/intakes/{intake['id']}").status_code == 204
    assert client.get(f"/api/intakes/{intake['id']}").status_code == 404


def test_intake_validation_and_404(client):
    person = make_person(client)
    m = make_measurement(client, person["id"])
    assert (
        client.post(f"/api/measurements/{m['id']}/intakes", json={"medikament": " "}).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/measurements/{m['id']}/intakes",
            json={"medikament": "X", "anzahl": -1},
        ).status_code
        == 400
    )
    assert (
        client.post("/api/measurements/99/intakes", json={"medikament": "X"}).status_code
        == 404
    )
    assert client.get("/api/measurements/99/intakes").status_code == 404
    assert client.put("/api/intakes/99", json={"anzahl": 1}).status_code == 404
    assert client.delete("/api/intakes/99").status_code == 404
