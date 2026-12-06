"""Authentication, roles and permission checks."""
import os
from datetime import datetime, timedelta
from functools import wraps

from flask import g, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db

ROLES = ("admin", "technician", "staff")
MAX_FAILED_LOGINS = 5
LOCKOUT = timedelta(minutes=15)
# Tests use a cheaper hash so the suite stays fast; production default is scrypt.
HASH_METHOD = os.environ.get("LABTRACK_HASH_METHOD", "scrypt")

# Permission matrix: action -> roles allowed. Single source of truth used by
# both the API and the HTML views, and by the permission tests.
PERMISSIONS = {
    "equipment.view": {"admin", "technician", "staff"},
    "equipment.create": {"admin"},
    "equipment.update": {"admin"},
    "equipment.delete": {"admin"},
    "equipment.status": {"admin", "technician"},
    "booking.create": {"admin", "staff"},
    "booking.view": {"admin", "technician", "staff"},
    "booking.cancel": {"admin", "staff"},
    "fault.report": {"admin", "technician", "staff"},
    "fault.view": {"admin", "technician", "staff"},
    "fault.update": {"admin", "technician"},
    "maintenance.view": {"admin", "technician"},
    "maintenance.schedule": {"admin"},
    "maintenance.assign": {"admin"},
    "maintenance.work": {"admin", "technician"},
    "report.view": {"admin", "technician"},
}


def can(role, action):
    return role in PERMISSIONS.get(action, set())


def create_user(conn, username, password, role):
    if role not in ROLES:
        raise ValueError("invalid role")
    cur = conn.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?,?,?)",
        (username, generate_password_hash(password, method=HASH_METHOD), role),
    )
    return cur.lastrowid


def authenticate(conn, username, password, now):
    """Return user dict, or None. Applies lockout after repeated failures."""
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if row is None:
        # Still run a hash check to keep timing similar for unknown users.
        check_password_hash(generate_password_hash("x", method=HASH_METHOD), password or "")
        return None, "invalid"
    if row["locked_until"] and datetime.fromisoformat(row["locked_until"]) > now:
        return None, "locked"
    if not check_password_hash(row["password_hash"], password or ""):
        failed = row["failed_logins"] + 1
        locked_until = (now + LOCKOUT).isoformat() if failed >= MAX_FAILED_LOGINS else None
        conn.execute("UPDATE users SET failed_logins = ?, locked_until = ? WHERE id = ?",
                     (0 if locked_until else failed, locked_until, row["id"]))
        return None, "locked" if locked_until else "invalid"
    conn.execute("UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = ?", (row["id"],))
    return {"id": row["id"], "username": row["username"], "role": row["role"]}, "ok"


def load_current_user():
    g.user = None
    uid = session.get("user_id")
    if uid is not None:
        row = get_db().execute("SELECT id, username, role FROM users WHERE id = ?", (uid,)).fetchone()
        if row:
            g.user = dict(row)


def api_requires(action):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if g.user is None:
                return jsonify(error="Authentication required"), 401
            if not can(g.user["role"], action):
                return jsonify(error="Forbidden"), 403
            return fn(*a, **kw)
        return wrapper
    return deco


def web_requires(action):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if g.user is None:
                return redirect(url_for("web.login", next=request.path))
            if not can(g.user["role"], action):
                return ("<h1>403 Forbidden</h1><p>You do not have permission to view this page.</p>", 403)
            return fn(*a, **kw)
        return wrapper
    return deco
