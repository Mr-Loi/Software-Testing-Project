"""Q2/Q4 API robustness fuzzing (owner: Nadiir).

Sends randomly-typed JSON to every write endpoint and asserts the server never
answers 5xx: invalid input must always be a handled 4xx.
Traceability: REQ-DM-02 / RISK-10
"""
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

pytestmark = pytest.mark.integration


# --- robustness fuzzing ----------------------------------------------------------
json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=30),
    lambda children: st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=10), children, max_size=3),
    max_leaves=6,
)
FIELDS = ["asset_tag", "name", "location", "description", "status", "start_time", "end_time", "purpose",
          "severity", "task", "scheduled_date", "technician_id", "username", "password"]
payloads = st.dictionaries(st.sampled_from(FIELDS), json_values, max_size=6)

WRITE_ENDPOINTS = [
    ("post", "/api/equipment"), ("patch", "/api/equipment/{eid}"), ("post", "/api/equipment/{eid}/status"),
    ("post", "/api/equipment/{eid}/bookings"), ("post", "/api/equipment/{eid}/faults"),
    ("post", "/api/faults/{fid}/status"), ("post", "/api/equipment/{eid}/maintenance"),
    ("post", "/api/maintenance/{mid}/assign"), ("post", "/api/login"),
]


@pytest.fixture
def fuzz_ctx(app, as_role, admin_eq):
    app.config["PROPAGATE_EXCEPTIONS"] = False  # observe 500s instead of raising
    admin = as_role("admin")
    eid = admin_eq["id"]
    fid = admin.post(f"/api/equipment/{eid}/faults", json={"description": "Fuzz target fault",
                                                           "severity": "low"}).json["id"]
    mid = admin.post(f"/api/equipment/{eid}/maintenance", json={"task": "Fuzz",
                                                               "scheduled_date": "2026-12-01"}).json["id"]
    return admin, {"eid": eid, "fid": fid, "mid": mid}


@pytest.mark.parametrize("method,path", WRITE_ENDPOINTS)
@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(payload=payloads)
def test_api_never_returns_5xx(fuzz_ctx, method, path, payload):
    admin, ids = fuzz_ctx
    r = getattr(admin, method)(path.format(**ids), json=payload)
    assert r.status_code < 500, (path, payload, r.status_code)
