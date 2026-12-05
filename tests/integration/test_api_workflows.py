"""Q2 Functional & integration tests through the HTTP API.

Covers end-to-end workflows across components (API -> services -> SQLite),
persistence across app restarts, error handling and cross-feature business
rules. Traceability: REQ-EQ, REQ-BK, REQ-FT, REQ-MT, REQ-ST, REQ-RP, REQ-DM
"""
from datetime import timedelta

import pytest

from app import create_app
from tests.conftest import FIXED_NOW, login

pytestmark = pytest.mark.integration

TOMORROW = (FIXED_NOW + timedelta(days=1)).date().isoformat()


def slot(h1, h2):
    return {"start_time": f"{TOMORROW}T{h1}", "end_time": f"{TOMORROW}T{h2}"}


def test_full_equipment_lifecycle(as_role):
    admin = as_role("admin")
    r = admin.post("/api/equipment", json={"asset_tag": "LAB-0200", "name": "Microscope", "location": "Bio 1"})
    assert r.status_code == 201
    eid = r.json["id"]
    assert admin.get(f"/api/equipment/{eid}").json["name"] == "Microscope"
    assert admin.patch(f"/api/equipment/{eid}", json={"location": "Bio 3"}).json["location"] == "Bio 3"
    assert [e["asset_tag"] for e in admin.get("/api/equipment?q=micro").json] == ["LAB-0200"]
    assert admin.delete(f"/api/equipment/{eid}").status_code == 204
    assert admin.get(f"/api/equipment/{eid}").status_code == 404


def test_validation_errors_return_400_with_field(as_role):
    r = as_role("admin").post("/api/equipment", json={"asset_tag": "BAD", "name": "x", "location": "y"})
    assert r.status_code == 400 and r.json["field"] == "asset_tag"


def test_duplicate_tag_returns_409(as_role, admin_eq):
    r = as_role("admin").post("/api/equipment", json={"asset_tag": admin_eq["asset_tag"], "name": "x",
                                                      "location": "y"})
    assert r.status_code == 409


def test_booking_workflow_and_conflict(as_role, admin_eq):
    eid = admin_eq["id"]
    s1, s2 = as_role("staff1"), as_role("staff2")
    r = s1.post(f"/api/equipment/{eid}/bookings", json={**slot("10:00", "12:00"), "purpose": "Practical"})
    assert r.status_code == 201
    assert s2.post(f"/api/equipment/{eid}/bookings", json=slot("11:00", "13:00")).status_code == 409
    assert s2.post(f"/api/equipment/{eid}/bookings", json=slot("12:00", "13:00")).status_code == 201
    # staff1 can only see their own booking, admin sees both
    assert len(s1.get("/api/bookings").json) == 1
    assert len(as_role("admin").get(f"/api/bookings?equipment_id={eid}").json) == 2
    # staff2 cannot cancel staff1's booking
    assert s2.post(f"/api/bookings/{r.json['id']}/cancel").status_code == 403
    assert s1.post(f"/api/bookings/{r.json['id']}/cancel").json["status"] == "cancelled"
    assert s2.post(f"/api/equipment/{eid}/bookings", json=slot("10:00", "11:00")).status_code == 201


def test_critical_fault_blocks_bookings_until_repaired(as_role, admin_eq):
    eid = admin_eq["id"]
    staff, tech, admin = as_role("staff1"), as_role("tech1"), as_role("admin")
    r = staff.post(f"/api/equipment/{eid}/faults", json={"description": "Sparks from the motor", "severity": "critical"})
    assert r.status_code == 201
    assert admin.get(f"/api/equipment/{eid}").json["status"] == "out_of_service"
    assert staff.post(f"/api/equipment/{eid}/bookings", json=slot("10:00", "11:00")).status_code == 409

    tech_id = tech.get("/api/me").json["user"]["id"]
    m = admin.post(f"/api/equipment/{eid}/maintenance",
                   json={"task": "Replace motor", "scheduled_date": FIXED_NOW.date().isoformat(),
                         "technician_id": tech_id}).json
    assert tech.post(f"/api/maintenance/{m['id']}/start").json["status"] == "in_progress"
    assert admin.get(f"/api/equipment/{eid}").json["status"] == "under_maintenance"
    assert tech.post(f"/api/faults/{r.json['id']}/status", json={"status": "resolved"}).status_code == 200
    assert tech.post(f"/api/maintenance/{m['id']}/complete").json["status"] == "completed"
    assert admin.get(f"/api/equipment/{eid}").json["status"] == "available"
    assert staff.post(f"/api/equipment/{eid}/bookings", json=slot("10:00", "11:00")).status_code == 201


