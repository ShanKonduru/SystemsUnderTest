"""The claims desk application: one blueprint per area."""

import os

from flask import Flask, jsonify

from . import routes_accounts, routes_claims, routes_documents, routes_exports, routes_imports

VERSION = "1.4.0"


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("CLAIMS_SECRET_KEY", "")
    app.config["CLAIMS_DB"] = os.environ.get("CLAIMS_DB", "claims.db")
    for module in (routes_accounts, routes_claims, routes_documents, routes_exports, routes_imports):
        app.register_blueprint(module.bp)

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.get("/version")
    def version():
        return jsonify({"service": "claims-desk", "version": VERSION})

    return app
