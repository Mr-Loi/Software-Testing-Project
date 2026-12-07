"""Additional regression tests for input validation."""

import pytest

from tests.conftest import PASSWORDS

pytestmark = [pytest.mark.integration, pytest.mark.regression]


@pytest.mark.parametrize("status", [[], {}, True, None, 3.14])
def test_def01_invalid_status_preserves_equipment(as_role, admin_eq, status):
    admin = as_role("admin")
    tech = as_role("tech1")
    url = f"/api/equipment/{admin_eq['id']}"

    before = admin.get(url)
    assert before.status_code == 200

    response = tech.post(
        f"{url}/status", json={"status": status}
    )
    assert response.status_code == 400

    after = admin.get(url)
    assert after.status_code == 200
    assert after.json["status"] == before.json["status"]


@pytest.mark.parametrize("invalid_password", [[], {}, True, None])
def test_def02_valid_login_after_invalid_input(client, invalid_password):
    invalid = client.post(
        "/api/login",
        json={"username": "staff1", "password": invalid_password},
    )
    assert invalid.status_code == 400

    valid = client.post(
        "/api/login",
        json={"username": "staff1", "password": PASSWORDS["staff1"]},
    )
    assert valid.status_code == 200
    assert valid.json["user"]["username"] == "staff1"
