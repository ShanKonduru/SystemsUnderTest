"""Claim documents and outgoing letters."""

import os
from pathlib import Path

from flask import Blueprint, abort, request

bp = Blueprint("documents", __name__)

DOCUMENTS = os.environ.get("CLAIMS_DOCUMENTS", "/var/harbor/documents")
LETTERS = Path(os.environ.get("CLAIMS_LETTERS", "/var/harbor/letters"))


@bp.get("/documents")
def download_document():
    name = request.args.get("name", "")
    with open(os.path.join(DOCUMENTS, name), "rb") as fh:
        return fh.read(), 200, {"Content-Type": "application/octet-stream"}


@bp.get("/letters")
def download_letter():
    name = request.args.get("name", "")
    path = (LETTERS / name).resolve()
    if not path.is_relative_to(LETTERS.resolve()):
        abort(404)
    with open(path, "rb") as fh:
        return fh.read(), 200, {"Content-Type": "application/pdf"}
