import pytest

from app import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app({"DATABASE": str(tmp_path / "test.db")})
    return app.test_client()


def make_person(client, **overrides):
    payload = {"nachname": "Mustermann", "vorname": "Max", "geburtsjahr": 1970}
    payload.update(overrides)
    resp = client.post("/api/persons", json=payload)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def test_create_and_get_person(client):
    person = make_person(
        client, hausarzt_name="Dr. Beispiel", hausarzt_email="dr@example.org"
    )
    assert person["id"] == 1
    assert person["aktiv"] == 1
    resp = client.get(f"/api/persons/{person['id']}")
    assert resp.status_code == 200
    assert resp.get_json()["nachname"] == "Mustermann"


def test_list_persons(client):
    make_person(client, nachname="Zei", vorname="A")
    make_person(client, nachname="Alt", vorname="B")
    resp = client.get("/api/persons")
    assert resp.status_code == 200
    names = [p["nachname"] for p in resp.get_json()]
    assert names == ["Alt", "Zei"]


def test_create_person_validation(client):
    assert client.post("/api/persons", json={"vorname": "Max"}).status_code == 400
    assert (
        client.post("/api/persons", json={"nachname": " ", "vorname": "Max"}).status_code
        == 400
    )
    assert (
        client.post(
            "/api/persons", json={"nachname": "M", "vorname": "M", "geburtsjahr": 1800}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/persons",
            json={"nachname": "M", "vorname": "M", "hausarzt_email": "ungueltig"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/persons", json={"nachname": "M", "vorname": "M", "unbekannt": 1}
        ).status_code
        == 400
    )
    assert client.post("/api/persons", data="kein json").status_code == 400


def test_max_five_persons(client):
    for i in range(5):
        make_person(client, nachname=f"P{i}", vorname="V")
    resp = client.post("/api/persons", json={"nachname": "Sechste", "vorname": "X"})
    assert resp.status_code == 409
    assert "5" in resp.get_json()["error"]


def test_get_unknown_person_404(client):
    assert client.get("/api/persons/99").status_code == 404


def test_update_person_partial(client):
    person = make_person(client)
    resp = client.put(
        f"/api/persons/{person['id']}", json={"vorname": "Moritz", "aktiv": False}
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["vorname"] == "Moritz"
    assert body["nachname"] == "Mustermann"
    assert body["aktiv"] == 0
    assert client.put(f"/api/persons/{person['id']}", json={}).status_code == 400
    assert client.put("/api/persons/99", json={"vorname": "X"}).status_code == 404


def test_delete_person_cascades_medications(client):
    person = make_person(client)
    med = client.post(
        f"/api/persons/{person['id']}/medications",
        json={"name": "Ramipril", "einheit": "mg", "verordnung": "1-0-1", "bestand": 30},
    )
    assert med.status_code == 201
    med_id = med.get_json()["id"]
    resp = client.delete(f"/api/persons/{person['id']}")
    assert resp.status_code == 204
    assert client.get(f"/api/persons/{person['id']}").status_code == 404
    assert client.get(f"/api/medications/{med_id}").status_code == 404
    assert client.delete(f"/api/persons/{person['id']}").status_code == 404


def test_medication_crud(client):
    person = make_person(client)
    resp = client.post(
        f"/api/persons/{person['id']}/medications",
        json={
            "name": "Ramipril",
            "einheit": "mg",
            "verordnung": "1-0-1",
            "bestand": 30,
            "bestand_melde_schwelle": 10,
        },
    )
    assert resp.status_code == 201
    med = resp.get_json()
    assert med["person_id"] == person["id"]
    assert med["aktiv"] == 1

    resp = client.get(f"/api/persons/{person['id']}/medications")
    assert [m["name"] for m in resp.get_json()] == ["Ramipril"]

    resp = client.put(
        f"/api/medications/{med['id']}", json={"bestand": 5, "verordnung": "1-0-0"}
    )
    assert resp.status_code == 200
    assert resp.get_json()["bestand"] == 5
    assert resp.get_json()["verordnung"] == "1-0-0"

    resp = client.delete(f"/api/medications/{med['id']}")
    assert resp.status_code == 204
    assert client.get(f"/api/medications/{med['id']}").status_code == 404


def test_medication_validation_and_404(client):
    person = make_person(client)
    assert (
        client.post(f"/api/persons/{person['id']}/medications", json={"name": " "}).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/persons/{person['id']}/medications",
            json={"name": "X", "bestand": -1},
        ).status_code
        == 400
    )
    assert (
        client.post("/api/persons/99/medications", json={"name": "X"}).status_code == 404
    )
    assert client.get("/api/persons/99/medications").status_code == 404
    assert client.get("/api/medications/99").status_code == 404
    assert client.put("/api/medications/99", json={"name": "X"}).status_code == 404
    assert client.delete("/api/medications/99").status_code == 404
