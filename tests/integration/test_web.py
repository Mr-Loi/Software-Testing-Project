"""Q2 Integration tests for the HTML interface (owner: Mohammed).

Traceability: REQ-UR-01, REQ-DM-02, REQ-UI-01
"""
import pytest

from tests.conftest import csrf_from, login, web_login

pytestmark = pytest.mark.integration


def test_web_login_and_navigation(app):
    c, _ = web_login(app, "admin")
    for path in ["/", "/equipment", "/bookings", "/faults", "/maintenance", "/equipment/new"]:
        assert c.get(path).status_code == 200, path


def test_web_redirects_anonymous_to_login(client):
    r = client.get("/equipment")
    assert r.status_code == 302 and "/login" in r.location


def test_web_staff_cannot_open_admin_pages(app):
    c, _ = web_login(app, "staff1")
    assert c.get("/equipment/new").status_code == 403
    assert c.get("/maintenance").status_code == 403


def test_web_create_equipment_and_show_errors(app):
    c, _ = web_login(app, "admin")
    page = c.get("/equipment/new")
    bad = c.post("/equipment/new", data={"csrf_token": csrf_from(page), "asset_tag": "nope", "name": "N",
                                         "location": "L"})
    assert bad.status_code == 400 and b"LAB-0000 format" in bad.data and b'aria-invalid="true"' in bad.data
    ok = c.post("/equipment/new", data={"csrf_token": csrf_from(page), "asset_tag": "LAB-0400", "name": "Laser",
                                        "location": "Optics"})
    assert ok.status_code == 302
    detail = c.get(ok.location)
    assert b"LAB-0400" in detail.data and b"created" in detail.data


def test_web_booking_feedback(app, admin_eq):
    c, token = web_login(app, "staff1")
    url = f"/equipment/{admin_eq['id']}/book"
    r = c.post(url, data={"csrf_token": token, "start_time": "2026-11-17T10:00", "end_time": "2026-11-17T09:00"},
               follow_redirects=True)
    assert b"Booking failed" in r.data and b'role="alert"' in r.data
    r = c.post(url, data={"csrf_token": token, "start_time": "2026-11-17T10:00", "end_time": "2026-11-17T11:00"},
               follow_redirects=True)
    assert b"Booking confirmed" in r.data


def test_web_post_without_csrf_rejected(app, admin_eq):
    c, _ = web_login(app, "admin")
    r = c.post(f"/equipment/{admin_eq['id']}/delete", data={})
    assert r.status_code == 400
    assert login(app, "admin").get(f"/api/equipment/{admin_eq['id']}").status_code == 200
