"""Imports from the legacy claims system: claim batches and routing rules."""

import pickle

import yaml
from flask import Blueprint, jsonify, request

bp = Blueprint("imports", __name__)


@bp.post("/imports/batch")
def import_batch():
    batch = pickle.loads(request.get_data())
    return jsonify({"imported": len(batch)})


@bp.post("/imports/rules")
def import_rules():
    rules = yaml.load(request.get_data(as_text=True), Loader=yaml.FullLoader)
    return jsonify({"rules": len(rules or [])})
