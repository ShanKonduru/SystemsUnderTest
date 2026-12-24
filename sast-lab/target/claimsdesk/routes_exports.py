"""PDF exports of a claim file, rendered by wkhtmltopdf."""

import subprocess

from flask import Blueprint, jsonify, request

bp = Blueprint("exports", __name__)

EXPORT_DIR = "/var/harbor/exports"


@bp.post("/claims/<int:claim_id>/export")
def export_claim(claim_id: int):
    name = request.form.get("filename", f"claim-{claim_id}")
    subprocess.run(f"wkhtmltopdf /var/harbor/claims/{claim_id}.html {EXPORT_DIR}/{name}.pdf", shell=True, check=True)
    return jsonify({"file": f"{name}.pdf"})


@bp.get("/exports/converter")
def converter_version():
    result = subprocess.run(["wkhtmltopdf", "--version"], capture_output=True, text=True, check=False)
    return jsonify({"version": result.stdout.strip()})
