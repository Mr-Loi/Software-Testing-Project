"""Shared fixtures.

The clock is frozen at Monday 2026-11-16 09:00 so date/time rules
(bookings in the past, overdue maintenance, 90-day horizon) are deterministic.
"""
import os
import re
from datetime import datetime

import pytest

os.environ.setdefault("LABTRACK_HASH_METHOD", "pbkdf2:sha256:1000")

from app import create_app  # noqa: E402
from app.auth import create_user
from app.db import connect, init_db

FIXED_NOW = datetime(2026, 11, 16, 9, 0)

PASSWORDS = {"admin": "Admin#2026", "tech1": "Tech#2026", "tech2": "Tech#2026",
             "staff1": "Staff#2026", "staff2": "Staff#2026"}
ROLES = {"admin": "admin", "tech1": "technician", "tech2": "technician",
         "staff1": "staff", "staff2": "staff"}


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock(FIXED_NOW)


# --- unit-level: raw connection, no Flask ----------------------------------

@pytest.fixture
def conn():
    c = connect(":memory:")
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def users(conn):
    ids = {u: create_user(conn, u, PASSWORDS[u], ROLES[u]) for u in PASSWORDS}
    return {u: {"id": ids[u], "username": u, "role": ROLES[u]} for u in ids}


@pytest.fixture
def equipment(conn, users):
    from app import services as s
    return s.create_equipment(conn, {"asset_tag": "LAB-0001", "name": "Oscilloscope", "location": "G.12"},
                              users["admin"]["id"], FIXED_NOW)


# --- integration-level: Flask app + test client -----------------------------

@pytest.fixture
def app(tmp_path, clock):
    db_path = str(tmp_path / "test.sqlite")
    application = create_app({"DATABASE": db_path, "TESTING": True, "SECRET_KEY": "test", "CLOCK": clock})
    c = connect(db_path)
    init_db(c)
    for u in PASSWORDS:
        create_user(c, u, PASSWORDS[u], ROLES[u])
    c.close()
    return application


@pytest.fixture
def client(app):
    return app.test_client()


def login(app, username):
    c = app.test_client()
    r = c.post("/api/login", json={"username": username, "password": PASSWORDS[username]})
    assert r.status_code == 200, r.json
    return c


@pytest.fixture
def as_role(app):
    """as_role('admin') -> logged-in test client."""
    cache = {}

    def get(username):
        if username not in cache:
            cache[username] = login(app, username)
        return cache[username]
    return get


def web_login(app, username):
    c = app.test_client()
    page = c.get("/login")
    token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data).group(1).decode()
    r = c.post("/login", data={"username": username, "password": PASSWORDS[username], "csrf_token": token})
    assert r.status_code == 302
    # Login rotates the session (session fixation defence), which discards the
    # pre-login CSRF token. Fetch a fresh one from an authenticated page.
    return c, csrf_from(c.get("/"))


def csrf_from(response):
    return re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()


@pytest.fixture
def admin_eq(as_role):
    r = as_role("admin").post("/api/equipment", json={"asset_tag": "LAB-0100", "name": "Centrifuge",
                                                       "location": "Bio Lab 2", "description": "Micro"})
    assert r.status_code == 201
    return r.json


def pytest_configure(config):
    os.environ.setdefault("LABTRACK_SECRET", "test")
