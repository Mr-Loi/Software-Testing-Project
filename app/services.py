"""Domain/business logic. Pure functions over a sqlite3 connection.

Every function takes `conn` and, where time matters, `now` (a naive UTC
datetime) so tests can control the clock deterministically.
"""
import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ServiceError(Exception):
    status = 400

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


class ValidationError(ServiceError):
    status = 400


class NotFound(ServiceError):
    status = 404


class Conflict(ServiceError):
    status = 409


class Forbidden(ServiceError):
    status = 403


# ---------------------------------------------------------------------------
# Constants / business rules
# ---------------------------------------------------------------------------

ASSET_TAG_RE = re.compile(r"^LAB-\d{4}$")
NAME_MAX = 100
LOCATION_MAX = 100
DESCRIPTION_MAX = 500
FAULT_DESC_MIN = 10
FAULT_DESC_MAX = 1000

BOOKING_MIN = timedelta(minutes=15)
BOOKING_MAX = timedelta(hours=72)
BOOKING_HORIZON = timedelta(days=90)  # how far ahead a booking may start
STAFF_ACTIVE_BOOKING_LIMIT = 3

STATUSES = ("available", "booked", "under_maintenance", "out_of_service")
SEVERITIES = ("low", "medium", "high", "critical")

# Allowed *manual* status transitions (from -> set of to).
# 'booked' is system-managed (ISS-04): sync_booking_status() sets it while an
# active booking covers the current time and clears it afterwards, so users
# cannot set or clear it by hand.
TRANSITIONS = {
    "available": {"under_maintenance", "out_of_service"},
    "booked": {"under_maintenance", "out_of_service"},
    "under_maintenance": {"available", "out_of_service"},
    "out_of_service": {"under_maintenance"},
}

BOOKABLE_STATUSES = {"available", "booked"}

ISO = "%Y-%m-%dT%H:%M"


@contextmanager
def atomic(conn, immediate=False):
    """Run a group of writes as one transaction (DEF-03/DEF-04).

    The connection is in autocommit mode, so without this every statement
    commits on its own and a failure part-way leaves partial data. Nested use
    joins the outer transaction. immediate=True takes the write lock up front,
    which closes check-then-act races (booking conflict check).
    """
    if conn.in_transaction:
        yield
        return
    conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def _fmt(dt):
    return dt.strftime(ISO)


def parse_datetime(value, field):
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string in format YYYY-MM-DDTHH:MM", field)
    try:
        return datetime.strptime(value.strip(), ISO)
    except ValueError:
        raise ValidationError(f"{field} must be in format YYYY-MM-DDTHH:MM", field) from None


def parse_date(value, field):
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string in format YYYY-MM-DD", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ValidationError(f"{field} must be in format YYYY-MM-DD", field) from None


def _require_text(data, field, max_len, min_len=1, required=True):
    value = data.get(field)
    if value is None:
        if required:
            raise ValidationError(f"{field} is required", field)
        return ""
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be text", field)
    value = value.strip()
    if len(value) < min_len:
        if min_len == 1:
            raise ValidationError(f"{field} is required", field)
        raise ValidationError(f"{field} must be at least {min_len} characters", field)
    if len(value) > max_len:
        raise ValidationError(f"{field} must be at most {max_len} characters", field)
    return value


def audit(conn, now, user_id, action, entity, entity_id=None, detail=None):
    conn.execute(
        "INSERT INTO audit_log (at, user_id, action, entity, entity_id, detail) VALUES (?,?,?,?,?,?)",
        (_fmt(now), user_id, action, entity, entity_id, detail),
    )


# ---------------------------------------------------------------------------
# Equipment
# ---------------------------------------------------------------------------


def validate_equipment(data, partial=False):
    out = {}
    if not partial or "asset_tag" in data:
        tag = data.get("asset_tag")
        if not isinstance(tag, str) or not ASSET_TAG_RE.match(tag.strip().upper()):
            raise ValidationError("asset_tag must match LAB-0000 format", "asset_tag")
        out["asset_tag"] = tag.strip().upper()
    if not partial or "name" in data:
        out["name"] = _require_text(data, "name", NAME_MAX)
    if not partial or "location" in data:
        out["location"] = _require_text(data, "location", LOCATION_MAX)
    if not partial or "description" in data:
        out["description"] = _require_text(data, "description", DESCRIPTION_MAX, min_len=0, required=False)
    return out


