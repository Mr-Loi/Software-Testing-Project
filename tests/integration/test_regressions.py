"""Regression tests: one or more per defect in docs/defect-log.md.

Each test was run against the unfixed code first to confirm it reproduces the
defect (evidence/run2_regressions_before_fix.txt), then kept permanently in
the suite so the defect cannot silently return.
"""
from datetime import UTC, datetime, timedelta

import pytest

from tests.conftest import FIXED_NOW, web_login

pytestmark = [pytest.mark.integration, pytest.mark.regression]
TOMORROW = (FIXED_NOW + timedelta(days=1)).date().isoformat()


@pytest.fixture
def no_raise(app):
    app.config["PROPAGATE_EXCEPTIONS"] = False
    return app


# DEF-01 ---------------------------------------------------------------------
@pytest.mark.parametrize("status", [[], {}, ["resolved"], 5, None, True])
def test_def01_fault_status_non_string_is_400(no_raise, as_role, admin_eq, status):
    f = as_role("staff1").post(f"/api/equipment/{admin_eq['id']}/faults",
                               json={"description": "Broken handle here", "severity": "low"}).json
    r = as_role("tech1").post(f"/api/faults/{f['id']}/status", json={"status": status})
    assert r.status_code == 400 and r.json["field"] == "status"


@pytest.mark.parametrize("status", [[], {}, 5])
def test_def01_equipment_status_non_string_is_400(no_raise, as_role, admin_eq, status):
    r = as_role("tech1").post(f"/api/equipment/{admin_eq['id']}/status", json={"status": status})
    assert r.status_code == 400


# DEF-02 ---------------------------------------------------------------------
@pytest.mark.parametrize("body", [{"username": []}, {"username": {}, "password": "x"},
                                  {"username": "admin", "password": ["Admin#2026"]}, {"username": 1, "password": 2}])
def test_def02_login_non_string_credentials_is_400(no_raise, client, body):
    assert client.post("/api/login", json=body).status_code == 400

# DEF-03, DEF-04 and DEF-06 investigated by Mohammed (Q4). See docs/defect-log.md.
# DEF-03 / DEF-04 are covered by tests/performance/test_reliability.py
# (fault-injection atomicity tests). DEF-05:
def test_def05_completing_maintenance_respects_open_critical_fault(as_role, admin_eq):
    admin, tech = as_role("admin"), as_role("tech1")
    tech_id = tech.get("/api/me").json["user"]["id"]
    m = admin.post(f"/api/equipment/{admin_eq['id']}/maintenance",
                   json={"task": "Service", "scheduled_date": "2026-11-16", "technician_id": tech_id}).json
    tech.post(f"/api/maintenance/{m['id']}/start")
    f = as_role("staff1").post(f"/api/equipment/{admin_eq['id']}/faults",
                               json={"description": "Casing cracked badly", "severity": "critical"}).json
    r = tech.post(f"/api/maintenance/{m['id']}/complete")
    assert r.status_code == 200 and r.json["status"] == "completed"
    assert admin.get(f"/api/equipment/{admin_eq['id']}").json["status"] == "out_of_service"
    # once the critical fault is resolved and a follow-up job is completed, it becomes available
    tech.post(f"/api/faults/{f['id']}/status", json={"status": "resolved"})
    m2 = admin.post(f"/api/equipment/{admin_eq['id']}/maintenance",
                    json={"task": "Replace casing", "scheduled_date": "2026-11-16", "technician_id": tech_id}).json
    tech.post(f"/api/maintenance/{m2['id']}/start")
    tech.post(f"/api/maintenance/{m2['id']}/complete")
    assert admin.get(f"/api/equipment/{admin_eq['id']}").json["status"] == "available"


