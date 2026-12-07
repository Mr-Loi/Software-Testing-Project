"""Q2 functional tests for the web screens that complete the brief's workflows
in the browser: edit equipment, fault status updates, the
maintenance workflow (schedule, assign, start, complete, overdue filter) and
the automatic 'booked' status.
Traceability: REQ-EQ-03, REQ-FT-03, REQ-MT-01..04, REQ-ST-02, REQ-UR-01
"""
from datetime import timedelta

import pytest

from tests.conftest import FIXED_NOW, csrf_from, login, web_login

pytestmark = pytest.mark.integration
TODAY = FIXED_NOW.date().isoformat()


def ids(app):
    c = login(app, "admin")
    return {u: login(app, u).get("/api/me").json["user"]["id"] for u in ("tech1", "tech2")}, c


# --- edit equipment -----------------------------------------------------------
def test_admin_edits_equipment(app, admin_eq):
    c, token = web_login(app, "admin")
    page = c.get(f"/equipment/{admin_eq['id']}/edit")
    assert page.status_code == 200 and b'value="Centrifuge"' in page.data
    r = c.post(f"/equipment/{admin_eq['id']}/edit", data={"csrf_token": token, "asset_tag": "LAB-0100",
                                                          "name": "Centrifuge v2", "location": "Bio Lab 3",
                                                          "description": "Serviced"}, follow_redirects=True)
    assert b"Equipment updated." in r.data and b"Centrifuge v2" in r.data and b"Bio Lab 3" in r.data


def test_edit_shows_field_error(app, admin_eq):
    c, token = web_login(app, "admin")
    r = c.post(f"/equipment/{admin_eq['id']}/edit", data={"csrf_token": token, "asset_tag": "BAD", "name": "x",
                                                          "location": "y", "description": ""})
    assert r.status_code == 400 and b"LAB-0000 format" in r.data and b'aria-invalid="true"' in r.data


def test_edit_missing_equipment_is_404(app):
    c, _ = web_login(app, "admin")
    assert c.get("/equipment/999/edit").status_code == 404


@pytest.mark.parametrize("user", ["tech1", "staff1"])
def test_only_admin_can_edit(app, admin_eq, user):
    c, token = web_login(app, user)
    assert c.get(f"/equipment/{admin_eq['id']}/edit").status_code == 403
    assert c.post(f"/equipment/{admin_eq['id']}/edit", data={"csrf_token": token, "name": "hacked"}).status_code == 403


# --- fault status ---------------------------------------------------------------
@pytest.fixture
def fault(as_role, admin_eq):
    return as_role("staff1").post(f"/api/equipment/{admin_eq['id']}/faults",
                                  json={"description": "Lid latch is broken", "severity": "medium"}).json


def test_technician_progresses_fault_in_browser(app, fault):
    c, token = web_login(app, "tech1")
    page = c.get("/faults").data
    assert b"Start work" in page and b"Resolve" in page
    r = c.post(f"/faults/{fault['id']}/status", data={"csrf_token": token, "status": "in_progress"},
               follow_redirects=True)
    assert b"Fault marked in progress." in r.data
    r = c.post(f"/faults/{fault['id']}/status", data={"csrf_token": token, "status": "resolved"},
               follow_redirects=True)
    assert b"Fault marked resolved." in r.data
    r = c.post(f"/faults/{fault['id']}/status", data={"csrf_token": token, "status": "open"}, follow_redirects=True)
    assert b"Invalid fault transition" in r.data


def test_fault_update_from_equipment_page_returns_there(app, fault, admin_eq):
    c, token = web_login(app, "tech1")
    back = f"/equipment/{admin_eq['id']}"
    assert b"Start work" in c.get(back).data
    r = c.post(f"/faults/{fault['id']}/status", data={"csrf_token": token, "status": "resolved", "back": back})
    assert r.location == back
    r = c.post(f"/faults/{fault['id']}/status", data={"csrf_token": token, "status": "resolved",
                                                      "back": "https://evil.example"})
    assert r.location == "/faults"


def test_staff_cannot_update_fault_and_sees_no_buttons(app, fault):
    c, token = web_login(app, "staff1")
    assert b"Start work" not in c.get("/faults").data
    assert c.post(f"/faults/{fault['id']}/status", data={"csrf_token": token, "status": "resolved"}).status_code == 403


def test_fault_filter(app, fault, as_role):
    c, _ = web_login(app, "admin")
    assert b"Lid latch" in c.get("/faults?status=open").data
    assert b"Lid latch" not in c.get("/faults?status=resolved").data
    assert b"Lid latch" in c.get("/faults?status=nonsense").data  # unknown filter falls back to all