def get_equipment(conn, equipment_id):
    row = conn.execute("SELECT * FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
    if row is None:
        raise NotFound("Equipment not found")
    return dict(row)


def create_equipment(conn, data, user_id, now):
    clean = validate_equipment(data)
    try:
        cur = conn.execute(
            "INSERT INTO equipment (asset_tag, name, description, location, status, created_at)"
            " VALUES (?,?,?,?, 'available', ?)",
            (clean["asset_tag"], clean["name"], clean["description"], clean["location"], _fmt(now)),
        )
    except Exception as exc:  # sqlite3.IntegrityError
        if "UNIQUE" in str(exc):
            raise Conflict("asset_tag already exists", "asset_tag") from None
        raise
    audit(conn, now, user_id, "create", "equipment", cur.lastrowid)
    return get_equipment(conn, cur.lastrowid)


def update_equipment(conn, equipment_id, data, user_id, now):
    get_equipment(conn, equipment_id)
    clean = validate_equipment(data, partial=True)
    if not clean:
        raise ValidationError("No updatable fields supplied")
    sets = ", ".join(f"{k} = ?" for k in clean)
    try:
        # column names come from validate_equipment's fixed whitelist, never from user input
        conn.execute(f"UPDATE equipment SET {sets} WHERE id = ?", (*clean.values(), equipment_id))  # noqa: S608  # nosec B608
    except Exception as exc:
        if "UNIQUE" in str(exc):
            raise Conflict("asset_tag already exists", "asset_tag") from None
        raise
    audit(conn, now, user_id, "update", "equipment", equipment_id, ",".join(clean))
    return get_equipment(conn, equipment_id)


def delete_equipment(conn, equipment_id, user_id, now):
    get_equipment(conn, equipment_id)
    future = conn.execute(
        "SELECT COUNT(*) FROM bookings WHERE equipment_id = ? AND status = 'active' AND end_time > ?",
        (equipment_id, _fmt(now)),
    ).fetchone()[0]
    if future:
        raise Conflict("Cannot delete equipment with active or upcoming bookings")
    open_faults = conn.execute(
        "SELECT COUNT(*) FROM faults WHERE equipment_id = ? AND status != 'resolved'", (equipment_id,)
    ).fetchone()[0]
    if open_faults:
        raise Conflict("Cannot delete equipment with unresolved faults")
    conn.execute("DELETE FROM equipment WHERE id = ?", (equipment_id,))
    audit(conn, now, user_id, "delete", "equipment", equipment_id)


def _escape_like(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_equipment(conn, q=None, status=None, location=None):
    sql = "SELECT * FROM equipment WHERE 1=1"
    params = []
    if q:
        # DEF-12: escape LIKE wildcards so '%' and '_' are matched literally.
        sql += " AND (name LIKE ? ESCAPE '\\' OR asset_tag LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\')"
        like = f"%{_escape_like(q)}%"
        params += [like, like, like]
    if status:
        if status not in STATUSES:
            raise ValidationError("Unknown status filter", "status")
        sql += " AND status = ?"
        params.append(status)
    if location:
        sql += " AND location LIKE ? ESCAPE '\\'"
        params.append(f"%{_escape_like(location)}%")
    sql += " ORDER BY asset_tag"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def change_status(conn, equipment_id, new_status, user_id, now, reason="manual"):
    eq = get_equipment(conn, equipment_id)
    if not isinstance(new_status, str) or new_status not in STATUSES:
        raise ValidationError("Unknown status", "status")
    current = eq["status"]
    if new_status == current:
        return eq
    if new_status not in TRANSITIONS[current]:
        raise Conflict(f"Invalid status transition {current} -> {new_status}", "status")
    conn.execute("UPDATE equipment SET status = ? WHERE id = ?", (new_status, equipment_id))
    audit(conn, now, user_id, "status", "equipment", equipment_id, f"{current}->{new_status} ({reason})")
    return get_equipment(conn, equipment_id)


def sync_booking_status(conn, now):
    """ISS-04: keep 'booked' in step with real bookings.

    available -> booked while an active booking covers `now`;
    booked -> available once none does. Equipment under maintenance or out of
    service is never touched. Returns the ids that changed.
    """
    stamp = _fmt(now)
    # Runs on every request, so it starts from the (few) bookings active right
    # now via idx_bookings_active instead of scanning all equipment.
    with atomic(conn):
        to_booked = [r[0] for r in conn.execute(
            "SELECT DISTINCT e.id FROM bookings b JOIN equipment e ON e.id = b.equipment_id"
            " WHERE b.status = 'active' AND b.start_time <= ? AND b.end_time > ? AND e.status = 'available'"
            " ORDER BY e.id", (stamp, stamp))]
        to_free = [r[0] for r in conn.execute(
            "SELECT id FROM equipment WHERE status = 'booked' AND NOT EXISTS (SELECT 1 FROM bookings b"
            " WHERE b.equipment_id = equipment.id AND b.status = 'active' AND b.start_time <= ? AND b.end_time > ?)",
            (stamp, stamp))]
        for eid in to_booked:
            conn.execute("UPDATE equipment SET status = 'booked' WHERE id = ?", (eid,))
            audit(conn, now, None, "status", "equipment", eid, "available->booked (booking started)")
        for eid in to_free:
            conn.execute("UPDATE equipment SET status = 'available' WHERE id = ?", (eid,))
            audit(conn, now, None, "status", "equipment", eid, "booked->available (no active booking)")
    return to_booked + to_free


def list_users(conn, role):
    return [dict(r) for r in conn.execute(
        "SELECT id, username, role FROM users WHERE role = ? ORDER BY username", (role,))]


# ---------------------------------------------------------------------------
# Bookings
# ---------------------------------------------------------------------------


def validate_booking_window(start, end, now):
    if end <= start:
        raise ValidationError("end_time must be after start_time", "end_time")
    if start < now:
        raise ValidationError("start_time cannot be in the past", "start_time")
    duration = end - start
    if duration < BOOKING_MIN:
        raise ValidationError("Booking must be at least 15 minutes", "end_time")
    if duration > BOOKING_MAX:
        raise ValidationError("Booking cannot exceed 72 hours", "end_time")
    if start > now + BOOKING_HORIZON:
        raise ValidationError("Bookings can only be made up to 90 days ahead", "start_time")


def overlaps(a_start, a_end, b_start, b_end):
    """Half-open interval overlap: back-to-back bookings do not conflict."""
    return a_start < b_end and b_start < a_end


def create_booking(conn, equipment_id, data, user, now):
    start = parse_datetime(data.get("start_time"), "start_time")
    end = parse_datetime(data.get("end_time"), "end_time")
    purpose = _require_text(data, "purpose", 200, min_len=0, required=False)
    validate_booking_window(start, end, now)

    # The write lock is taken *before* the conflict check so two concurrent
    # requests cannot both pass the check (check-then-act race).
    with atomic(conn, immediate=True):
        eq = get_equipment(conn, equipment_id)
        if eq["status"] not in BOOKABLE_STATUSES:
            raise Conflict(f"Equipment is {eq['status']} and cannot be booked")

        if user["role"] == "staff":
            active = conn.execute(
                "SELECT COUNT(*) FROM bookings WHERE user_id = ? AND status = 'active' AND end_time > ?",
                (user["id"], _fmt(now)),
            ).fetchone()[0]
            if active >= STAFF_ACTIVE_BOOKING_LIMIT:
                raise Conflict("Staff may hold at most 3 active bookings")

        rows = conn.execute(
            "SELECT start_time, end_time FROM bookings WHERE equipment_id = ? AND status = 'active'",
            (equipment_id,),
        ).fetchall()
        for r in rows:
            if overlaps(start, end, datetime.strptime(r["start_time"], ISO), datetime.strptime(r["end_time"], ISO)):
                raise Conflict("Equipment is already booked for part of that period")

        cur = conn.execute(
            "INSERT INTO bookings (equipment_id, user_id, start_time, end_time, purpose, status, created_at)"
            " VALUES (?,?,?,?,?, 'active', ?)",
            (equipment_id, user["id"], _fmt(start), _fmt(end), purpose, _fmt(now)),
        )
        audit(conn, now, user["id"], "create", "booking", cur.lastrowid)
    sync_booking_status(conn, now)  # a booking that starts now marks the item booked immediately
    return get_booking(conn, cur.lastrowid)


def get_booking(conn, booking_id):
    row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    if row is None:
        raise NotFound("Booking not found")
    return dict(row)


PAGE_MAX = 500


def _booking_filters(user, equipment_id, active_after):
    where, params = " WHERE 1=1", []
    if user["role"] == "staff":
        where += " AND b.user_id = ?"
        params.append(user["id"])
    if equipment_id is not None:
        where += " AND b.equipment_id = ?"
        params.append(equipment_id)
    if active_after is not None:
        where += " AND b.status = 'active' AND b.end_time > ?"
        params.append(_fmt(active_after))
    return where, params


def list_bookings(conn, user, equipment_id=None, limit=None, offset=0, active_after=None):
    """DEF-06: callers can page through results (limit/offset) instead of
    always receiving every booking ever made."""
    where, params = _booking_filters(user, equipment_id, active_after)
    # `where` is built only from fixed literals in _booking_filters; every value is
    # bound as a ? parameter. SAST finding B608/S608 triaged as a false positive
    # (docs/threat-model.md; tests/security/test_security.py::test_sql_injection_in_search).
    base = ("SELECT b.*, e.asset_tag, e.name AS equipment_name, u.username FROM bookings b"
            " JOIN equipment e ON e.id = b.equipment_id JOIN users u ON u.id = b.user_id")
    sql = base + where + " ORDER BY b.start_time, b.id"  # noqa: S608  # nosec B608
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        params += [limit, offset]
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def count_bookings(conn, user, equipment_id=None):
    where, params = _booking_filters(user, equipment_id, None)
    sql = "SELECT COUNT(*) FROM bookings b" + where  # noqa: S608  # nosec B608
    return conn.execute(sql, params).fetchone()[0]


def cancel_booking(conn, booking_id, user, now):
    b = get_booking(conn, booking_id)
    if user["role"] != "admin" and b["user_id"] != user["id"]:
        raise Forbidden("You can only cancel your own bookings")
    if b["status"] == "cancelled":
        raise Conflict("Booking already cancelled")
    if datetime.strptime(b["end_time"], ISO) <= now:
        raise Conflict("Cannot cancel a booking that has already ended")
    conn.execute("UPDATE bookings SET status = 'cancelled' WHERE id = ?", (booking_id,))
    audit(conn, now, user["id"], "cancel", "booking", booking_id)
    sync_booking_status(conn, now)
    return get_booking(conn, booking_id)


# ---------------------------------------------------------------------------
# Faults
# ---------------------------------------------------------------------------


def report_fault(conn, equipment_id, data, user, now):
    get_equipment(conn, equipment_id)
    description = _require_text(data, "description", FAULT_DESC_MAX, min_len=FAULT_DESC_MIN)
    severity = data.get("severity")
    if severity not in SEVERITIES:
        raise ValidationError("severity must be one of low, medium, high, critical", "severity")
    with atomic(conn):
        cur = conn.execute(
            "INSERT INTO faults (equipment_id, reported_by, description, severity, status, reported_at)"
            " VALUES (?,?,?,?, 'open', ?)",
            (equipment_id, user["id"], description, severity, _fmt(now)),
        )
        audit(conn, now, user["id"], "report", "fault", cur.lastrowid, severity)
        # Critical faults take the equipment out of service immediately.
        if severity == "critical":
            eq = get_equipment(conn, equipment_id)
            if eq["status"] != "out_of_service":
                conn.execute("UPDATE equipment SET status = 'out_of_service' WHERE id = ?", (equipment_id,))
                audit(conn, now, user["id"], "status", "equipment", equipment_id,
                      f"{eq['status']}->out_of_service (critical fault)")
    return get_fault(conn, cur.lastrowid)


def get_fault(conn, fault_id):
    row = conn.execute("SELECT * FROM faults WHERE id = ?", (fault_id,)).fetchone()
    if row is None:
        raise NotFound("Fault not found")
    return dict(row)


def list_faults(conn, status=None):
    sql = "SELECT f.*, e.asset_tag, e.name AS equipment_name FROM faults f JOIN equipment e ON e.id = f.equipment_id"
    params = []
    if status:
        sql += " WHERE f.status = ?"
        params.append(status)
    sql += " ORDER BY f.reported_at DESC"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


FAULT_TRANSITIONS = {"open": {"in_progress", "resolved"}, "in_progress": {"resolved"}, "resolved": set()}


def update_fault_status(conn, fault_id, new_status, user, now):
    f = get_fault(conn, fault_id)
    # DEF-01: a JSON list/dict is unhashable, so the dict membership test below
    # raised TypeError (HTTP 500). Reject non-strings first.
    if not isinstance(new_status, str) or new_status not in FAULT_TRANSITIONS:
        raise ValidationError("Unknown fault status", "status")
    if new_status not in FAULT_TRANSITIONS[f["status"]]:
        raise Conflict(f"Invalid fault transition {f['status']} -> {new_status}")
    resolved_at = _fmt(now) if new_status == "resolved" else None
    conn.execute("UPDATE faults SET status = ?, resolved_at = ? WHERE id = ?", (new_status, resolved_at, fault_id))
    audit(conn, now, user["id"], "status", "fault", fault_id, new_status)
    return get_fault(conn, fault_id)


# ---------------------------------------------------------------------------
# Maintenance
# ---------------------------------------------------------------------------


def schedule_maintenance(conn, equipment_id, data, user, now):
    get_equipment(conn, equipment_id)
    task = _require_text(data, "task", 200)
    scheduled = parse_date(data.get("scheduled_date"), "scheduled_date")
    if scheduled < now.date():
        raise ValidationError("scheduled_date cannot be in the past", "scheduled_date")
    tech_id = data.get("technician_id")
    if tech_id is not None:
        _check_technician(conn, tech_id)
    cur = conn.execute(
        "INSERT INTO maintenance (equipment_id, technician_id, task, scheduled_date, status)"
        " VALUES (?,?,?,?, 'scheduled')",
        (equipment_id, tech_id, task, scheduled.isoformat()),
    )
    audit(conn, now, user["id"], "schedule", "maintenance", cur.lastrowid)
    return get_maintenance(conn, cur.lastrowid)


def _check_technician(conn, tech_id):
    if not isinstance(tech_id, int) or isinstance(tech_id, bool):
        raise ValidationError("technician_id must be an integer", "technician_id")
    row = conn.execute("SELECT role FROM users WHERE id = ?", (tech_id,)).fetchone()
    if row is None or row["role"] != "technician":
        raise ValidationError("technician_id must refer to a technician", "technician_id")


def get_maintenance(conn, mid):
    row = conn.execute("SELECT * FROM maintenance WHERE id = ?", (mid,)).fetchone()
    if row is None:
        raise NotFound("Maintenance record not found")
    return dict(row)


def assign_technician(conn, mid, tech_id, user, now):
    m = get_maintenance(conn, mid)
    if m["status"] in ("completed", "cancelled"):
        raise Conflict("Cannot reassign a closed maintenance task")
    _check_technician(conn, tech_id)
    conn.execute("UPDATE maintenance SET technician_id = ? WHERE id = ?", (tech_id, mid))
    audit(conn, now, user["id"], "assign", "maintenance", mid, str(tech_id))
    return get_maintenance(conn, mid)


def start_maintenance(conn, mid, user, now):
    m = get_maintenance(conn, mid)
    _check_can_work(m, user)
    if m["status"] != "scheduled":
        raise Conflict("Only scheduled maintenance can be started")
    with atomic(conn):
        conn.execute("UPDATE maintenance SET status = 'in_progress' WHERE id = ?", (mid,))
        change_status(conn, m["equipment_id"], "under_maintenance", user["id"], now, reason="maintenance started")
    return get_maintenance(conn, mid)


def complete_maintenance(conn, mid, user, now):
    m = get_maintenance(conn, mid)
    _check_can_work(m, user)
    if m["status"] != "in_progress":
        raise Conflict("Only in-progress maintenance can be completed")
    with atomic(conn):
        conn.execute("UPDATE maintenance SET status = 'completed', completed_at = ? WHERE id = ?", (_fmt(now), mid))
        # DEF-05: an unresolved critical fault (possibly reported while the work
        # was in progress) keeps the equipment out of service; otherwise the
        # completed maintenance returns it to service. This is a system
        # transition, so it bypasses the manual TRANSITIONS table.
        open_critical = conn.execute(
            "SELECT COUNT(*) FROM faults WHERE equipment_id = ? AND severity = 'critical' AND status != 'resolved'",
            (m["equipment_id"],),
        ).fetchone()[0]
        target = "out_of_service" if open_critical else "available"
        _set_status_system(conn, m["equipment_id"], target, user["id"], now, "maintenance completed")
        audit(conn, now, user["id"], "complete", "maintenance", mid)
    return get_maintenance(conn, mid)


def _set_status_system(conn, equipment_id, new_status, user_id, now, reason):
    current = get_equipment(conn, equipment_id)["status"]
    if current != new_status:
        conn.execute("UPDATE equipment SET status = ? WHERE id = ?", (new_status, equipment_id))
        audit(conn, now, user_id, "status", "equipment", equipment_id, f"{current}->{new_status} ({reason})")


def _check_can_work(m, user):
    if user["role"] == "admin":
        return
    if user["role"] == "technician" and m["technician_id"] == user["id"]:
        return
    raise Forbidden("Only the assigned technician or an admin can update this task")


def is_overdue(m, today):
    return m["status"] in ("scheduled", "in_progress") and date.fromisoformat(m["scheduled_date"]) < today


def list_maintenance(conn, today, overdue_only=False):
    rows = conn.execute(
        "SELECT m.*, e.asset_tag, e.name AS equipment_name, u.username AS technician"
        " FROM maintenance m JOIN equipment e ON e.id = m.equipment_id"
        " LEFT JOIN users u ON u.id = m.technician_id ORDER BY m.scheduled_date"
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["overdue"] = is_overdue(d, today)
        if not overdue_only or d["overdue"]:
            out.append(d)
    return out


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def summary_report(conn, now):
    by_status = dict.fromkeys(STATUSES, 0)
    for r in conn.execute("SELECT status, COUNT(*) c FROM equipment GROUP BY status"):
        by_status[r["status"]] = r["c"]
    faults = dict.fromkeys(SEVERITIES, 0)
    for r in conn.execute("SELECT severity, COUNT(*) c FROM faults WHERE status != 'resolved' GROUP BY severity"):
        faults[r["severity"]] = r["c"]
    today = now.date()
    maint = list_maintenance(conn, today)
    thirty_days_ago = now - timedelta(days=30)
    completed_recent = sum(
        1 for m in maint
        if m["status"] == "completed" and m["completed_at"]
        and datetime.strptime(m["completed_at"], ISO) >= thirty_days_ago
    )
    total = sum(by_status.values())
    return {
        "equipment_total": total,
        "equipment_by_status": by_status,
        "availability_pct": round(100 * by_status["available"] / total, 1) if total else 0.0,
        "outstanding_faults": faults,
        "outstanding_faults_total": sum(faults.values()),
        "maintenance_scheduled": sum(1 for m in maint if m["status"] in ("scheduled", "in_progress")),
        "maintenance_overdue": sum(1 for m in maint if m["overdue"]),
        "maintenance_completed_30d": completed_recent,
    }
