"""Server-rendered HTML interface."""
import secrets

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request,
                   session, url_for)

from . import services as s
from .auth import authenticate, can, web_requires
from .db import get_db

bp = Blueprint("web", __name__)


def now():
    return current_app.config["CLOCK"]()


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


@bp.before_app_request
def csrf_protect():
    if request.method == "POST" and not request.path.startswith("/api/"):
        token = request.form.get("csrf_token")
        if not token or token != session.get("csrf"):
            abort(400, description="Missing or invalid CSRF token")


@bp.app_context_processor
def inject():
    return {"csrf_token": csrf_token, "can": lambda a: g.user is not None and can(g.user["role"], a)}


def _safe_next(target):
    # Only allow relative paths on this site (prevents open redirect).
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("web.dashboard")


@bp.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        user, outcome = authenticate(get_db(), request.form.get("username", ""),
                                     request.form.get("password", ""), now())
        if user:
            session.clear()
            session["user_id"] = user["id"]
            return redirect(_safe_next(request.args.get("next")))
        error = "Account temporarily locked. Try again later." if outcome == "locked" \
            else "Invalid username or password."
    return render_template("login.html", error=error), (401 if error else 200)


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("web.login"))


@bp.get("/")
@web_requires("equipment.view")
def dashboard():
    report = s.summary_report(get_db(), now()) if can(g.user["role"], "report.view") else None
    return render_template("dashboard.html", report=report)


@bp.get("/equipment")
@web_requires("equipment.view")
def equipment_list():
    q = request.args.get("q", "")
    status = request.args.get("status") or None
    try:
        items = s.search_equipment(get_db(), q, status)
    except s.ValidationError as exc:
        flash(exc.message, "error")
        items = []
    return render_template("equipment_list.html", items=items, q=q, status=status, statuses=s.STATUSES)


@bp.route("/equipment/new", methods=["GET", "POST"])
@web_requires("equipment.create")
def equipment_new():
    form, errors = {}, {}
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            eq = s.create_equipment(get_db(), form, g.user["id"], now())
            flash(f"Equipment {eq['asset_tag']} created.", "success")
            return redirect(url_for("web.equipment_detail", eid=eq["id"]))
        except s.ServiceError as exc:
            errors[exc.field or "form"] = exc.message
    return render_template("equipment_form.html", form=form, errors=errors), (400 if errors else 200)


@bp.get("/equipment/<int:eid>")
@web_requires("equipment.view")
def equipment_detail(eid):
    db = get_db()
    try:
        eq = s.get_equipment(db, eid)
    except s.NotFound:
        abort(404)
    # DEF-11: only bookings that have not yet ended are "upcoming".
    bookings = s.list_bookings(db, g.user, eid, active_after=now())
    faults = [f for f in s.list_faults(db) if f["equipment_id"] == eid]
    return render_template("equipment_detail.html", eq=eq, bookings=bookings, faults=faults,
                           transitions=sorted(s.TRANSITIONS[eq["status"]]), severities=s.SEVERITIES)


@bp.post("/equipment/<int:eid>/book")
@web_requires("booking.create")
def equipment_book(eid):
    try:
        s.create_booking(get_db(), eid, request.form.to_dict(), g.user, now())
        flash("Booking confirmed.", "success")
    except s.ServiceError as exc:
        flash(f"Booking failed: {exc.message}", "error")
    return redirect(url_for("web.equipment_detail", eid=eid))


@bp.post("/equipment/<int:eid>/fault")
@web_requires("fault.report")
def equipment_fault(eid):
    try:
        s.report_fault(get_db(), eid, request.form.to_dict(), g.user, now())
        flash("Fault reported. Thank you.", "success")
    except s.ServiceError as exc:
        flash(f"Fault not reported: {exc.message}", "error")
    return redirect(url_for("web.equipment_detail", eid=eid))


@bp.post("/equipment/<int:eid>/status")
@web_requires("equipment.status")
def equipment_status(eid):
    try:
        s.change_status(get_db(), eid, request.form.get("status"), g.user["id"], now())
        flash("Status updated.", "success")
    except s.ServiceError as exc:
        flash(exc.message, "error")
    return redirect(url_for("web.equipment_detail", eid=eid))


@bp.post("/equipment/<int:eid>/delete")
@web_requires("equipment.delete")
def equipment_delete(eid):
    try:
        s.delete_equipment(get_db(), eid, g.user["id"], now())
        flash("Equipment deleted.", "success")
        return redirect(url_for("web.equipment_list"))
    except s.ServiceError as exc:
        flash(exc.message, "error")
        return redirect(url_for("web.equipment_detail", eid=eid))


@bp.get("/bookings")
@web_requires("booking.view")
def bookings():
    return render_template("bookings.html", bookings=s.list_bookings(get_db(), g.user, limit=s.PAGE_MAX))


@bp.post("/bookings/<int:bid>/cancel")
@web_requires("booking.cancel")
def booking_cancel(bid):
    try:
        s.cancel_booking(get_db(), bid, g.user, now())
        flash("Booking cancelled.", "success")
    except s.ServiceError as exc:
        flash(exc.message, "error")
    return redirect(url_for("web.bookings"))


@bp.get("/faults")
@web_requires("fault.view")
def faults():
    return render_template("faults.html", faults=s.list_faults(get_db(), request.args.get("status")))


@bp.get("/maintenance")
@web_requires("maintenance.view")
def maintenance():
    return render_template("maintenance.html", items=s.list_maintenance(get_db(), now().date()))
