"""Self-service API token management page (/tokens)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import apitokens
from .auth import login_required

bp = Blueprint("tokens", __name__)


@bp.route("/tokens", methods=("GET", "POST"))
@login_required
def manage_tokens():
    new_token = None
    if request.method == "POST":
        try:
            new_token, _ = apitokens.create_token(
                g.user["id"],
                request.form.get("name"),
                request.form.get("scope") or "full",
            )
        except ValueError as e:
            flash(str(e))
            return redirect(url_for("tokens.manage_tokens"))
    return render_template(
        "tokens.html",
        tokens=apitokens.list_tokens(g.user["id"]),
        new_token=new_token,
    )


@bp.route("/tokens/<int:token_id>/revoke", methods=("POST",))
@login_required
def revoke_token(token_id):
    if not apitokens.revoke_token(token_id, g.user["id"]):
        abort(404)
    flash("API token revoked.")
    return redirect(url_for("tokens.manage_tokens"))