# --- maintenance workflow ---------------------------------------------------------
def test_full_maintenance_workflow_in_browser(app, admin_eq):
    tech_ids, api = ids(app)
    admin, token = web_login(app, "admin")
    page = admin.get(f"/maintenance?equipment_id={admin_eq['id']}")
    assert b"Schedule maintenance" in page.data and f'value="{admin_eq["id"]}" selected'.encode() in page.data
    r = admin.post("/maintenance", data={"csrf_token": token, "equipment_id": admin_eq["id"], "task": "Rotor check",
                                         "scheduled_date": TODAY, "technician_id": ""}, follow_redirects=True)
    assert b"Maintenance scheduled." in r.data and b"Unassigned" in r.data
    mid = api.get("/api/maintenance").json[0]["id"]

    r = admin.post(f"/maintenance/{mid}/assign", data={"csrf_token": token, "technician_id": tech_ids["tech1"]},
                   follow_redirects=True)
    assert b"Technician assigned." in r.data

    other, t2 = web_login(app, "tech2")
    assert b"Start<span" not in other.get("/maintenance").data  # not their task: no button
    r = other.post(f"/maintenance/{mid}/start", data={"csrf_token": t2}, follow_redirects=True)
    assert b"Only the assigned technician" in r.data

    tech, t1 = web_login(app, "tech1")
    assert b"Start<span" in tech.get("/maintenance").data
    r = tech.post(f"/maintenance/{mid}/start", data={"csrf_token": t1}, follow_redirects=True)
    assert b"Maintenance started." in r.data
    assert api.get(f"/api/equipment/{admin_eq['id']}").json["status"] == "under_maintenance"
    r = tech.post(f"/maintenance/{mid}/complete", data={"csrf_token": t1}, follow_redirects=True)
    assert b"Maintenance completed." in r.data
    assert api.get(f"/api/equipment/{admin_eq['id']}").json["status"] == "available"


@pytest.mark.parametrize("data,message", [
    ({"equipment_id": "", "task": "x", "scheduled_date": TODAY}, b"Choose the equipment"),
    ({"equipment_id": "abc", "task": "x", "scheduled_date": TODAY}, b"must be chosen from the list"),
    ({"equipment_id": "{eid}", "task": "", "scheduled_date": TODAY}, b"task is required"),
    ({"equipment_id": "{eid}", "task": "x", "scheduled_date": "2026-11-15"}, b"cannot be in the past"),
    ({"equipment_id": "{eid}", "task": "x", "scheduled_date": TODAY, "technician_id": "zz"}, b"must be chosen"),
    ({"equipment_id": "999", "task": "x", "scheduled_date": TODAY}, b"Equipment not found"),
])
def test_schedule_validation_errors_shown(app, admin_eq, data, message):
    c, token = web_login(app, "admin")
    data = {k: v.replace("{eid}", str(admin_eq["id"])) for k, v in data.items()}
    r = c.post("/maintenance", data={"csrf_token": token, **data})
    assert r.status_code == 400
    assert message in r.data
    assert b'role="alert"' in r.data or b'aria-invalid="true"' in r.data


@pytest.mark.parametrize("path", ["/maintenance", "/maintenance/1/assign"])
def test_technician_cannot_schedule_or_assign(app, path):
    c, token = web_login(app, "tech1")
    assert c.post(path, data={"csrf_token": token}).status_code == 403


@pytest.mark.parametrize("path", ["/maintenance", "/maintenance/1/start", "/maintenance/1/complete"])
def test_staff_cannot_use_maintenance(app, path):
    c, token = web_login(app, "staff1")
    method = c.get if path == "/maintenance" else (lambda p: c.post(p, data={"csrf_token": token}))
    assert method(path).status_code == 403


def test_overdue_filter(app, admin_eq, clock, as_role):
    as_role("admin").post(f"/api/equipment/{admin_eq['id']}/maintenance", json={"task": "PAT test",
                                                                              "scheduled_date": TODAY})
    c, _ = web_login(app, "admin")
    assert b"No maintenance overdue." in c.get("/maintenance?overdue=1").data
    clock.now = FIXED_NOW + timedelta(days=1)
    page = c.get("/maintenance?overdue=1").data
    assert b"PAT test" in page and b"(overdue)" in page


def test_new_forms_require_csrf(app, admin_eq):
    c, _ = web_login(app, "admin")
    for path in [f"/equipment/{admin_eq['id']}/edit", "/maintenance", "/faults/1/status", "/maintenance/1/start"]:
        assert c.post(path, data={}).status_code == 400, path


# --- booked status shown in the UI -------------------------------------------------
def test_booked_status_appears_and_clears_with_time(app, admin_eq, as_role, clock):
    start = FIXED_NOW + timedelta(hours=1)
    as_role("staff1").post(f"/api/equipment/{admin_eq['id']}/bookings",
                           json={"start_time": start.strftime("%Y-%m-%dT%H:%M"),
                                 "end_time": (start + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")})
    c, _ = web_login(app, "admin")
    assert b"badge available" in c.get(f"/equipment/{admin_eq['id']}").data
    clock.now = start
    detail = c.get(f"/equipment/{admin_eq['id']}").data
    assert b"badge booked" in detail and b"set automatically" in detail
    assert as_role("admin").get("/api/reports/summary").json["equipment_by_status"]["booked"] == 1
    clock.now = start + timedelta(hours=1)
    assert b"badge available" in c.get(f"/equipment/{admin_eq['id']}").data


def test_manual_status_menu_no_longer_offers_booked(app, admin_eq):
    c, _ = web_login(app, "admin")
    page = c.get(f"/equipment/{admin_eq['id']}").data
    assert b'<option value="booked"' not in page and b'<option value="out_of_service"' in page


def test_csrf_helper_still_works_after_navigation(app):
    c, token = web_login(app, "admin")
    assert token == csrf_from(c.get("/maintenance"))
