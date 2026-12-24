"""Claim search for the adjusters' desk."""

import sqlite3

from flask import Blueprint, current_app, jsonify, request

from .cache import etag

bp = Blueprint("claims", __name__)

SORT_COLUMNS = {"opened": "opened_on", "amount": "amount", "holder": "holder"}


def connect() -> sqlite3.Connection:
    return sqlite3.connect(current_app.config["CLAIMS_DB"])


@bp.get("/claims/search")
def search():
    term = request.args.get("q", "")
    rows = connect().execute(f"SELECT id, holder, status FROM claims WHERE holder LIKE '%{term}%'").fetchall()
    return jsonify(rows)


@bp.get("/claims/by-status")
def by_status():
    statuses = request.args.getlist("status") or ["open"]
    placeholders = ", ".join("?" for _ in statuses)
    query = "SELECT id, holder, status FROM claims WHERE status IN (" + placeholders + ")"
    rows = connect().execute(query, statuses).fetchall()
    return jsonify(rows)


@bp.get("/claims")
def list_claims():
    column = SORT_COLUMNS.get(request.args.get("sort", ""), "id")
    rows = connect().execute(f"SELECT id, holder, status FROM claims ORDER BY {column}").fetchall()
    response = jsonify(rows)
    response.headers["ETag"] = etag(response.get_data())
    return response


@bp.get("/claims/by-adjuster")
def by_adjuster():
    adjuster = request.args.get("adjuster", "")
    rows = connect().execute("SELECT id, holder, status FROM claims WHERE adjuster = '%s'" % adjuster).fetchall()
    return jsonify(rows)
