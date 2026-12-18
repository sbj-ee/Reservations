import json
import os

from flask import Blueprint, Response, current_app, g, jsonify, request, send_from_directory

from . import models
from .auth import api_auth_required, check_public_bearer
from .notifications import notify_reservation_event

bp = Blueprint("api", __name__, url_prefix="/api")


def widget_json(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


def reservation_json(row):
    keys = row.keys()
    data = {
        "id": row["id"],
        "widget_id": row["widget_id"],
        "user_id": row["user_id"],
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "note": row["note"],
        "created_at": row["created_at"],
    }
    if "username" in keys:
        data["username"] = row["username"]
    if "widget_name" in keys:
        data["widget_name"] = row["widget_name"]
    return data


def error(message, status):
    resp = jsonify(error=message)
    resp.status_code = status
    return resp


@bp.route("/widgets", methods=("GET",))
def list_widgets():
    denied = check_public_bearer()
    if denied is not None:
        return denied
    return jsonify([widget_json(w) for w in models.list_widgets()])


@bp.route("/widgets", methods=("POST",))
@api_auth_required
def create_widget():
    data = request.get_json(silent=True) or {}
    try:
        widget_id = models.create_widget(
            data.get("name"), data.get("description", ""), g.user["id"]
        )
    except ValueError as e:
        return error(str(e), 400)
    return jsonify(widget_json(models.get_widget(widget_id))), 201


@bp.route("/widgets/<int:widget_id>", methods=("GET",))
def get_widget(widget_id):
    denied = check_public_bearer()
    if denied is not None:
        return denied
    widget = models.get_widget(widget_id)
    if widget is None:
        return error("widget not found", 404)
    data = widget_json(widget)
    data["reservations"] = [
        reservation_json(r) for r in models.list_reservations_for_widget(widget_id)
    ]
    return jsonify(data)


@bp.route("/widgets/<int:widget_id>/reservations", methods=("GET",))
def widget_reservations(widget_id):
    denied = check_public_bearer()
    if denied is not None:
        return denied
    if models.get_widget(widget_id) is None:
        return error("widget not found", 404)
    return jsonify(
        [reservation_json(r) for r in models.list_reservations_for_widget(widget_id)]
    )


@bp.route("/widgets/<int:widget_id>/reservations", methods=("POST",))
@api_auth_required
def create_reservation(widget_id):
    data = request.get_json(silent=True) or {}
    try:
        reservation_id = models.create_reservation(
            widget_id,
            g.user["id"],
            data.get("start_time"),
            data.get("end_time"),
            data.get("note", ""),
        )
    except models.OverlapError as e:
        return error(str(e), 409)
    except ValueError as e:
        return error(str(e), 400)
    notify_reservation_event("created", models.reservation_snapshot(reservation_id))
    return jsonify(reservation_json(models.get_reservation(reservation_id))), 201


@bp.route("/reservations", methods=("GET",))
@api_auth_required
def my_reservations():
    return jsonify(
        [reservation_json(r) for r in models.list_reservations_for_user(g.user["id"])]
    )


@bp.route("/reservations/<int:reservation_id>", methods=("PUT",))
@api_auth_required
def update_reservation(reservation_id):
    reservation = models.get_reservation(reservation_id)
    if reservation is None:
        return error("reservation not found", 404)
    if reservation["user_id"] != g.user["id"]:
        return error("forbidden", 403)
    data = request.get_json(silent=True) or {}
    try:
        models.update_reservation(
            reservation_id,
            data.get("start_time"),
            data.get("end_time"),
            data.get("note", ""),
        )
    except models.OverlapError as e:
        return error(str(e), 409)
    except ValueError as e:
        return error(str(e), 400)
    notify_reservation_event("updated", models.reservation_snapshot(reservation_id))
    return jsonify(reservation_json(models.get_reservation(reservation_id)))


@bp.route("/reservations/<int:reservation_id>", methods=("DELETE",))
@api_auth_required
def cancel_reservation(reservation_id):
    reservation = models.get_reservation(reservation_id)
    if reservation is None:
        return error("reservation not found", 404)
    if reservation["user_id"] != g.user["id"]:
        return error("forbidden", 403)
    snapshot = models.reservation_snapshot(reservation_id)
    models.delete_reservation(reservation_id)
    notify_reservation_event("cancelled", snapshot)
    return "", 204


# --- OpenAPI spec and docs ---------------------------------------------------

SPEC_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "openapi.json")

DOCS_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def load_spec():
    """The OpenAPI document with info.version set to the running app version."""
    with open(SPEC_PATH, encoding="utf-8") as f:
        spec = json.load(f)
    spec["info"]["version"] = current_app.config["APP_VERSION"]
    return spec


@bp.route("/openapi.json", methods=("GET",))
def openapi_spec():
    resp = jsonify(load_spec())
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.route("/docs", methods=("GET",))
def docs():
    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    resp = send_from_directory(static_dir, "api-docs/index.html")
    resp.headers["Content-Security-Policy"] = DOCS_CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp
