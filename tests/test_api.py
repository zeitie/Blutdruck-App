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


def test_messungen_mit_gleichem_zeitpunkt_werden_markiert(client):
    person = client.post(
        "/api/persons", json={"nachname": "Mustermann", "vorname": "Erika"}
    ).get_json()
    zeitpunkt = "2026-12-17T08:15:00Z"

    a = client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 129, "dia": 81, "zeitpunkt": zeitpunkt},
    ).get_json()
    b = client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 140, "dia": 90, "zeitpunkt": zeitpunkt},
    ).get_json()
    c = client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 140, "dia": 90, "zeitpunkt": "2026-12-18T08:15:00Z"},
    ).get_json()

    rows = client.get(f"/api/persons/{person['id']}/measurements").get_json()
    flags = {row["id"]: row["conflict"] for row in rows}
    # gleicher Zeitpunkt, andere Werte -> Konflikt
    assert flags[a["id"]] == "conflict"
    assert flags[b["id"]] == "conflict"
    # eigener Zeitpunkt -> unauffaellig
    assert flags[c["id"]] is None


def test_messungen_gleicher_zeitpunkt_gleiche_werte_sind_doppelt(client):
    person = client.post(
        "/api/persons", json={"nachname": "Mustermann", "vorname": "Erika"}
    ).get_json()
    for _ in range(2):
        client.post(
            f"/api/persons/{person['id']}/measurements",
            json={"sys": 128, "dia": 82, "zeitpunkt": "2026-12-17T08:15:00Z"},
        )
    rows = client.get(f"/api/persons/{person['id']}/measurements").get_json()
    assert [row["conflict"] for row in rows] == ["duplicate", "duplicate"]


def test_einzelmessung_ohne_konflikt(client):
    person = client.post(
        "/api/persons", json={"nachname": "Mustermann", "vorname": "Erika"}
    ).get_json()
    client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 128, "dia": 82, "zeitpunkt": "2026-12-17T08:15:00Z"},
    )
    rows = client.get(f"/api/persons/{person['id']}/measurements").get_json()
    assert rows[0]["conflict"] is None
    # Einzelabruf bleibt schlank (keine Konfliktinfo noetig)
    single = client.get(f"/api/measurements/{rows[0]['id']}").get_json()
    assert "conflict" not in single


def test_messwert_sperren_wirkt_auf_statistik(client):
    person = make_person(client)
    messung = client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 200, "dia": 120, "zeitpunkt": "2026-12-17T08:15:00Z"},
    ).get_json()
    normal = client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 120, "dia": 80, "zeitpunkt": "2026-12-18T08:15:00Z"},
    ).get_json()

    def kennzahlen():
        return client.get(f"/api/persons/{person['id']}/analysis/summary").get_json()

    vorher = kennzahlen()
    assert vorher["count"] == 2
    assert vorher["sys"]["max"] == 200

    gesperrt = client.put(f"/api/measurements/{messung['id']}/lock", json={"nv": 1})
    assert gesperrt.status_code == 200
    assert gesperrt.get_json()["nv"] == 1

    nachher = kennzahlen()
    assert nachher["count"] == 1
    assert nachher["sys"]["max"] == 120

    # Datensatz bleibt in der Liste erhalten
    liste = client.get(f"/api/persons/{person['id']}/measurements").get_json()
    assert {m["id"]: m["nv"] for m in liste} == {messung["id"]: 1, normal["id"]: 0}

    freigegeben = client.put(f"/api/measurements/{messung['id']}/lock", json={"nv": 0})
    assert freigegeben.status_code == 200
    assert kennzahlen()["count"] == 2


def test_sperren_ist_auch_nach_24h_moeglich(client):
    from app.db import get_db

    person = make_person(client)
    messung = client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 140, "dia": 90, "zeitpunkt": "2026-12-17T08:15:00Z"},
    ).get_json()
    with client.application.app_context():
        get_db().execute(
            "UPDATE measurements SET created_at='2026-01-01 08:00:00' WHERE id=?",
            (messung["id"],),
        )
        get_db().commit()

    liste = client.get(f"/api/persons/{person['id']}/measurements").get_json()
    assert liste[0]["editable"] is False
    assert client.put(f"/api/measurements/{messung['id']}", json={"sys": 141}).status_code == 403
    assert client.delete(f"/api/measurements/{messung['id']}").status_code == 403

    # Sperren bleibt erlaubt
    assert client.put(f"/api/measurements/{messung['id']}/lock", json={"nv": 1}).status_code == 200
    assert client.get(f"/api/measurements/{messung['id']}").get_json()["nv"] == 1


def test_sperren_braucht_nv_feld(client):
    person = make_person(client)
    messung = client.post(
        f"/api/persons/{person['id']}/measurements", json={"sys": 130, "dia": 85}
    ).get_json()
    assert client.put(f"/api/measurements/{messung['id']}/lock", json={}).status_code == 400
    assert client.put("/api/measurements/9999/lock", json={"nv": 1}).status_code == 404
