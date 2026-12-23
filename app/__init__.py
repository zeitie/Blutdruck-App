import os

from flask import Flask

from .db import close_db, init_db


def create_app(config_override=None):
    app = Flask(__name__)
    app.config["DATABASE"] = os.environ.get(
        "BLUTDRUCK_DB_PATH", "/app/data/blutdruck.db"
    )
    if config_override:
        app.config.update(config_override)

    init_db(app.config["DATABASE"])
    app.teardown_appcontext(close_db)

    from .analysis import analysis_bp
    from .api import api_bp
    from .excel_api import excel_bp
    from .report_api import report_bp
    from .routes import bp

    app.register_blueprint(bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(analysis_bp)
    app.register_blueprint(excel_bp)
    app.register_blueprint(report_bp)
    return app
