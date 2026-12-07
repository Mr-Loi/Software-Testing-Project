"""Q1 unit tests for code introduced by defect fixes (DEF-03..06, DEF-11, DEF-12).

Added after mutation run 4 showed that fix logic was only exercised by
integration tests, which the mutation run does not execute.
"""
from datetime import timedelta

import pytest

from app import services as s
from tests.conftest import FIXED_NOW

pytestmark = [pytest.mark.unit, pytest.mark.regression]
T = FIXED_NOW + timedelta(days=1)


def book(conn, eq, user, h):
    start = T.replace(hour=h)
    return s.create_booking(conn, eq["id"], {"start_time": start.strftime(s.ISO),
                                             "end_time": (start + timedelta(minutes=30)).strftime(s.ISO)}, user, FIXED_NOW)


def test_booking_takes_write_lock_before_conflict_check(conn, users, equipment):
    """The race fix relies on BEGIN IMMEDIATE (not a deferred BEGIN)."""
    statements = []
    conn.set_trace_callback(statements.append)
    book(conn, equipment, users["staff1"], 10)
    conn.set_trace_callback(None)
    begin = [x for x in statements if x.upper().startswith("BEGIN")]
    # the booking transaction comes first; the status sync opens its own afterwards
    assert begin[0] == "BEGIN IMMEDIATE"
    first_select = next(i for i, x in enumerate(statements) if "FROM bookings" in x)
    assert statements.index("BEGIN IMMEDIATE") < first_select


def test_atomic_nested_joins_outer_transaction(conn):
    with s.atomic(conn):
        conn.execute("INSERT INTO audit_log (at, action, entity) VALUES ('t','a','e')")
        with s.atomic(conn):
            conn.execute("INSERT INTO audit_log (at, action, entity) VALUES ('t','b','e')")
        assert conn.in_transaction
    assert not conn.in_transaction
    with pytest.raises(RuntimeError):
        with s.atomic(conn):
            conn.execute("INSERT INTO audit_log (at, action, entity) VALUES ('t','c','e')")
            raise RuntimeError
    assert [r[0] for r in conn.execute("SELECT action FROM audit_log ORDER BY id")] == ["a", "b"]


@pytest.mark.parametrize("open_critical,resolved,expected", [
    (False, False, "available"), (True, False, "out_of_service"), (True, True, "available"),
])
def test_complete_maintenance_target_status(conn, users, equipment, open_critical, resolved, expected):
    m = s.schedule_maintenance(conn, equipment["id"], {"task": "x", "scheduled_date": "2026-11-20",
                                                       "technician_id": users["tech1"]["id"]}, users["admin"], FIXED_NOW)
    s.start_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    if open_critical:
        f = s.report_fault(conn, equipment["id"], {"description": "Critical failure x", "severity": "critical"},
                           users["staff1"], FIXED_NOW)
        if resolved:
            s.update_fault_status(conn, f["id"], "resolved", users["tech1"], FIXED_NOW)
    # a non-critical open fault must not block return to service
    s.report_fault(conn, equipment["id"], {"description": "Minor issue here", "severity": "high"},
                   users["staff1"], FIXED_NOW)
    s.complete_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    assert s.get_equipment(conn, equipment["id"])["status"] == expected


def test_critical_fault_on_other_equipment_does_not_block(conn, users, equipment):
    other = s.create_equipment(conn, {"asset_tag": "LAB-0002", "name": "B", "location": "X"},
                               users["admin"]["id"], FIXED_NOW)
    s.report_fault(conn, other["id"], {"description": "Critical failure x", "severity": "critical"},
                   users["staff1"], FIXED_NOW)
    m = s.schedule_maintenance(conn, equipment["id"], {"task": "x", "scheduled_date": "2026-11-20"},
                               users["admin"], FIXED_NOW)
    s.start_maintenance(conn, m["id"], users["admin"], FIXED_NOW)
    s.complete_maintenance(conn, m["id"], users["admin"], FIXED_NOW)
    assert s.get_equipment(conn, equipment["id"])["status"] == "available"


def test_list_bookings_pagination(conn, users, equipment):
    ids = [book(conn, equipment, users["admin"], h)["id"] for h in range(8, 14)]
    assert [b["id"] for b in s.list_bookings(conn, users["admin"], limit=2)] == ids[:2]
    assert [b["id"] for b in s.list_bookings(conn, users["admin"], limit=2, offset=4)] == ids[4:]
    assert [b["id"] for b in s.list_bookings(conn, users["admin"])] == ids
    assert s.count_bookings(conn, users["admin"]) == 6


def test_count_and_list_respect_owner_and_equipment_filters(conn, users, equipment):
    other = s.create_equipment(conn, {"asset_tag": "LAB-0002", "name": "B", "location": "X"},
                               users["admin"]["id"], FIXED_NOW)
    book(conn, equipment, users["staff1"], 9)
    book(conn, other, users["staff1"], 9)
    book(conn, equipment, users["staff2"], 11)
    assert s.count_bookings(conn, users["staff1"]) == 2
    assert s.count_bookings(conn, users["admin"], equipment["id"]) == 2
    assert s.count_bookings(conn, users["staff1"], equipment["id"]) == 1
    assert len(s.list_bookings(conn, users["staff1"], equipment["id"])) == 1


def test_active_after_excludes_ended_and_cancelled(conn, users, equipment):
    early, late, cancelled = (book(conn, equipment, users["admin"], h) for h in (9, 15, 17))
    s.cancel_booking(conn, cancelled["id"], users["admin"], FIXED_NOW)
    after_early = T.replace(hour=9, minute=30)  # early booking ends exactly now -> excluded
    assert [b["id"] for b in s.list_bookings(conn, users["admin"], equipment["id"], active_after=after_early)] == \
        [late["id"]]
    assert len(s.list_bookings(conn, users["admin"], equipment["id"], active_after=FIXED_NOW)) == 2
    assert early["id"]


@pytest.mark.parametrize("raw,escaped", [("a_b", "a\\_b"), ("50%", "50\\%"), ("c:\\x", "c:\\\\x"), ("plain", "plain")])
def test_escape_like(raw, escaped):
    assert s._escape_like(raw) == escaped


def test_location_search_is_literal(conn, users):
    s.create_equipment(conn, {"asset_tag": "LAB-0001", "name": "A", "location": "Room_1"}, users["admin"]["id"], FIXED_NOW)
    s.create_equipment(conn, {"asset_tag": "LAB-0002", "name": "B", "location": "RoomX1"}, users["admin"]["id"], FIXED_NOW)
    assert [e["location"] for e in s.search_equipment(conn, location="Room_1")] == ["Room_1"]


def test_pagination_combined_with_owner_filter(conn, users, equipment):
    """Kills the surviving `params = [limit, offset]` mutant: filters + paging together."""
    mine = [book(conn, equipment, users["staff1"], h)["id"] for h in (8, 10)]
    book(conn, equipment, users["staff2"], 12)
    assert [b["id"] for b in s.list_bookings(conn, users["staff1"], limit=1, offset=1)] == mine[1:]
