"""JSON REST API (/api/...)."""
from flask import Blueprint, current_app, g, jsonify, request, session

from . import services as s
from .auth import api_requires, authenticate
from .db import get_db

bp = Blueprint("api", __name__, url_prefix="/api")


def now():
    return current_app.config["CLOCK"]()


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise s.ValidationError("Request body must be a JSON object")
    return data


@bp.errorhandler(s.ServiceError)
def service_error(exc):
    payload = {"error": exc.message}
    if exc.field:
        payload["field"] = exc.field
    return jsonify(payload), exc.status


# --- auth -------------------------------------------------------------------

@bp.post("/login")
def login():
    data = body()
    username, password = data.get("username", ""), data.get("password", "")
    # DEF-02: non-string values reached sqlite3 parameter binding / the hash
    # check and raised, giving HTTP 500. Validate types at the boundary.
    if not isinstance(username, str) or not isinstance(password, str):
        raise s.ValidationError("username and password must be strings")
    user, outcome = authenticate(get_db(), username, password, now())
    if outcome == "locked":
        current_app.logger.warning("login_locked", extra={"username": data.get("username")})
        return jsonify(error="Account temporarily locked"), 423
    if user is None:
        current_app.logger.info("login_failed", extra={"username": data.get("username")})
        return jsonify(error="Invalid username or password"), 401
    session.clear()
    session["user_id"] = user["id"]
    return jsonify(user=user)


@bp.post("/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@bp.get("/me")
@api_requires("equipment.view")
def me():
    return jsonify(user=g.user)


# --- equipment --------------------------------------------------------------

@bp.get("/equipment")
@api_requires("equipment.view")
def equipment_list():
    return jsonify(s.search_equipment(get_db(), request.args.get("q"), request.args.get("status"),
                                      request.args.get("location")))


@bp.post("/equipment")
@api_requires("equipment.create")
def equipment_create():
    return jsonify(s.create_equipment(get_db(), body(), g.user["id"], now())), 201


@bp.get("/equipment/<int:eid>")
@api_requires("equipment.view")
def equipment_get(eid):
    return jsonify(s.get_equipment(get_db(), eid))


@bp.patch("/equipment/<int:eid>")
@api_requires("equipment.update")
def equipment_update(eid):
    return jsonify(s.update_equipment(get_db(), eid, body(), g.user["id"], now()))


@bp.delete("/equipment/<int:eid>")
@api_requires("equipment.delete")
def equipment_delete(eid):
    s.delete_equipment(get_db(), eid, g.user["id"], now())
    return "", 204


@bp.post("/equipment/<int:eid>/status")
@api_requires("equipment.status")
def equipment_status(eid):
    return jsonify(s.change_status(get_db(), eid, body().get("status"), g.user["id"], now()))


# --- bookings ---------------------------------------------------------------

@bp.get("/bookings")
@api_requires("booking.view")
def bookings_list():
    eid = request.args.get("equipment_id", type=int)
    try:
        limit = int(request.args.get("limit", 100))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        raise s.ValidationError("limit and offset must be integers") from None
    if not 1 <= limit <= s.PAGE_MAX or offset < 0:
        raise s.ValidationError(f"limit must be 1-{s.PAGE_MAX} and offset >= 0", "limit")
    rows = s.list_bookings(get_db(), g.user, eid, limit=limit, offset=offset)
    resp = jsonify(rows)
    resp.headers["X-Total-Count"] = str(s.count_bookings(get_db(), g.user, eid))
    return resp


@bp.post("/equipment/<int:eid>/bookings")
@api_requires("booking.create")
def booking_create(eid):
    return jsonify(s.create_booking(get_db(), eid, body(), g.user, now())), 201


@bp.post("/bookings/<int:bid>/cancel")
@api_requires("booking.cancel")
def booking_cancel(bid):
    return jsonify(s.cancel_booking(get_db(), bid, g.user, now()))


# --- faults -----------------------------------------------------------------

@bp.get("/faults")
@api_requires("fault.view")
def faults_list():
    return jsonify(s.list_faults(get_db(), request.args.get("status")))


@bp.post("/equipment/<int:eid>/faults")
@api_requires("fault.report")
def fault_report(eid):
    return jsonify(s.report_fault(get_db(), eid, body(), g.user, now())), 201


@bp.post("/faults/<int:fid>/status")
@api_requires("fault.update")
def fault_status(fid):
    return jsonify(s.update_fault_status(get_db(), fid, body().get("status"), g.user, now()))


# --- maintenance ------------------------------------------------------------

@bp.get("/maintenance")
@api_requires("maintenance.view")
def maintenance_list():
    overdue = request.args.get("overdue") in ("1", "true")
    return jsonify(s.list_maintenance(get_db(), now().date(), overdue_only=overdue))


@bp.post("/equipment/<int:eid>/maintenance")
@api_requires("maintenance.schedule")
def maintenance_schedule(eid):
    return jsonify(s.schedule_maintenance(get_db(), eid, body(), g.user, now())), 201


@bp.post("/maintenance/<int:mid>/assign")
@api_requires("maintenance.assign")
def maintenance_assign(mid):
    return jsonify(s.assign_technician(get_db(), mid, body().get("technician_id"), g.user, now()))


@bp.post("/maintenance/<int:mid>/start")
@api_requires("maintenance.work")
def maintenance_start(mid):
    return jsonify(s.start_maintenance(get_db(), mid, g.user, now()))


@bp.post("/maintenance/<int:mid>/complete")
@api_requires("maintenance.work")
def maintenance_complete(mid):
    return jsonify(s.complete_maintenance(get_db(), mid, g.user, now()))


# --- reports ----------------------------------------------------------------

@bp.get("/reports/summary")
@api_requires("report.view")
def report_summary():
    return jsonify(s.summary_report(get_db(), now()))
