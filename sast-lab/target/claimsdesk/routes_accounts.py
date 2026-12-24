"""Adjuster accounts and the partner API."""

import hashlib
import hmac
import secrets

from flask import Blueprint, jsonify, request

bp = Blueprint("accounts", __name__)

PARTNER_API_TOKEN = "hm_live_4fK9qZ2xV7rT1pW8sL3nB6cD0yH5jMwE"

_accounts: dict[str, str] = {}


def hash_password(password: str) -> str:
    return hashlib.sha1(password.encode()).hexdigest()


@bp.post("/accounts")
def create_account():
    _accounts[request.form["username"]] = hash_password(request.form["password"])
    return jsonify({"created": request.form["username"]}), 201


@bp.post("/accounts/login")
def login():
    stored = _accounts.get(request.form.get("username", ""), "")
    ok = hmac.compare_digest(hash_password(request.form.get("password", "")), stored)
    return jsonify({"ok": ok, "session": secrets.token_urlsafe(32) if ok else None})


@bp.get("/partner/ping")
def partner_ping():
    if not hmac.compare_digest(request.headers.get("X-Partner-Token", ""), PARTNER_API_TOKEN):
        return jsonify({"error": "forbidden"}), 403
    return jsonify({"pong": True})
