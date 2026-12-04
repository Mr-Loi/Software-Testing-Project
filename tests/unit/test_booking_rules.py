"""Q1 Unit tests: booking rules.

Techniques: BVA on duration (15 min .. 72 h), start time (now) and horizon
(90 days); decision table for overlap; EP for staff booking limit.
Traceability: REQ-BK-01..06 / RISK-01 (double booking), RISK-12 (time boundaries)
"""
from datetime import timedelta

import pytest

from app import services as s
from tests.conftest import FIXED_NOW

pytestmark = pytest.mark.unit
T = FIXED_NOW + timedelta(days=1)  # a safe future start


def fmt(dt):
    return dt.strftime(s.ISO)


def book(conn, eq, user, start, end, now=FIXED_NOW):
    return s.create_booking(conn, eq["id"], {"start_time": fmt(start), "end_time": fmt(end)}, user, now)


# --- duration BVA -------------------------------------------------------------
@pytest.mark.parametrize("minutes,ok", [
    (0, False), (14, False), (15, True), (16, True),
    (72 * 60 - 1, True), (72 * 60, True), (72 * 60 + 1, False),
])
def test_duration_boundaries(minutes, ok):
    start, end = T, T + timedelta(minutes=minutes)
    if ok:
        s.validate_booking_window(start, end, FIXED_NOW)
    else:
        with pytest.raises(s.ValidationError):
            s.validate_booking_window(start, end, FIXED_NOW)


def test_end_before_start_rejected():
    with pytest.raises(s.ValidationError, match="after start_time"):
        s.validate_booking_window(T, T - timedelta(hours=1), FIXED_NOW)


@pytest.mark.parametrize("offset_min,ok", [(-1, False), (0, True), (1, True)])
def test_start_time_relative_to_now(offset_min, ok):
    start = FIXED_NOW + timedelta(minutes=offset_min)
    if ok:
        s.validate_booking_window(start, start + timedelta(hours=1), FIXED_NOW)
    else:
        with pytest.raises(s.ValidationError, match="past"):
            s.validate_booking_window(start, start + timedelta(hours=1), FIXED_NOW)


@pytest.mark.parametrize("delta,ok", [(timedelta(days=90), True), (timedelta(days=90, minutes=1), False)])
def test_booking_horizon_boundary(delta, ok):
    start = FIXED_NOW + delta
    if ok:
        s.validate_booking_window(start, start + timedelta(hours=1), FIXED_NOW)
    else:
        with pytest.raises(s.ValidationError, match="90 days"):
            s.validate_booking_window(start, start + timedelta(hours=1), FIXED_NOW)


@pytest.mark.parametrize("value", ["2026-11-17 10:00", "17/11/2026 10:00", "", "tomorrow", None, 123])
def test_bad_datetime_formats(value):
    with pytest.raises(s.ValidationError):
        s.parse_datetime(value, "start_time")


# --- overlap decision table -----------------------------------------------------
# Existing booking 10:00-12:00. Columns: new start / new end relative to it.
H = lambda h, m=0: T.replace(hour=h, minute=m)  # noqa: E731
OVERLAP_TABLE = [
    # id, new_start, new_end, conflict expected
    ("D1 entirely before", H(8), H(9), False),
    ("D2 ends exactly at start (back-to-back)", H(9), H(10), False),
    ("D3 overlaps start", H(9), H(10, 1), True),
    ("D4 identical", H(10), H(12), True),
    ("D5 inside", H(10, 30), H(11), True),
    ("D6 encloses", H(9), H(13), True),
    ("D7 overlaps end", H(11, 59), H(13), True),
    ("D8 starts exactly at end (back-to-back)", H(12), H(13), False),
    ("D9 entirely after", H(13), H(14), False),
]


@pytest.mark.parametrize("case,start,end,conflict", OVERLAP_TABLE, ids=[r[0] for r in OVERLAP_TABLE])
def test_overlap_decision_table(conn, users, equipment, case, start, end, conflict):
    book(conn, equipment, users["staff1"], H(10), H(12))
    if conflict:
        with pytest.raises(s.Conflict):
            book(conn, equipment, users["staff2"], start, end)
    else:
        assert book(conn, equipment, users["staff2"], start, end)["status"] == "active"


