"""Q1 Unit tests: permission decision table, authentication/lockout, and
property-based tests (Hypothesis) for the overlap function.

Traceability: REQ-UR-01..02 / RISK-01, RISK-02, RISK-11
"""
from datetime import datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app import services as s
from app.auth import MAX_FAILED_LOGINS, PERMISSIONS, authenticate, can
from tests.conftest import FIXED_NOW, PASSWORDS

pytestmark = pytest.mark.unit

# Expected permission decision table, written independently from the
# requirements (not copied from the code) so the test can catch drift.
EXPECTED = {
    #                       admin  tech   staff
    "equipment.create":     (True, False, False),
    "equipment.update":     (True, False, False),
    "equipment.delete":     (True, False, False),
    "equipment.status":     (True, True, False),
    "booking.create":       (True, False, True),
    "booking.cancel":       (True, False, True),
    "fault.report":         (True, True, True),
    "fault.update":         (True, True, False),
    "maintenance.view":     (True, True, False),
    "maintenance.schedule": (True, False, False),
    "maintenance.assign":   (True, False, False),
    "maintenance.work":     (True, True, False),
    "report.view":          (True, True, False),
}


@pytest.mark.parametrize("action", sorted(EXPECTED))
@pytest.mark.parametrize("idx,role", list(enumerate(["admin", "technician", "staff"])))
def test_permission_decision_table(action, idx, role):
    assert can(role, action) is EXPECTED[action][idx]


def test_unknown_action_or_role_denied():
    assert can("admin", "nuke.everything") is False
    assert can("guest", "equipment.view") is False
    assert can(None, "equipment.view") is False


def test_every_permission_is_in_expected_table_or_view():
    unlisted = set(PERMISSIONS) - set(EXPECTED)
    assert unlisted <= {"equipment.view", "booking.view", "fault.view"}


# --- authentication ---------------------------------------------------------
def test_login_success_and_failure(conn, users):
    user, outcome = authenticate(conn, "admin", PASSWORDS["admin"], FIXED_NOW)
    assert outcome == "ok" and user["role"] == "admin" and "password_hash" not in user
    assert authenticate(conn, "admin", "wrong", FIXED_NOW) == (None, "invalid")
    assert authenticate(conn, "nobody", "x", FIXED_NOW) == (None, "invalid")


def test_lockout_boundary(conn, users):
    for _ in range(MAX_FAILED_LOGINS - 1):
        assert authenticate(conn, "staff1", "bad", FIXED_NOW)[1] == "invalid"
    # 5th failure locks the account
    assert authenticate(conn, "staff1", "bad", FIXED_NOW)[1] == "locked"
    # correct password is refused while locked
    assert authenticate(conn, "staff1", PASSWORDS["staff1"], FIXED_NOW)[1] == "locked"
    # still locked at 14:59, unlocked after 15 minutes
    assert authenticate(conn, "staff1", PASSWORDS["staff1"], FIXED_NOW + timedelta(minutes=14))[1] == "locked"
    assert authenticate(conn, "staff1", PASSWORDS["staff1"], FIXED_NOW + timedelta(minutes=15, seconds=1))[1] == "ok"


def test_successful_login_resets_counter(conn, users):
    for _ in range(MAX_FAILED_LOGINS - 1):
        authenticate(conn, "staff1", "bad", FIXED_NOW)
    authenticate(conn, "staff1", PASSWORDS["staff1"], FIXED_NOW)
    assert authenticate(conn, "staff1", "bad", FIXED_NOW)[1] == "invalid"


def test_passwords_are_hashed(conn, users):
    row = conn.execute("SELECT password_hash FROM users WHERE username='admin'").fetchone()
    assert PASSWORDS["admin"] not in row[0] and row[0].startswith(("scrypt:", "pbkdf2:"))


# --- property-based tests for overlap ------------------------------------------
base = datetime(2026, 1, 1)
minutes = st.integers(min_value=0, max_value=10_000)


@st.composite
def interval(draw):
    a = draw(minutes)
    length = draw(st.integers(min_value=1, max_value=5_000))
    return base + timedelta(minutes=a), base + timedelta(minutes=a + length)


@given(interval(), interval())
def test_overlap_is_symmetric(x, y):
    assert s.overlaps(*x, *y) == s.overlaps(*y, *x)


@given(interval())
def test_interval_overlaps_itself(x):
    assert s.overlaps(*x, *x)


@given(interval(), st.integers(min_value=1, max_value=5_000))
def test_back_to_back_never_overlaps(x, length):
    start, end = x
    assert not s.overlaps(start, end, end, end + timedelta(minutes=length))


@given(interval(), interval())
def test_overlap_matches_minute_set_oracle(x, y):
    """Oracle: two intervals overlap iff they share at least one minute."""
    def mins(iv):
        return set(range(int((iv[0] - base).total_seconds() // 60), int((iv[1] - base).total_seconds() // 60)))
    assert s.overlaps(*x, *y) == bool(mins(x) & mins(y))