def test_overdue_maintenance_reported(app, as_role, admin_eq, clock):
    admin = as_role("admin")
    admin.post(f"/api/equipment/{admin_eq['id']}/maintenance",
               json={"task": "PAT test", "scheduled_date": FIXED_NOW.date().isoformat()})
    assert admin.get("/api/maintenance?overdue=1").json == []
    clock.now = FIXED_NOW + timedelta(days=1)
    overdue = admin.get("/api/maintenance?overdue=1").json
    assert len(overdue) == 1 and overdue[0]["overdue"] is True
    assert admin.get("/api/reports/summary").json["maintenance_overdue"] == 1


def test_cannot_delete_equipment_with_future_booking_or_open_fault(as_role, admin_eq):
    eid = admin_eq["id"]
    admin = as_role("admin")
    b = as_role("staff1").post(f"/api/equipment/{eid}/bookings", json=slot("10:00", "11:00")).json
    assert admin.delete(f"/api/equipment/{eid}").status_code == 409
    as_role("staff1").post(f"/api/bookings/{b['id']}/cancel")
    f = as_role("staff1").post(f"/api/equipment/{eid}/faults",
                               json={"description": "Loose power cable", "severity": "low"}).json
    assert admin.delete(f"/api/equipment/{eid}").status_code == 409
    as_role("tech1").post(f"/api/faults/{f['id']}/status", json={"status": "resolved"})
    assert admin.delete(f"/api/equipment/{eid}").status_code == 204


def test_invalid_status_transition_via_api(as_role, admin_eq):
    tech = as_role("tech1")
    eid = admin_eq["id"]
    assert tech.post(f"/api/equipment/{eid}/status", json={"status": "out_of_service"}).status_code == 200
    r = tech.post(f"/api/equipment/{eid}/status", json={"status": "available"})
    assert r.status_code == 409 and "Invalid status transition" in r.json["error"]


def test_data_persists_across_app_restart(app, as_role, admin_eq, clock):
    as_role("staff1").post(f"/api/equipment/{admin_eq['id']}/bookings", json=slot("10:00", "11:00"))
    restarted = create_app({"DATABASE": app.config["DATABASE"], "TESTING": True, "SECRET_KEY": "test",
                            "CLOCK": clock})
    c = login(restarted, "admin")
    assert c.get(f"/api/equipment/{admin_eq['id']}").json["asset_tag"] == "LAB-0100"
    assert len(c.get("/api/bookings").json) == 1


@pytest.mark.parametrize("payload", [None, "[]", "not json", "123"])
def test_non_object_bodies_rejected(as_role, payload):
    r = as_role("admin").post("/api/equipment", data=payload, content_type="application/json")
    assert r.status_code == 400


def test_unknown_route_and_resource(as_role):
    admin = as_role("admin")
    assert admin.get("/api/nope").status_code == 404
    assert admin.get("/api/equipment/999").status_code == 404
    assert admin.post("/api/bookings/999/cancel").status_code == 404


def test_oversized_request_rejected(as_role):
    r = as_role("admin").post("/api/equipment", json={"asset_tag": "LAB-0300", "name": "x",
                                                      "location": "y", "description": "z" * 70_000})
    assert r.status_code == 413


def test_report_endpoint_shape(as_role, admin_eq):
    r = as_role("tech1").get("/api/reports/summary").json
    assert set(r) >= {"equipment_total", "equipment_by_status", "availability_pct", "outstanding_faults",
                      "maintenance_overdue", "maintenance_completed_30d"}


def test_health_and_request_id(client):
    r = client.get("/health", headers={"X-Request-ID": "trace-123"})
    assert r.json == {"status": "ok"} and r.headers["X-Request-ID"] == "trace-123"
