import io

import pytest

from app import create_app

COLUMNS = (
    "datum",
    "zeit",
    "sys",
    "dia",
    "puls",
    "beschwerden",
    "medikament",
    "anzahl",
    "typ",
    "aktiv",
    "nv",
)
HEADER = ";".join(COLUMNS)


def row(**values):
    """CSV-Zeile in Spaltenreihenfolge der Vorlage bauen."""
    unknown = set(values) - set(COLUMNS)
    assert not unknown, f"Unbekannte Spalten: {unknown}"
    return ";".join("" if values.get(name) is None else str(values[name]) for name in COLUMNS)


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
        json={"nachname": "Mustermann", "vorname": "Erika"},
    )
    assert response.status_code == 201
    return response.get_json()


def post_csv(client, person_id, text, filename="messwerte.csv", endpoint="import", **form):
    data = {"file": (io.BytesIO(text.encode("utf-8")), filename), **form}
    return client.post(
        f"/api/persons/{person_id}/measurements/{endpoint}",
        data=data,
        content_type="multipart/form-data",
    )


def messungen(client, person_id):
    return client.get(f"/api/persons/{person_id}/measurements").get_json()


@pytest.mark.parametrize("separator", [";", "\t", "|"])
def test_csv_trenner_mit_dezimalkomma(client, person, separator):
    header = HEADER.replace(";", separator)
    line = row(
        datum="20.12.2026",
        zeit="8:30",
        sys=128,
        dia=82,
        puls=64,
        beschwerden="leichtes Flimmern",
        medikament="Ramipril 5 mg",
        anzahl="1,5",
        typ="Tablette",
        aktiv=1,
    ).replace(";", separator)
    response = post_csv(client, person["id"], f"{header}\n{line}\n")
    assert response.status_code == 201
    body = response.get_json()
    assert body["imported"] == 1
    assert body["intakes"] == 1

    rows = messungen(client, person["id"])
    assert len(rows) == 1
    assert rows[0]["sys"] == 128 and rows[0]["dia"] == 82 and rows[0]["puls"] == 64
    assert rows[0]["beschwerden"] == "leichtes Flimmern"

    intakes = client.get(f"/api/measurements/{rows[0]['id']}/intakes").get_json()
    assert intakes[0]["medikament"] == "Ramipril 5 mg"
    assert intakes[0]["anzahl"] == 1.5


def test_csv_komma_als_trenner_nutzt_punkt_als_dezimal(client, person):
    text = (
        "datum,zeit,sys,dia,puls,medikament,anzahl,typ\n"
        "2026-12-20,08:30,128,82,64,Ramipril,1.5,Tablette\n"
    )
    response = post_csv(client, person["id"], text)
    assert response.status_code == 201
    assert response.get_json()["imported"] == 1
    rows = messungen(client, person["id"])
    intakes = client.get(f"/api/measurements/{rows[0]['id']}/intakes").get_json()
    assert intakes[0]["anzahl"] == 1.5


