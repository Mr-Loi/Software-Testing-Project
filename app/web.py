"""Server-rendered HTML interface."""
import secrets

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for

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


@bp.route("/equipment/<int:eid>/edit", methods=["GET", "POST"])
@web_requires("equipment.update")
def equipment_edit(eid):
    db = get_db()
    try:
        eq = s.get_equipment(db, eid)
    except s.NotFound:
        abort(404)
    form, errors = dict(eq), {}
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            s.update_equipment(db, eid, {k: form.get(k, "") for k in ("asset_tag", "name", "location", "description")},
                               g.user["id"], now())
            flash("Equipment updated.", "success")
            return redirect(url_for("web.equipment_detail", eid=eid))
        except s.ServiceError as exc:
            errors[exc.field or "form"] = exc.message
    return render_template("equipment_form.html", form=form, errors=errors, eq=eq), (400 if errors else 200)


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
                           transitions=sorted(s.TRANSITIONS[eq["status"]]), severities=s.SEVERITIES,
                           fault_next=s.FAULT_TRANSITIONS)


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
    status = request.args.get("status") or None
    if status not in (None, "open", "in_progress", "resolved"):
        status = None
    return render_template("faults.html", faults=s.list_faults(get_db(), status), status=status,
                           fault_next=s.FAULT_TRANSITIONS)


@bp.post("/faults/<int:fid>/status")
@web_requires("fault.update")
def fault_status(fid):
    try:
        f = s.update_fault_status(get_db(), fid, request.form.get("status"), g.user, now())
        flash(f"Fault marked {f['status'].replace('_', ' ')}.", "success")
    except s.ServiceError as exc:
        flash(exc.message, "error")
    return redirect(request.form.get("back") if request.form.get("back", "").startswith("/equipment/")
                    else url_for("web.faults"))


def _int_or_none(value, field):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except ValueError:
        raise s.ValidationError(f"{field} must be chosen from the list", field) from None


@bp.get("/maintenance")
@web_requires("maintenance.view")
def maintenance():
    db = get_db()
    overdue_only = request.args.get("overdue") == "1"
    return render_template(
        "maintenance.html", items=s.list_maintenance(db, now().date(), overdue_only=overdue_only),
        overdue_only=overdue_only, equipment=s.search_equipment(db), technicians=s.list_users(db, "technician"),
        preselect=request.args.get("equipment_id", type=int), today=now().date().isoformat(), form={}, errors={})


@bp.post("/maintenance")
@web_requires("maintenance.schedule")
def maintenance_schedule():
    db = get_db()
    form = request.form.to_dict()
    try:
        eid = _int_or_none(form.get("equipment_id"), "equipment_id")
        if eid is None:
            raise s.ValidationError("Choose the equipment to maintain", "equipment_id")
        s.schedule_maintenance(db, eid, {"task": form.get("task"), "scheduled_date": form.get("scheduled_date"),
                                         "technician_id": _int_or_none(form.get("technician_id"), "technician_id")},
                               g.user, now())
        flash("Maintenance scheduled.", "success")
        return redirect(url_for("web.maintenance"))
    except s.ServiceError as exc:
        return render_template(
            "maintenance.html", items=s.list_maintenance(db, now().date()), overdue_only=False,
            equipment=s.search_equipment(db), technicians=s.list_users(db, "technician"), preselect=None,
            today=now().date().isoformat(), form=form, errors={exc.field or "form": exc.message}), 400


def _maintenance_action(action, mid):
    try:
        if action == "assign":
            s.assign_technician(get_db(), mid, _int_or_none(request.form.get("technician_id"), "technician_id"),
                                g.user, now())
            flash("Technician assigned.", "success")
        elif action == "start":
            s.start_maintenance(get_db(), mid, g.user, now())
            flash("Maintenance started. Equipment is now under maintenance.", "success")
        else:
            s.complete_maintenance(get_db(), mid, g.user, now())
            flash("Maintenance completed.", "success")
    except s.ServiceError as exc:
        flash(exc.message, "error")
    return redirect(url_for("web.maintenance"))


@bp.post("/maintenance/<int:mid>/assign")
@web_requires("maintenance.assign")
def maintenance_assign(mid):
    return _maintenance_action("assign", mid)


@bp.post("/maintenance/<int:mid>/start")
@web_requires("maintenance.work")
def maintenance_start(mid):
    return _maintenance_action("start", mid)


@bp.post("/maintenance/<int:mid>/complete")
@web_requires("maintenance.work")
def maintenance_complete(mid):
    return _maintenance_action("complete", mid)