# DEF-06 ---------------------------------------------------------------------
def test_def06_bookings_list_is_paginated(as_role, admin_eq):
    admin = as_role("admin")
    for h in range(8, 20):
        admin.post(f"/api/equipment/{admin_eq['id']}/bookings",
                   json={"start_time": f"{TOMORROW}T{h:02d}:00", "end_time": f"{TOMORROW}T{h:02d}:30"})
    r = admin.get("/api/bookings?limit=5&offset=10")
    assert r.status_code == 200 and len(r.json) == 2 and r.headers["X-Total-Count"] == "12"
    assert len(admin.get("/api/bookings").json) == 12
    assert admin.get("/api/bookings?limit=0").status_code == 400
    assert admin.get("/api/bookings?limit=501").status_code == 400
    assert admin.get("/api/bookings?offset=-1").status_code == 400


# DEF-08 / DEF-09 --------------------------------------------------------------
def test_def08_browser_404_is_html_page(app):
    c, _ = web_login(app, "staff1")
    r = c.get("/equipment/999", headers={"Accept": "text/html"})
    assert r.status_code == 404 and r.mimetype == "text/html"
    assert b"Page not found" in r.data and b'href="/equipment"' in r.data


def test_def08_api_404_stays_json(as_role):
    r = as_role("admin").get("/api/equipment/999")
    assert r.status_code == 404 and r.is_json


def test_def09_forbidden_page_uses_site_layout(app):
    c, _ = web_login(app, "staff1")
    r = c.get("/maintenance")
    assert r.status_code == 403 and b"Skip to main content" in r.data and b"permission" in r.data


# DEF-10 ---------------------------------------------------------------------
@pytest.mark.parametrize("utc,expected", [
    (datetime(2026, 7, 1, 9, 30, tzinfo=UTC), datetime(2026, 7, 1, 10, 30)),     # BST (UTC+1)
    (datetime(2026, 11, 16, 9, 30, tzinfo=UTC), datetime(2026, 11, 16, 9, 30)),  # GMT
    (datetime(2026, 3, 29, 0, 59, tzinfo=UTC), datetime(2026, 3, 29, 0, 59)),    # 1 min before change
    (datetime(2026, 3, 29, 1, 0, tzinfo=UTC), datetime(2026, 3, 29, 2, 0)),      # clocks go forward
])
def test_def10_clock_is_uk_local_time(utc, expected):
    from app.clock import uk_now
    assert uk_now(lambda: utc) == expected


def test_def10_booking_form_states_timezone(app, admin_eq):
    c, _ = web_login(app, "staff1")
    assert b"UK time" in c.get(f"/equipment/{admin_eq['id']}").data


# DEF-11 ---------------------------------------------------------------------
def test_def11_detail_page_hides_past_bookings(app, as_role, admin_eq, clock):
    as_role("staff1").post(f"/api/equipment/{admin_eq['id']}/bookings",
                           json={"start_time": f"{TOMORROW}T10:00", "end_time": f"{TOMORROW}T11:00"})
    c, _ = web_login(app, "admin")
    assert b"staff1" in c.get(f"/equipment/{admin_eq['id']}").data
    clock.now = FIXED_NOW + timedelta(days=2)
    assert b"staff1" not in c.get(f"/equipment/{admin_eq['id']}").data


# DEF-12 ---------------------------------------------------------------------
@pytest.mark.parametrize("q,expected", [("_", ["LAB-0601"]), ("%", ["LAB-0602"]), ("100%", ["LAB-0602"])])
def test_def12_search_treats_wildcards_literally(as_role, q, expected):
    admin = as_role("admin")
    admin.post("/api/equipment", json={"asset_tag": "LAB-0601", "name": "probe_x", "location": "A"})
    admin.post("/api/equipment", json={"asset_tag": "LAB-0602", "name": "Dimmer 100%", "location": "A"})
    admin.post("/api/equipment", json={"asset_tag": "LAB-0603", "name": "Plain", "location": "A"})
    assert [e["asset_tag"] for e in admin.get("/api/equipment", query_string={"q": q}).json] == expected