def test_csv_umlaute_utf8_bom_und_cp1252(client, person):
    text = (
        HEADER
        + "\n"
        + row(datum="20.12.2026", zeit="8:30", sys=128, dia=82, puls=64,
              beschwerden="Schwindel und Übelkeit", aktiv=1)
        + "\n"
        + row(datum="21.12.2026", zeit="7:45", sys=132, dia=86, puls=70,
              beschwerden="Frösteln", aktiv=1)
        + "\n"
    )
    assert post_csv(client, person["id"], "\ufeff" + text).status_code == 201
    rows = messungen(client, person["id"])
    assert {entry["beschwerden"] for entry in rows} == {"Schwindel und Übelkeit", "Frösteln"}

    cp1252 = text.replace("20.12.2026", "18.12.2026").encode("cp1252")
    response = client.post(
        f"/api/persons/{person['id']}/measurements/import",
        data={"file": (io.BytesIO(cp1252), "messwerte.csv")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 201
    rows = messungen(client, person["id"])
    assert len(rows) == 3
    assert any("Übelkeit" in (entry["beschwerden"] or "") for entry in rows)


def test_preview_schreibt_nichts_und_zaehlt(client, person):
    text = (
        HEADER
        + "\n"
        + row(datum="20.12.2026", zeit="8:30", sys=128, dia=82, puls=64, aktiv=1)
        + "\n"
        + row(datum="21.12.2026", zeit="7:45", sys=132, dia=86, puls=70, aktiv=1)
        + "\n"
    )
    response = post_csv(client, person["id"], text, endpoint="import/preview")
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert body["needs_manual"] is False
    assert body["meta"]["format"] == "csv"
    assert body["meta"]["separator"] == ";"
    assert body["meta"]["decimal_comma"] is True
    assert body["summary"]["new"] == 2
    assert body["summary"]["total"] == 2
    assert body["rows"][0]["status"] == "new"
    assert body["rows"][0]["data"]["sys"] == 128
    assert messungen(client, person["id"]) == []


def test_preview_markiert_duplikat_und_konflikt(client, person):
    first = client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 128, "dia": 82, "puls": 64, "zeitpunkt": "2026-12-20T08:30:00Z"},
    ).get_json()
    text = (
        HEADER
        + "\n"
        + row(datum="20.12.2026", zeit="8:30", sys=128, dia=82, puls=64, aktiv=1)
        + "\n"
        + row(datum="20.12.2026", zeit="8:30", sys=150, dia=95, puls=80, aktiv=1)
        + "\n"
        + row(datum="21.12.2026", zeit="7:45", sys=120, dia=80, puls=60, aktiv=1)
        + "\n"
    )
    body = post_csv(client, person["id"], text, endpoint="import/preview").get_json()
    statuses = [entry["status"] for entry in body["rows"]]
    assert statuses == ["duplicate", "conflict", "new"]
    assert body["rows"][0]["duplicate_of"] == first["id"]
    assert body["rows"][1]["duplicate_of"] == first["id"]
    assert body["summary"] == {
        "total": 3,
        "new": 1,
        "duplicate": 1,
        "conflict": 1,
        "error": 0,
        "intake": 0,
    }
    assert body["duplicates_present"] is True
    assert body["conflicts_present"] is True


def test_import_keep_ueberspringt_duplikat(client, person):
    client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 128, "dia": 82, "puls": 64, "zeitpunkt": "2026-12-20T08:30:00Z"},
    )
    text = HEADER + "\n" + row(datum="20.12.2026", zeit="8:30", sys=128, dia=82, puls=99, aktiv=1) + "\n"
    response = post_csv(client, person["id"], text)
    assert response.status_code == 201
    body = response.get_json()
    assert body["imported"] == 0
    assert body["updated"] == 0
    assert "Duplikat" in body["skipped"][0]["error"]
    assert len(messungen(client, person["id"])) == 1


def test_import_overwrite_aktualisiert_und_umgeht_24h(app, client, person):
    created = client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 128, "dia": 82, "puls": 64, "zeitpunkt": "2026-12-20T08:30:00Z"},
    ).get_json()

    # Erfassung kuenstlich altern lassen, damit die 24-h-Sperre greift
    with app.app_context():
        from app.db import get_db

        database = get_db()
        database.execute(
            "UPDATE measurements SET created_at='2020-01-01 00:00:00' WHERE id=?",
            (created["id"],),
        )
        database.commit()

    manual = client.put(f"/api/measurements/{created['id']}", json={"puls": 70})
    assert manual.status_code == 403

    text = (
        HEADER
        + "\n"
        + row(datum="20.12.2026", zeit="8:30", sys=128, dia=82, puls=71,
              beschwerden="Nachmessung", aktiv=1)
        + "\n"
    )
    response = post_csv(client, person["id"], text, mode="overwrite")
    assert response.status_code == 201
    body = response.get_json()
    assert body["updated"] == 1
    assert body["imported"] == 0

    rows = messungen(client, person["id"])
    assert len(rows) == 1
    assert rows[0]["puls"] == 71
    assert rows[0]["beschwerden"] == "Nachmessung"


def test_import_konflikt_legt_zusaetzlichen_datensatz_an(client, person):
    client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 128, "dia": 82, "zeitpunkt": "2026-12-20T08:30:00Z"},
    )
    # Konflikt 1: gleicher Zeitpunkt, andere Werte -> zusaetzlicher Datensatz
    konflikt = HEADER + "\n" + row(datum="20.12.2026", zeit="8:30", sys=150, dia=95, aktiv=1) + "\n"
    response = post_csv(client, person["id"], konflikt, mode="keep")
    assert response.status_code == 201
    assert response.get_json()["imported"] == 1

    # Konflikt 2: erneut andere Werte, gleicher Zeitpunkt -> wieder zusaetzlich
    konflikt2 = HEADER + "\n" + row(datum="20.12.2026", zeit="8:30", sys=155, dia=99, aktiv=1) + "\n"
    response = post_csv(client, person["id"], konflikt2, mode="overwrite")
    assert response.status_code == 201
    assert response.get_json()["imported"] == 1

    rows = messungen(client, person["id"])
    assert len(rows) == 3
    assert sorted((entry["sys"], entry["dia"]) for entry in rows) == [
        (128, 82),
        (150, 95),
        (155, 99),
    ]