def test_cancelled_booking_frees_slot(conn, users, equipment):
    b = book(conn, equipment, users["staff1"], H(10), H(12))
    s.cancel_booking(conn, b["id"], users["staff1"], FIXED_NOW)
    assert book(conn, equipment, users["staff2"], H(10), H(12))


def test_same_slot_on_different_equipment_allowed(conn, users, equipment):
    other = s.create_equipment(conn, {"asset_tag": "LAB-0002", "name": "B", "location": "X"},
                               users["admin"]["id"], FIXED_NOW)
    book(conn, equipment, users["staff1"], H(10), H(12))
    assert book(conn, other, users["staff1"], H(10), H(12))


# --- staff limit (EP: below / at / above limit; admin exempt) --------------------
def test_staff_limit_three_active_bookings(conn, users, equipment):
    for i in range(3):
        book(conn, equipment, users["staff1"], H(8 + 2 * i), H(9 + 2 * i))
    with pytest.raises(s.Conflict, match="at most 3"):
        book(conn, equipment, users["staff1"], H(16), H(17))


def test_ended_bookings_do_not_count_towards_limit(conn, users, equipment):
    for i in range(3):
        book(conn, equipment, users["staff1"], H(8 + 2 * i), H(9 + 2 * i))
    later = T + timedelta(days=1)
    assert book(conn, equipment, users["staff1"], later.replace(hour=10), later.replace(hour=11), now=later)


def test_admin_not_limited(conn, users, equipment):
    for i in range(5):
        book(conn, equipment, users["admin"], H(8 + 2 * i), H(9 + 2 * i))


# --- equipment state -------------------------------------------------------------
@pytest.mark.parametrize("status,ok", [("available", True), ("booked", True),
                                       ("under_maintenance", False), ("out_of_service", False)])
def test_only_bookable_statuses(conn, users, equipment, status, ok):
    conn.execute("UPDATE equipment SET status = ? WHERE id = ?", (status, equipment["id"]))
    if ok:
        book(conn, equipment, users["staff1"], H(10), H(11))
    else:
        with pytest.raises(s.Conflict):
            book(conn, equipment, users["staff1"], H(10), H(11))


def test_booking_unknown_equipment(conn, users):
    with pytest.raises(s.NotFound):
        s.create_booking(conn, 999, {"start_time": fmt(H(10)), "end_time": fmt(H(11))}, users["staff1"], FIXED_NOW)


def test_failed_booking_leaves_no_transaction_open(conn, users, equipment):
    with pytest.raises(s.Conflict):
        conn.execute("UPDATE equipment SET status='out_of_service' WHERE id=?", (equipment["id"],))
        book(conn, equipment, users["staff1"], H(10), H(11))
    assert conn.in_transaction is False


# --- cancellation rules --------------------------------------------------------------
def test_cancel_rules(conn, users, equipment):
    b = book(conn, equipment, users["staff1"], H(10), H(11))
    with pytest.raises(s.Forbidden):
        s.cancel_booking(conn, b["id"], users["staff2"], FIXED_NOW)
    assert s.cancel_booking(conn, b["id"], users["admin"], FIXED_NOW)["status"] == "cancelled"
    with pytest.raises(s.Conflict, match="already cancelled"):
        s.cancel_booking(conn, b["id"], users["staff1"], FIXED_NOW)


def test_cannot_cancel_ended_booking(conn, users, equipment):
    b = book(conn, equipment, users["staff1"], H(10), H(11))
    with pytest.raises(s.Conflict, match="already ended"):
        s.cancel_booking(conn, b["id"], users["staff1"], H(11))


def test_staff_sees_only_own_bookings(conn, users, equipment):
    book(conn, equipment, users["staff1"], H(10), H(11))
    book(conn, equipment, users["staff2"], H(12), H(13))
    assert len(s.list_bookings(conn, users["staff1"])) == 1
    assert len(s.list_bookings(conn, users["admin"])) == 2
