"""Q1 unit tests for the system-managed 'booked' status (ISS-04).

Rule: equipment is 'booked' exactly while an active booking covers the current
time. Maintenance / out-of-service statuses always win and are never changed.
Techniques: BVA on the booking window edges, decision table on (stored status x
booking coverage), state checks after cancel.
Traceability: REQ-ST-02 / RISK-14
"""
from datetime import timedelta

import pytest

from app import services as s
from tests.conftest import FIXED_NOW

pytestmark = pytest.mark.unit
START = FIXED_NOW + timedelta(hours=1)   # 10:00
END = START + timedelta(hours=2)         # 12:00


def book(conn, eq, user, start=START, end=END):
    return s.create_booking(conn, eq["id"], {"start_time": start.strftime(s.ISO), "end_time": end.strftime(s.ISO)},
                            user, FIXED_NOW)


def status(conn, eq):
    return s.get_equipment(conn, eq["id"])["status"]


# BVA on the window edges: [start, end) is "covered"
@pytest.mark.parametrize("offset_min,expected", [
    (-1, "available"),   # one minute before start
    (0, "booked"),       # exactly at start
    (60, "booked"),      # inside
    (119, "booked"),     # last minute
    (120, "available"),  # exactly at end (half-open interval)
    (121, "available"),  # after
])
def test_booked_status_follows_booking_window(conn, users, equipment, offset_min, expected):
    book(conn, equipment, users["staff1"])
    s.sync_booking_status(conn, START + timedelta(minutes=offset_min))
    assert status(conn, equipment) == expected


# Decision table: stored status x booking covers now -> status after sync
@pytest.mark.parametrize("stored,covered,after", [
    ("available", True, "booked"),
    ("available", False, "available"),
    ("booked", True, "booked"),
    ("booked", False, "available"),
    ("under_maintenance", True, "under_maintenance"),
    ("under_maintenance", False, "under_maintenance"),
    ("out_of_service", True, "out_of_service"),
    ("out_of_service", False, "out_of_service"),
])
def test_sync_decision_table(conn, users, equipment, stored, covered, after):
    book(conn, equipment, users["staff1"])
    conn.execute("UPDATE equipment SET status=? WHERE id=?", (stored, equipment["id"]))
    s.sync_booking_status(conn, START + timedelta(minutes=30) if covered else END + timedelta(minutes=30))
    assert status(conn, equipment) == after


def test_booking_starting_now_marks_booked_immediately(conn, users, equipment):
    s.create_booking(conn, equipment["id"], {"start_time": FIXED_NOW.strftime(s.ISO),
                                             "end_time": (FIXED_NOW + timedelta(hours=1)).strftime(s.ISO)},
                     users["staff1"], FIXED_NOW)
    assert status(conn, equipment) == "booked"


def test_future_booking_does_not_mark_booked(conn, users, equipment):
    book(conn, equipment, users["staff1"])
    assert status(conn, equipment) == "available"


def test_cancelling_current_booking_frees_equipment(conn, users, equipment):
    b = s.create_booking(conn, equipment["id"], {"start_time": FIXED_NOW.strftime(s.ISO),
                                                 "end_time": (FIXED_NOW + timedelta(hours=1)).strftime(s.ISO)},
                         users["staff1"], FIXED_NOW)
    s.cancel_booking(conn, b["id"], users["staff1"], FIXED_NOW)
    assert status(conn, equipment) == "available"


def test_cancelled_booking_does_not_mark_booked(conn, users, equipment):
    b = book(conn, equipment, users["staff1"])
    s.cancel_booking(conn, b["id"], users["staff1"], FIXED_NOW)
    s.sync_booking_status(conn, START + timedelta(minutes=30))
    assert status(conn, equipment) == "available"


def test_sync_only_touches_covered_equipment_and_audits(conn, users, equipment):
    other = s.create_equipment(conn, {"asset_tag": "LAB-0002", "name": "B", "location": "X"},
                               users["admin"]["id"], FIXED_NOW)
    book(conn, equipment, users["staff1"])
    changed = s.sync_booking_status(conn, START)
    assert changed == [equipment["id"]] and status(conn, other) == "available"
    row = conn.execute("SELECT user_id, entity_id, detail FROM audit_log WHERE action='status'").fetchone()
    assert tuple(row) == (None, equipment["id"], "available->booked (booking started)")
    assert s.sync_booking_status(conn, START) == []  # idempotent
    s.sync_booking_status(conn, END)
    last = conn.execute("SELECT detail FROM audit_log WHERE action='status' ORDER BY id DESC").fetchone()
    assert last["detail"] == "booked->available (no active booking)"


@pytest.mark.parametrize("target", ["booked", "available"])
def test_booked_cannot_be_set_or_cleared_manually(conn, users, equipment, target):
    if target == "available":
        book(conn, equipment, users["staff1"])
        s.sync_booking_status(conn, START)
        target_from = "booked"
    else:
        target_from = "available"
    with pytest.raises(s.Conflict) as e:
        s.change_status(conn, equipment["id"], target, users["admin"]["id"], START)
    assert e.value.message == f"Invalid status transition {target_from} -> {target}"


def test_booked_equipment_can_still_take_other_bookings(conn, users, equipment):
    book(conn, equipment, users["staff1"])
    s.sync_booking_status(conn, START)
    assert s.create_booking(conn, equipment["id"], {"start_time": END.strftime(s.ISO),
                                                    "end_time": (END + timedelta(hours=1)).strftime(s.ISO)},
                            users["staff2"], START)["status"] == "active"


def test_list_users_by_role(conn, users):
    assert [u["username"] for u in s.list_users(conn, "technician")] == ["tech1", "tech2"]
    assert s.list_users(conn, "nobody") == []