def test_manuelle_spaltenzuordnung(client, person):
    text = "Datum;Uhrzeit;Systole;Diastole\n20.12.2026;8:30;128;82\n"
    preview = post_csv(client, person["id"], text, endpoint="import/preview").get_json()
    assert preview["ok"] is False
    assert preview["needs_manual"] is True
    assert "sys" in preview["message"]

    mapping = '{"sys": "Systole", "dia": "Diastole"}'
    preview = post_csv(
        client, person["id"], text, endpoint="import/preview", columns=mapping
    ).get_json()
    assert preview["ok"] is True
    assert preview["summary"]["new"] == 1

    response = post_csv(client, person["id"], text, columns=mapping)
    assert response.status_code == 201
    assert messungen(client, person["id"])[0]["sys"] == 128


def test_manueller_trenner(client, person):
    text = "sys dia datum\n128 82 2026-12-20\n"
    preview = post_csv(client, person["id"], text, endpoint="import/preview").get_json()
    assert preview["needs_manual"] is True
    assert "Trennzeichen" in preview["message"]

    response = post_csv(client, person["id"], "sys;dia;datum\n128;82;2026-12-20\n")
    assert response.status_code == 201


def test_csv_ohne_kopfzeile_wird_abgelehnt(client, person):
    response = post_csv(client, person["id"], "1;2;3;4\n5;6;7;8\n")
    assert response.status_code == 400
    assert "sys" in response.get_json()["error"]


def test_csv_ungueltige_zeilen_werden_gemeldet(client, person):
    text = (
        HEADER
        + "\n"
        + row(datum="20.12.2026", zeit="8:30", sys=120, dia=130, aktiv=1)
        + "\n"
        + row(datum="20.12.2026", zeit="8:31", sys=128, dia=82, aktiv=1)
        + "\n"
        + row(datum="20.12.2026", zeit="8:32", sys=128, dia=82, puls=999, aktiv=1)
        + "\n"
    )
    body = post_csv(client, person["id"], text, endpoint="import/preview").get_json()
    assert body["summary"]["new"] == 1
    assert body["summary"]["error"] == 2
    errors = [entry for entry in body["rows"] if entry["status"] == "error"]
    assert [entry["row"] for entry in errors] == [2, 4]
    assert "sys muss groesser als dia sein" in errors[0]["error"]


def test_einnahmezeile_ohne_werte_haengt_am_vorherigen_messwert(client, person):
    text = (
        HEADER
        + "\n"
        + row(datum="20.12.2026", zeit="8:30", sys=128, dia=82, puls=64, aktiv=1)
        + "\n"
        + row(medikament="Metoprolol 47,5 mg", anzahl="0,5", typ="Tablette")
        + "\n"
    )
    response = post_csv(client, person["id"], text)
    assert response.status_code == 201
    body = response.get_json()
    assert body["imported"] == 1 and body["intakes"] == 1
    rows = messungen(client, person["id"])
    intakes = client.get(f"/api/measurements/{rows[0]['id']}/intakes").get_json()
    assert intakes[0]["medikament"] == "Metoprolol 47,5 mg"
    assert intakes[0]["anzahl"] == 0.5


