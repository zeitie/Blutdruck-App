import pytest

from app import create_app


@pytest.fixture
def app(tmp_path):
    return create_app({"DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


def test_index_liefert_oberflaeche(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    html = response.get_data(as_text=True)

    for element_id in (
        'id="person-select"',
        'id="btn-person-new"',
        'id="btn-person-edit"',
        'id="btn-person-delete"',
        'id="person-form"',
        'id="measurement-form"',
        'id="range-from"',
        'id="range-to"',
        'id="stufen-table"',
        'id="kpi-row"',
        'id="chart-wrap"',
        'id="measurements-table"',
        'id="btn-pdf"',
        'id="pdf-values"',
        'id="pdf-stats"',
        'id="pdf-chart"',
        'id="btn-measurement-new"',
        'id="measurement-dialog"',
        'id="btn-measurement-close"',
        'id="btn-measurements-toggle"',
        'id="measurements-body"',
        'id="quick-range"',
    ):
        assert element_id in html

    assert "app.js" in html
    assert "style.css" in html


def test_index_verweist_auf_vorlage(client):
    html = client.get("/").get_data(as_text=True)
    assert "/downloads/blutdruck-vorlage.xlsx" in html


def test_static_dateien_werden_ausgeliefert(client):
    javascript = client.get("/static/app.js")
    assert javascript.status_code == 200
    assert "javascript" in javascript.mimetype
    assert "report.pdf" in javascript.get_data(as_text=True)

    stylesheet = client.get("/static/style.css")
    assert stylesheet.status_code == 200
    assert "css" in stylesheet.mimetype


def test_health_bleibt_erreichbar(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


def test_template_filter_und_stufen_werden_geladen(client):
    """Die Oberflaeche braucht /api/warnstufen fuer die Live-Einschaetzung."""
    response = client.get("/api/warnstufen")
    assert response.status_code == 200
    stufen = response.get_json()
    assert len(stufen) == 6
    assert stufen[0]["key"] == "sehr_niedrig"
    assert all("color" in stufe and "label" in stufe for stufe in stufen)


def test_aufbau_reihenfolge_der_bereiche(client):
    """Personendaten -> Messung erfassen -> Messwerte -> Statistik -> Export -> Import."""
    html = client.get("/").get_data(as_text=True)
    positionen = [
        html.index('id="card-person"'),
        html.index('id="card-actions"'),
        html.index('id="btn-measurement-new"'),
        html.index('id="card-measurements"'),
        html.index('id="card-stats"'),
        html.index('id="card-pdf"'),
        html.index('id="card-import"'),
    ]
    assert positionen == sorted(positionen)


def test_statistik_enthaelt_zeitraum_zusammenfassung_tabelle_und_diagramm(client):
    html = client.get("/").get_data(as_text=True)
    start = html.index('id="card-stats"')
    ende = html.index('id="card-pdf"')
    statistik = html[start:ende]
    for teil in (
        'id="range-bar"',
        'id="range-from"',
        'id="quick-range"',
        'id="kpi-row"',
        'id="stufen-table"',
        'id="chart-wrap"',
    ):
        assert teil in statistik
    # Diagramm-Karte gibt es nicht mehr separat
    assert 'id="card-chart"' not in html


def test_messwerte_ist_eingeklappt_und_dialog_ausserhalb_der_liste(client):
    html = client.get("/").get_data(as_text=True)
    assert 'id="measurements-body" hidden' in html
    assert 'aria-expanded="false"' in html
    # Eingabeformular liegt im Dialog, nicht mehr in einer eigenen Karte
    assert 'id="card-input"' not in html
    dialog_start = html.index('id="measurement-dialog"')
    assert 'id="measurement-form"' in html[dialog_start:]

    javascript = client.get("/static/app.js").get_data(as_text=True)
    assert "setMeasurementsOpen(true)" in javascript
    assert "openMeasurementDialog()" in javascript


def test_messwerte_aktionen_nutzen_icons_statt_text(client):
    javascript = client.get("/static/app.js").get_data(as_text=True)
    # Icon-Set fuer Bearbeiten / Loeschen / Sperren / Freigeben
    for icon in ('edit:', 'delete:', 'lock:', 'unlock:'):
        assert icon in javascript
    # Hover-Text ueber data-tip, kein Textbutton mehr in der Aktionsspalte
    assert "dataset.tip" in javascript
    assert "iconButton(" in javascript
    assert 'textContent = "Bearbeiten"' not in javascript
    assert 'textContent = "Löschen"' not in javascript
    # Sperren ist jederzeit erlaubt, Bearbeiten/Loeschen nur innerhalb von 24 h
    assert "/lock`" in javascript
    assert "measurement.editable" in javascript

    stylesheet = client.get("/static/style.css").get_data(as_text=True)
    assert ".icon-btn" in stylesheet
    assert ".icon-tooltip" in stylesheet
    assert "tr.row-locked" in stylesheet


def test_footer_enthaelt_poc_hinweis(client):
    """Der PoC-Hinweis muss dauerhaft in der Oberflaeche sichtbar sein."""
    html = client.get("/").get_data(as_text=True)
    assert "Proof of Concept" in html
    assert "kein Login" in html
    assert "eigene Gefahr" in html
    # Der Hinweis steht im Footer, nicht in einem nur per JS gefuellten Element
    footer = html.split("<footer", 1)[1].split("</footer>", 1)[0]
    assert "poc-hint" in footer
    assert "Proof of Concept" in footer
