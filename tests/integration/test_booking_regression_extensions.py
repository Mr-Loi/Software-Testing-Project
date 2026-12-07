"""Additional regression coverage for DEF-11 booking boundaries."""

from datetime import timedelta

import pytest

from tests.conftest import FIXED_NOW, web_login

pytestmark = [pytest.mark.integration, pytest.mark.regression]

TOMORROW = (FIXED_NOW + timedelta(days=1)).date().isoformat()


def test_def11_expired_and_future_bookings(app, as_role, admin_eq, clock):
    url = f"/api/equipment/{admin_eq['id']}/bookings"

    first = as_role("staff1").post(
        url,
        json={
            "start_time": f"{TOMORROW}T10:00",
            "end_time": f"{TOMORROW}T11:00",
        },
    )
    assert first.status_code == 201

    second = as_role("staff2").post(
        url,
        json={
            "start_time": f"{TOMORROW}T14:00",
            "end_time": f"{TOMORROW}T15:00",
        },
    )
    assert second.status_code == 201

    clock.now = FIXED_NOW + timedelta(days=1, hours=3)

    client, _ = web_login(app, "admin")
    response = client.get(f"/equipment/{admin_eq['id']}")

    assert response.status_code == 200
    assert b"staff1" not in response.data
    assert b"staff2" in response.data


@pytest.mark.parametrize(
    "minutes_after_start, visible",
    [(59, True), (60, False)],
)
def test_def11_booking_end_boundary(
    app, as_role, admin_eq, clock, minutes_after_start, visible
):
    response = as_role("staff1").post(
        f"/api/equipment/{admin_eq['id']}/bookings",
        json={
            "start_time": f"{TOMORROW}T10:00",
            "end_time": f"{TOMORROW}T11:00",
        },
    )
    assert response.status_code == 201

    clock.now = FIXED_NOW + timedelta(
        days=1, hours=1, minutes=minutes_after_start
    )

    client, _ = web_login(app, "admin")
    page = client.get(f"/equipment/{admin_eq['id']}")

    assert page.status_code == 200
    assert (b"staff1" in page.data) == visible
