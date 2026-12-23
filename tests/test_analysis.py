from datetime import datetime, timedelta, timezone

import pytest

from app import create_app
from app.warnstufen import stufe_fuer, stufe_fuer_wert


@pytest.fixture
def app(tmp_path):
    return create_app({"DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


def iso_days_ago(days, hour=8):
    dt = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    return dt.replace(hour=hour, minute=0, second=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_person(client):
    resp = client.post(
        "/api/persons", json={"nachname": "Mustermann", "vorname": "Max"}
    )
    assert resp.status_code == 201
    return resp.get_json()


def make_measurement(client, person_id, sys_v, dia_v, puls=None, days_ago=1):
    resp = client.post(
        f"/api/persons/{person_id}/measurements",
        json={
            "sys": sys_v,
            "dia": dia_v,
            "puls": puls,
            "zeitpunkt": iso_days_ago(days_ago),
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def test_warnstufen_grenzen():
    assert stufe_fuer(85, 50)["key"] == "sehr_niedrig"
    assert stufe_fuer(95, 62)["key"] == "niedrig"
    assert stufe_fuer(125, 82)["key"] == "normal"
    assert stufe_fuer(135, 88)["key"] == "hochnormal"
    assert stufe_fuer(150, 95)["key"] == "hoch"
    assert stufe_fuer(170, 105)["key"] == "sehr_hoch"
    assert stufe_fuer(200, 70)["key"] == "sehr_hoch"
    assert stufe_fuer_wert(128, "sys")["key"] == "normal"
    assert stufe_fuer_wert(82, "dia")["key"] == "normal"


def test_list_warnstufen(client):
    resp = client.get("/api/warnstufen")
    assert resp.status_code == 200
    stufen = resp.get_json()
    assert len(stufen) == 6
    assert stufen[0]["key"] == "sehr_niedrig"
    assert stufen[-1]["key"] == "sehr_hoch"
    assert all("color" in s and "label" in s for s in stufen)


def test_summary_aggregation(client):
    person = make_person(client)
    make_measurement(client, person["id"], 120, 80, puls=60, days_ago=2)
    make_measurement(client, person["id"], 130, 84, puls=70, days_ago=1)
    m3 = make_measurement(client, person["id"], 160, 100, puls=80, days_ago=3)
    client.put(f"/api/measurements/{m3['id']}", json={"aktiv": 0})

    resp = client.get(f"/api/persons/{person['id']}/analysis/summary?period=4w")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["count"] == 2
    assert body["sys"]["min"] == 120
    assert body["sys"]["max"] == 130
    assert body["sys"]["mean"] == 125.0
    assert body["sys"]["count"] == 2
    assert body["sys"]["stufe"]["key"] == "normal"
    assert body["dia"]["mean"] == 82.0
    assert body["puls"]["mean"] == 65.0
    assert body["stufe"]["key"] == "normal"
    assert body["from"].endswith("Z") and body["to"].endswith("Z")


def test_summary_empty_and_filters(client):
    person = make_person(client)
    make_measurement(client, person["id"], 120, 80, days_ago=10)
    resp = client.get(
        f"/api/persons/{person['id']}/analysis/summary?from={iso_days_ago(2)}&to={iso_days_ago(0)}"
    )
    body = resp.get_json()
    assert body["count"] == 0
    assert body["sys"]["mean"] is None
    assert body["stufe"] is None

    assert client.get("/api/persons/99/analysis/summary").status_code == 404
    base = f"/api/persons/{person['id']}/analysis/summary"
    assert client.get(f"{base}?period=2w").status_code == 400
    assert client.get(f"{base}?period=4w&from={iso_days_ago(1)}").status_code == 400
    assert (
        client.get(f"{base}?from={iso_days_ago(1)}&to={iso_days_ago(5)}").status_code == 400
    )
    assert client.get(f"{base}?from=bla").status_code == 400


def test_histogram(client):
    person = make_person(client)
    for sys_v in (120, 121, 122, 130, 131):
        make_measurement(client, person["id"], sys_v, 80, days_ago=1)
    resp = client.get(
        f"/api/persons/{person['id']}/analysis/histogram?value=sys&bin_width=5&period=4w"
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["count"] == 5
    assert body["bins"][0] == {"x0": 120, "x1": 125, "count": 3}
    assert body["bins"][1] == {"x0": 125, "x1": 130, "count": 0}
    assert body["bins"][2] == {"x0": 130, "x1": 135, "count": 2}
    assert body["normal"]["mean"] == pytest.approx(124.8, abs=0.01)
    assert body["normal"]["stddev"] > 0
    assert len(body["normal"]["curve"]) == len(body["bins"])

    assert (
        client.get(
            f"/api/persons/{person['id']}/analysis/histogram?value=xyz"
        ).status_code
        == 400
    )
    assert (
        client.get(
            f"/api/persons/{person['id']}/analysis/histogram?bin_width=0"
        ).status_code
        == 400
    )
    assert (
        client.get(
            f"/api/persons/{person['id']}/analysis/histogram?value=dia"
        ).status_code
        == 200
    )
    assert client.get("/api/persons/99/analysis/histogram").status_code == 404


def test_histogram_empty(client):
    person = make_person(client)
    body = client.get(
        f"/api/persons/{person['id']}/analysis/histogram?period=12m"
    ).get_json()
    assert body["count"] == 0
    assert body["bins"] == []
    assert body["normal"] is None


def test_timeseries(client):
    person = make_person(client)
    make_measurement(client, person["id"], 120, 80, puls=60, days_ago=3)
    make_measurement(client, person["id"], 140, 90, puls=70, days_ago=1)
    resp = client.get(
        f"/api/persons/{person['id']}/analysis/timeseries?interval_hours=12&period=1w"
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["interval_hours"] == 12
    assert body["count"] == 2
    assert len(body["points"]) == 2
    assert body["points"][0]["zeitpunkt"] < body["points"][1]["zeitpunkt"]
    assert body["points"][0]["sys"] == 120
    assert body["points"][1]["puls"] == 70
    assert body["mean_sys"] == 130.0
    assert body["mean_dia"] == 85.0
    assert body["mean_puls"] == 65.0

    base = f"/api/persons/{person['id']}/analysis/timeseries"
    assert client.get(f"{base}?interval_hours=0").status_code == 400
    assert client.get(f"{base}?interval_hours=200").status_code == 400
    assert client.get(f"{base}?interval_hours=abc").status_code == 400
    assert client.get("/api/persons/99/analysis/timeseries").status_code == 404


@pytest.mark.parametrize("period,days", [("7d", 7), ("14d", 14), ("1w", 7)])
def test_period_kurzzeitraeume(client, period, days):
    person = make_person(client)
    make_measurement(client, person["id"], 120, 80, days_ago=days - 1)
    make_measurement(client, person["id"], 130, 85, days_ago=days + 3)
    response = client.get(f"/api/persons/{person['id']}/analysis/summary?period={period}")
    assert response.status_code == 200
    assert response.get_json()["count"] == 1


def test_period_unbekannt(client):
    person = make_person(client)
    response = client.get(f"/api/persons/{person['id']}/analysis/summary?period=5d")
    assert response.status_code == 400
    assert "period" in response.get_json()["error"]


def test_by_stufe_liefert_anteil(client):
    person = make_person(client)
    make_measurement(client, person["id"], 120, 80, days_ago=1)
    make_measurement(client, person["id"], 125, 82, days_ago=2)
    make_measurement(client, person["id"], 160, 100, days_ago=3)
    data = client.get(f"/api/persons/{person['id']}/analysis/by-stufe").get_json()
    normal = next(entry for entry in data["stufen"] if entry["key"] == "normal")
    assert normal["share"] == pytest.approx(66.7)
    assert round(sum(entry["share"] for entry in data["stufen"]), 1) == 100.0
