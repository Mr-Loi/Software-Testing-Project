"""Q4 Security tests, derived from the STRIDE threat model in docs/threat-model.md.

Traceability: REQ-UR-01..03 / RISK-02 (privilege escalation), RISK-06
(injection/XSS), RISK-11 (brute force). Threat IDs (T-xx) in docstrings.
"""
import pytest

from tests.conftest import PASSWORDS, csrf_from, login, web_login

pytestmark = pytest.mark.security

# Full endpoint x role authorisation matrix (T-01 Elevation of privilege).
# Expected = what the requirements say each role may do. A 2xx/4xx business
# error counts as "allowed through the auth layer"; only 401/403 mean denied.
ENDPOINTS = [
    # method, path, body, roles allowed
    ("get", "/api/equipment", None, {"admin", "tech1", "staff1"}),
    ("post", "/api/equipment", {"asset_tag": "LAB-0900", "name": "n", "location": "l"}, {"admin"}),
    ("patch", "/api/equipment/{eid}", {"name": "renamed"}, {"admin"}),
    ("delete", "/api/equipment/{eid}", None, {"admin"}),
    ("post", "/api/equipment/{eid}/status", {"status": "out_of_service"}, {"admin", "tech1"}),
    ("post", "/api/equipment/{eid}/bookings", {"start_time": "2026-11-17T10:00", "end_time": "2026-11-17T11:00"},
     {"admin", "staff1"}),
    ("get", "/api/bookings", None, {"admin", "tech1", "staff1"}),
    ("post", "/api/equipment/{eid}/faults", {"description": "Broken display", "severity": "low"},
     {"admin", "tech1", "staff1"}),
    ("get", "/api/faults", None, {"admin", "tech1", "staff1"}),
    ("get", "/api/maintenance", None, {"admin", "tech1"}),
    ("post", "/api/equipment/{eid}/maintenance", {"task": "x", "scheduled_date": "2026-12-01"}, {"admin"}),
    ("get", "/api/reports/summary", None, {"admin", "tech1"}),
]


@pytest.mark.parametrize("method,path,body,allowed", ENDPOINTS, ids=[f"{m.upper()} {p}" for m, p, *_ in ENDPOINTS])
@pytest.mark.parametrize("user", ["admin", "tech1", "staff1", None])
def test_authorisation_matrix(as_role, client, admin_eq, method, path, body, allowed, user):
    c = as_role(user) if user else client
    kwargs = {"json": body} if body is not None else {}
    r = getattr(c, method)(path.format(eid=admin_eq["id"]), **kwargs)
    if user is None:
        assert r.status_code == 401
    elif user in allowed:
        assert r.status_code not in (401, 403), r.json
    else:
        assert r.status_code == 403


def test_idor_staff_cannot_cancel_other_users_booking(as_role, admin_eq):
    """T-02: insecure direct object reference on booking ids."""
    b = as_role("staff1").post(f"/api/equipment/{admin_eq['id']}/bookings",
                               json={"start_time": "2026-11-17T10:00", "end_time": "2026-11-17T11:00"}).json
    assert as_role("staff2").post(f"/api/bookings/{b['id']}/cancel").status_code == 403
    assert as_role("staff2").get("/api/bookings").json == []


def test_me_does_not_leak_password_hash(as_role):
    assert "password_hash" not in as_role("staff1").get("/api/me").json["user"]


@pytest.mark.parametrize("q", ["' OR '1'='1", "%' OR 1=1 --", "'; DROP TABLE equipment; --", '" OR ""="'])
def test_sql_injection_in_search(as_role, admin_eq, q):
    """T-03: tampering via SQL injection. Parameterised queries => no extra rows, table intact."""
    admin = as_role("admin")
    r = admin.get("/api/equipment", query_string={"q": q})
    assert r.status_code == 200 and r.json == []
    assert len(admin.get("/api/equipment").json) == 1


def test_sql_injection_in_login(client):
    r = client.post("/api/login", json={"username": "admin' --", "password": "x"})
    assert r.status_code == 401


def test_stored_xss_is_escaped(app, as_role, admin_eq):
    """T-04: stored XSS through fault description rendered in HTML."""
    payload = "<script>alert('xss')</script> overheating"
    as_role("staff1").post(f"/api/equipment/{admin_eq['id']}/faults", json={"description": payload,
                                                                             "severity": "low"})
    c, _ = web_login(app, "admin")
    html = c.get("/faults").data
    assert b"<script>alert" not in html and b"&lt;script&gt;" in html


def test_security_headers_present(client):
    h = client.get("/login").headers
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in h["Content-Security-Policy"]


def test_session_cookie_flags(app):
    c = app.test_client()
    r = c.post("/api/login", json={"username": "admin", "password": PASSWORDS["admin"]})
    cookie = r.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_brute_force_lockout_via_api(client):
    """T-05: spoofing via password guessing."""
    for _ in range(4):
        assert client.post("/api/login", json={"username": "staff1", "password": "guess"}).status_code == 401
    assert client.post("/api/login", json={"username": "staff1", "password": "guess"}).status_code == 423
    assert client.post("/api/login", json={"username": "staff1", "password": PASSWORDS["staff1"]}).status_code == 423


def test_login_error_does_not_reveal_whether_user_exists(client):
    a = client.post("/api/login", json={"username": "nobody", "password": "x"}).json
    b = client.post("/api/login", json={"username": "admin", "password": "x"}).json
    assert a == b


def test_session_rotated_on_login(app):
    """T-06: session fixation. Data planted in a pre-login session must not survive login."""
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["planted"] = "attacker"
    c.post("/api/login", json={"username": "staff1", "password": PASSWORDS["staff1"]})
    with c.session_transaction() as sess:
        assert "planted" not in sess


def test_logout_invalidates_session(app):
    c = login(app, "staff1")
    c.post("/api/logout")
    assert c.get("/api/me").status_code == 401


def test_csrf_required_for_web_forms(app, admin_eq):
    """T-07: cross-site request forgery on state-changing HTML forms."""
    c, _ = web_login(app, "admin")
    assert c.post(f"/equipment/{admin_eq['id']}/status", data={"status": "out_of_service"}).status_code == 400
    assert c.post(f"/equipment/{admin_eq['id']}/status",
                  data={"status": "out_of_service", "csrf_token": "forged"}).status_code == 400


@pytest.mark.parametrize("target,expected", [
    ("https://evil.example/phish", "/"), ("//evil.example", "/"), ("/equipment", "/equipment"),
])
def test_no_open_redirect_after_login(app, target, expected):
    c = app.test_client()
    token = csrf_from(c.get("/login"))
    r = c.post(f"/login?next={target}", data={"username": "admin", "password": PASSWORDS["admin"],
                                              "csrf_token": token})
    assert r.location == expected


def test_server_errors_do_not_leak_stack_traces(app, as_role, monkeypatch):
    """T-08: information disclosure."""
    from app import services
    app.config["PROPAGATE_EXCEPTIONS"] = False

    def boom(*a, **k):
        raise RuntimeError("secret internal detail")
    monkeypatch.setattr(services, "summary_report", boom)
    r = as_role("admin").get("/api/reports/summary")
    assert r.status_code == 500
    assert b"secret internal detail" not in r.data and b"Traceback" not in r.data
    assert r.json["request_id"]