def test_import_unbekannte_person(client):
    response = client.post(
        "/api/persons/99/measurements/import",
        data={"file": (io.BytesIO(f"{HEADER}\n".encode()), "x.csv")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 404


def test_verrutschte_spalten_blockieren_messwert_nicht(client, person):
    """Nur 'typ' gefuellt, kein Medikament: Zeile gilt als Messwert ohne Einnahme."""
    text = (
        HEADER
        + "\n"
        + row(datum="19.12.2026", zeit="8:15", sys=129, dia=81, puls=68, typ="Tablette", aktiv=1)
        + "\n"
    )
    response = post_csv(client, person["id"], text)
    assert response.status_code == 201
    body = response.get_json()
    assert body["imported"] == 1
    assert body["intakes"] == 0

    text = HEADER + "\n" + row(anzahl="1", typ="Tablette") + "\n"
    response = post_csv(client, person["id"], text)
    assert response.status_code == 400
    assert "medikament fehlt" in response.get_json()["skipped"][0]["error"]


def test_identische_zeilen_in_der_datei_werden_nur_einmal_angelegt(client, person):
    """Zwei identische Zeilen in einer Datei duerfen kein Duplikat erzeugen."""
    gleiche_zeile = row(datum="17.12.2026", zeit="8:15", sys=129, dia=81, puls=68, aktiv=1)
    text = HEADER + "\n" + gleiche_zeile + "\n" + gleiche_zeile + "\n"

    preview = post_csv(client, person["id"], text, endpoint="import/preview").get_json()
    assert preview["summary"]["new"] == 1
    assert preview["summary"]["duplicate"] == 1
    assert preview["rows"][1]["duplicate_in_file"] is True

    response = post_csv(client, person["id"], text)
    assert response.status_code == 201
    body = response.get_json()
    assert body["imported"] == 1
    assert "Duplikat" in body["skipped"][0]["error"]
    assert len(messungen(client, person["id"])) == 1


def test_identische_zeilen_auch_bei_overwrite_nur_einmal(client, person):
    gleiche_zeile = row(datum="17.12.2026", zeit="8:15", sys=129, dia=81, puls=68, aktiv=1)
    text = HEADER + "\n" + gleiche_zeile + "\n" + gleiche_zeile + "\n"
    response = post_csv(client, person["id"], text, mode="overwrite")
    assert response.status_code == 201
    rows = messungen(client, person["id"])
    assert len(rows) == 1


def test_export_datei_wird_erkannt(client, person):
    client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 129, "dia": 81, "zeitpunkt": "2026-12-17T08:15:00Z"},
    )
    export = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx")
    preview = client.post(
        f"/api/persons/{person['id']}/measurements/import/preview",
        data={"file": (io.BytesIO(export.data), "export.xlsx")},
        content_type="multipart/form-data",
    ).get_json()
    assert preview["meta"]["export_file"] is True
    assert preview["summary"]["duplicate"] == 1
    assert preview["summary"]["new"] == 0

    # Re-Import der eigenen Datei in dieselbe Person legt nichts Neues an
    response = client.post(
        f"/api/persons/{person['id']}/measurements/import",
        data={"file": (io.BytesIO(export.data), "export.xlsx")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 201
    body = response.get_json()
    assert body["imported"] == 0 and body["updated"] == 0
    assert len(messungen(client, person["id"])) == 1


def test_csv_ohne_hinweis_spalte_gilt_nicht_als_export(client, person):
    text = HEADER + "\n" + row(datum="17.12.2026", zeit="8:15", sys=129, dia=81, aktiv=1) + "\n"
    preview = post_csv(client, person["id"], text, endpoint="import/preview").get_json()
    assert preview["meta"]["export_file"] is False


def test_reimport_der_eigenen_datei_erzeugt_keine_einnahme_duplikate(client, person):
    messung = client.post(
        f"/api/persons/{person['id']}/measurements",
        json={"sys": 129, "dia": 81, "zeitpunkt": "2026-12-17T08:15:00Z"},
    ).get_json()
    client.post(
        f"/api/measurements/{messung['id']}/intakes",
        json={"medikament": "Ramipril 5 mg", "anzahl": 1, "typ": "Tablette"},
    )
    export = client.get(f"/api/persons/{person['id']}/measurements/export.xlsx")

    preview = client.post(
        f"/api/persons/{person['id']}/measurements/import/preview",
        data={"file": (io.BytesIO(export.data), "export.xlsx")},
        content_type="multipart/form-data",
    ).get_json()
    assert preview["summary"]["new"] == 0
    assert preview["summary"]["duplicate"] == 2  # Messwert + Einnahme

    response = client.post(
        f"/api/persons/{person['id']}/measurements/import",
        data={"file": (io.BytesIO(export.data), "export.xlsx")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 201
    body = response.get_json()
    assert body["imported"] == 0
    assert body["intakes"] == 0
    assert len(body["skipped"]) == 2

    intakes = client.get(f"/api/measurements/{messung['id']}/intakes").get_json()
    assert len(intakes) == 1
