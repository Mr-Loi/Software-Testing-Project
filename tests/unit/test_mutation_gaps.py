"""Q1 tests written in response to mutation analysis (run 1, 61.2% score).

Each test targets a class of *surviving* mutants that represented a real gap
rather than an equivalent mutant:
  G1 error `field` / message not asserted (the UI uses `field` to attach the
     error to the right input, so a wrong field is a user-visible bug)
  G2 assign_technician success path never exercised
  G3 purpose length boundaries (0 / 200 / 201) untested
  G4 delete_equipment and list_faults had no unit tests at all
  G5 audit trail content not asserted
Traceability: see docs/mutation-analysis.md
"""
from datetime import timedelta

import pytest

from app import services as s
from tests.conftest import FIXED_NOW

pytestmark = pytest.mark.unit
T = FIXED_NOW + timedelta(days=1)


def fmt(dt):
    return dt.strftime(s.ISO)


# --- G1: field + message assertions for every validation path -----------------
@pytest.mark.parametrize("start,end,field,msg", [
    (T, T - timedelta(hours=1), "end_time", "end_time must be after start_time"),
    (T, T, "end_time", "end_time must be after start_time"),
    (FIXED_NOW - timedelta(minutes=1), FIXED_NOW + timedelta(hours=1), "start_time", "start_time cannot be in the past"),
    (T, T + timedelta(minutes=14), "end_time", "Booking must be at least 15 minutes"),
    (T, T + timedelta(hours=72, minutes=1), "end_time", "Booking cannot exceed 72 hours"),
    (FIXED_NOW + timedelta(days=91), FIXED_NOW + timedelta(days=91, hours=1), "start_time",
     "Bookings can only be made up to 90 days ahead"),
])
def test_booking_window_error_field_and_message(start, end, field, msg):
    with pytest.raises(s.ValidationError) as e:
        s.validate_booking_window(start, end, FIXED_NOW)
    assert (e.value.field, e.value.message) == (field, msg)


@pytest.mark.parametrize("key", ["start_time", "end_time"])
def test_create_booking_reports_which_datetime_is_bad(conn, users, equipment, key):
    data = {"start_time": fmt(T), "end_time": fmt(T + timedelta(hours=1)), key: "garbage"}
    with pytest.raises(s.ValidationError) as e:
        s.create_booking(conn, equipment["id"], data, users["staff1"], FIXED_NOW)
    assert e.value.field == key and e.value.message == f"{key} must be in format YYYY-MM-DDTHH:MM"


def test_parse_datetime_type_error_message():
    with pytest.raises(s.ValidationError) as e:
        s.parse_datetime(5, "start_time")
    assert e.value.message == "start_time must be a string in format YYYY-MM-DDTHH:MM"
    assert s.parse_datetime(" 2026-11-17T10:00 ", "x") == T.replace(hour=10)


def test_parse_date_messages():
    with pytest.raises(s.ValidationError) as e:
        s.parse_date(5, "scheduled_date")
    assert (e.value.field, e.value.message) == ("scheduled_date", "scheduled_date must be a string in format YYYY-MM-DD")
    with pytest.raises(s.ValidationError) as e:
        s.parse_date("16/11/2026", "scheduled_date")
    assert e.value.message == "scheduled_date must be in format YYYY-MM-DD"
    assert s.parse_date(" 2026-11-16 ", "d") == FIXED_NOW.date()


@pytest.mark.parametrize("data,field,msg", [
    ({}, "name", "name is required"),
    ({"name": 5}, "name", "name must be text"),
    ({"name": ""}, "name", "name is required"),
    ({"name": "x" * 101}, "name", "name must be at most 100 characters"),
])
def test_require_text_messages(data, field, msg):
    with pytest.raises(s.ValidationError) as e:
        s._require_text(data, "name", 100)
    assert (e.value.field, e.value.message) == (field, msg)


def test_require_text_min_length_message():
    with pytest.raises(s.ValidationError) as e:
        s._require_text({"d": "short"}, "d", 100, min_len=10)
    assert e.value.message == "d must be at least 10 characters"


def test_conflict_messages(conn, users, equipment):
    s.create_booking(conn, equipment["id"], {"start_time": fmt(T), "end_time": fmt(T + timedelta(hours=1))},
                     users["admin"], FIXED_NOW)
    with pytest.raises(s.Conflict) as e:
        s.create_booking(conn, equipment["id"], {"start_time": fmt(T), "end_time": fmt(T + timedelta(hours=1))},
                         users["admin"], FIXED_NOW)
    assert e.value.message == "Equipment is already booked for part of that period"
    conn.execute("UPDATE equipment SET status='out_of_service' WHERE id=?", (equipment["id"],))
    with pytest.raises(s.Conflict) as e:
        s.create_booking(conn, equipment["id"], {"start_time": fmt(T), "end_time": fmt(T + timedelta(hours=1))},
                         users["admin"], FIXED_NOW)
    assert e.value.message == "Equipment is out_of_service and cannot be booked"


def test_not_found_messages(conn):
    for fn, msg in [(s.get_equipment, "Equipment not found"), (s.get_booking, "Booking not found"),
                    (s.get_fault, "Fault not found"), (s.get_maintenance, "Maintenance record not found")]:
        with pytest.raises(s.NotFound) as e:
            fn(conn, 12345)
        assert e.value.message == msg and e.value.status == 404


def test_equipment_field_errors(conn, users, equipment):
    with pytest.raises(s.Conflict) as e:
        s.create_equipment(conn, {"asset_tag": "LAB-0001", "name": "n", "location": "l"}, users["admin"]["id"], FIXED_NOW)
    assert (e.value.field, e.value.message) == ("asset_tag", "asset_tag already exists")
    with pytest.raises(s.ValidationError) as e:
        s.change_status(conn, equipment["id"], "nope", users["admin"]["id"], FIXED_NOW)
    assert e.value.field == "status"
    s.change_status(conn, equipment["id"], "out_of_service", users["admin"]["id"], FIXED_NOW)
    with pytest.raises(s.Conflict) as e:
        s.change_status(conn, equipment["id"], "available", users["admin"]["id"], FIXED_NOW)
    assert (e.value.field, e.value.message) == ("status", "Invalid status transition out_of_service -> available")


def test_update_equipment_changes_only_supplied_fields(conn, users, equipment):
    out = s.update_equipment(conn, equipment["id"], {"location": " Lab 5 ", "description": "New"},
                             users["admin"]["id"], FIXED_NOW)
    assert (out["location"], out["description"], out["name"]) == ("Lab 5", "New", "Oscilloscope")
    row = conn.execute("SELECT detail FROM audit_log WHERE action='update'").fetchone()
    assert row["detail"] == "location,description"


def test_fault_field_errors(conn, users, equipment):
    with pytest.raises(s.ValidationError) as e:
        s.report_fault(conn, equipment["id"], {"description": "Long enough text", "severity": "x"}, users["staff1"],
                       FIXED_NOW)
    assert (e.value.field, e.value.message) == ("severity", "severity must be one of low, medium, high, critical")
    f = s.report_fault(conn, equipment["id"], {"description": "  Long enough text  ", "severity": "high"},
                       users["staff1"], FIXED_NOW)
    assert (f["description"], f["status"], f["reported_by"]) == ("Long enough text", "open", users["staff1"]["id"])
    s.update_fault_status(conn, f["id"], "resolved", users["tech1"], FIXED_NOW)
    with pytest.raises(s.Conflict) as e:
        s.update_fault_status(conn, f["id"], "in_progress", users["tech1"], FIXED_NOW)
    assert e.value.message == "Invalid fault transition resolved -> in_progress"


def test_maintenance_field_errors(conn, users, equipment):
    with pytest.raises(s.ValidationError) as e:
        s.schedule_maintenance(conn, equipment["id"], {"task": "x", "scheduled_date": "2026-11-15"}, users["admin"],
                               FIXED_NOW)
    assert (e.value.field, e.value.message) == ("scheduled_date", "scheduled_date cannot be in the past")
    with pytest.raises(s.ValidationError) as e:
        s.schedule_maintenance(conn, equipment["id"], {"task": "x", "scheduled_date": "2026-11-16",
                                                       "technician_id": "1"}, users["admin"], FIXED_NOW)
    assert (e.value.field, e.value.message) == ("technician_id", "technician_id must be an integer")
    with pytest.raises(s.ValidationError) as e:
        s.schedule_maintenance(conn, equipment["id"], {"task": "x", "scheduled_date": "2026-11-16",
                                                       "technician_id": users["staff1"]["id"]}, users["admin"], FIXED_NOW)
    assert e.value.message == "technician_id must refer to a technician"


# --- G2: assignment actually persists ---------------------------------------------
def test_assign_technician_persists_and_audits(conn, users, equipment):
    m = s.schedule_maintenance(conn, equipment["id"], {"task": "Calibrate", "scheduled_date": "2026-11-20"},
                               users["admin"], FIXED_NOW)
    assert m["technician_id"] is None
    out = s.assign_technician(conn, m["id"], users["tech2"]["id"], users["admin"], FIXED_NOW)
    assert out["technician_id"] == users["tech2"]["id"]
    assert s.get_maintenance(conn, m["id"])["technician_id"] == users["tech2"]["id"]
    row = conn.execute("SELECT user_id, entity_id, detail FROM audit_log WHERE action='assign'").fetchone()
    assert tuple(row) == (users["admin"]["id"], m["id"], str(users["tech2"]["id"]))
    # the newly-assigned technician can now work on it, the old one cannot
    s.start_maintenance(conn, m["id"], users["tech2"], FIXED_NOW)
    with pytest.raises(s.Forbidden) as e:
        s.complete_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    assert e.value.message == "Only the assigned technician or an admin can update this task"


def test_assign_unknown_or_cancelled(conn, users, equipment):
    with pytest.raises(s.NotFound):
        s.assign_technician(conn, 999, users["tech1"]["id"], users["admin"], FIXED_NOW)
    m = s.schedule_maintenance(conn, equipment["id"], {"task": "x", "scheduled_date": "2026-11-20"},
                               users["admin"], FIXED_NOW)
    conn.execute("UPDATE maintenance SET status='cancelled' WHERE id=?", (m["id"],))
    with pytest.raises(s.Conflict) as e:
        s.assign_technician(conn, m["id"], users["tech1"]["id"], users["admin"], FIXED_NOW)
    assert e.value.message == "Cannot reassign a closed maintenance task"


# --- G3: purpose boundaries ------------------------------------------------------
@pytest.mark.parametrize("purpose,ok", [("", True), ("p" * 200, True), ("p" * 201, False)])
def test_purpose_length_boundaries(conn, users, equipment, purpose, ok):
    data = {"start_time": fmt(T), "end_time": fmt(T + timedelta(hours=1)), "purpose": purpose}
    if ok:
        assert s.create_booking(conn, equipment["id"], data, users["staff1"], FIXED_NOW)["purpose"] == purpose
    else:
        with pytest.raises(s.ValidationError) as e:
            s.create_booking(conn, equipment["id"], data, users["staff1"], FIXED_NOW)
        assert e.value.field == "purpose"


def test_booking_record_contents(conn, users, equipment):
    b = s.create_booking(conn, equipment["id"], {"start_time": fmt(T), "end_time": fmt(T + timedelta(hours=1)),
                                                 "purpose": "Lab 3"}, users["staff1"], FIXED_NOW)
    assert (b["equipment_id"], b["user_id"], b["start_time"], b["end_time"], b["created_at"]) == \
        (equipment["id"], users["staff1"]["id"], fmt(T), fmt(T + timedelta(hours=1)), fmt(FIXED_NOW))
    listed = s.list_bookings(conn, users["staff1"], equipment["id"])[0]
    assert (listed["asset_tag"], listed["equipment_name"], listed["username"]) == ("LAB-0001", "Oscilloscope", "staff1")


# --- G4: delete + list_faults -------------------------------------------------------
def test_delete_equipment_rules(conn, users, equipment):
    admin = users["admin"]["id"]
    b = s.create_booking(conn, equipment["id"], {"start_time": fmt(T), "end_time": fmt(T + timedelta(hours=1))},
                         users["staff1"], FIXED_NOW)
    with pytest.raises(s.Conflict) as e:
        s.delete_equipment(conn, equipment["id"], admin, FIXED_NOW)
    assert e.value.message == "Cannot delete equipment with active or upcoming bookings"
    f = s.report_fault(conn, equipment["id"], {"description": "Cracked screen glass", "severity": "low"},
                       users["staff1"], FIXED_NOW)
    later = T + timedelta(hours=1)  # booking has ended by now, so only the fault blocks deletion
    with pytest.raises(s.Conflict) as e:
        s.delete_equipment(conn, equipment["id"], admin, later)
    assert e.value.message == "Cannot delete equipment with unresolved faults"
    s.update_fault_status(conn, f["id"], "in_progress", users["tech1"], FIXED_NOW)
    with pytest.raises(s.Conflict):
        s.delete_equipment(conn, equipment["id"], admin, later)
    s.update_fault_status(conn, f["id"], "resolved", users["tech1"], FIXED_NOW)
    s.delete_equipment(conn, equipment["id"], admin, later)
    with pytest.raises(s.NotFound):
        s.get_equipment(conn, equipment["id"])
    assert conn.execute("SELECT COUNT(*) FROM bookings WHERE id=?", (b["id"],)).fetchone()[0] == 0
    assert conn.execute("SELECT action FROM audit_log WHERE action='delete'").fetchone() is not None


def test_cancelled_booking_does_not_block_delete(conn, users, equipment):
    b = s.create_booking(conn, equipment["id"], {"start_time": fmt(T), "end_time": fmt(T + timedelta(hours=1))},
                         users["staff1"], FIXED_NOW)
    s.cancel_booking(conn, b["id"], users["staff1"], FIXED_NOW)
    s.delete_equipment(conn, equipment["id"], users["admin"]["id"], FIXED_NOW)


def test_delete_missing_equipment(conn, users):
    with pytest.raises(s.NotFound):
        s.delete_equipment(conn, 404, users["admin"]["id"], FIXED_NOW)


def test_list_faults_filter_and_order(conn, users, equipment):
    s.report_fault(conn, equipment["id"], {"description": "First fault entry", "severity": "low"},
                   users["staff1"], FIXED_NOW)
    f2 = s.report_fault(conn, equipment["id"], {"description": "Second fault entry", "severity": "high"},
                        users["staff1"], FIXED_NOW + timedelta(minutes=5))
    s.update_fault_status(conn, f2["id"], "resolved", users["tech1"], FIXED_NOW)
    all_f = s.list_faults(conn)
    assert [f["description"] for f in all_f] == ["Second fault entry", "First fault entry"]
    assert all_f[0]["asset_tag"] == "LAB-0001" and all_f[0]["equipment_name"] == "Oscilloscope"
    assert [f["description"] for f in s.list_faults(conn, "open")] == ["First fault entry"]
    assert [f["description"] for f in s.list_faults(conn, "resolved")] == ["Second fault entry"]


# --- G5: search parameters bound to the right columns ------------------------------
def test_search_matches_each_column_independently(conn, users):
    s.create_equipment(conn, {"asset_tag": "LAB-0010", "name": "Alpha", "location": "Room A",
                              "description": "contains zeta"}, users["admin"]["id"], FIXED_NOW)
    s.create_equipment(conn, {"asset_tag": "LAB-0020", "name": "Beta", "location": "Room B"},
                       users["admin"]["id"], FIXED_NOW)
    assert [e["name"] for e in s.search_equipment(conn, q="alpha")] == ["Alpha"]
    assert [e["name"] for e in s.search_equipment(conn, q="0020")] == ["Beta"]
    assert [e["name"] for e in s.search_equipment(conn, q="zeta")] == ["Alpha"]
    assert [e["name"] for e in s.search_equipment(conn, location="Room B")] == ["Beta"]
    assert [e["name"] for e in s.search_equipment(conn, q="a", location="Room B")] == ["Beta"]
    assert [e["asset_tag"] for e in s.search_equipment(conn)] == ["LAB-0010", "LAB-0020"]


def test_list_maintenance_joins_technician_name(conn, users, equipment):
    s.schedule_maintenance(conn, equipment["id"], {"task": "Calibrate", "scheduled_date": "2026-11-20",
                                                   "technician_id": users["tech1"]["id"]}, users["admin"], FIXED_NOW)
    m = s.list_maintenance(conn, FIXED_NOW.date())[0]
    assert (m["technician"], m["asset_tag"], m["equipment_name"], m["overdue"]) == \
        ("tech1", "LAB-0001", "Oscilloscope", False)


# --- Run-2 survivors (see docs/mutation-analysis.md, class OTHER) -----------------
def test_availability_percentage_rounds_to_one_decimal(conn, users):
    for i in range(3):
        s.create_equipment(conn, {"asset_tag": f"LAB-010{i}", "name": "E", "location": "L"},
                           users["admin"]["id"], FIXED_NOW)
    s.change_status(conn, 1, "out_of_service", users["admin"]["id"], FIXED_NOW)
    s.change_status(conn, 2, "out_of_service", users["admin"]["id"], FIXED_NOW)
    assert s.summary_report(conn, FIXED_NOW)["availability_pct"] == 33.3


@pytest.mark.parametrize("length,ok", [(200, True), (201, False)])
def test_maintenance_task_length_boundary(conn, users, equipment, length, ok):
    data = {"task": "t" * length, "scheduled_date": "2026-11-20"}
    if ok:
        s.schedule_maintenance(conn, equipment["id"], data, users["admin"], FIXED_NOW)
    else:
        with pytest.raises(s.ValidationError) as e:
            s.schedule_maintenance(conn, equipment["id"], data, users["admin"], FIXED_NOW)
        assert e.value.field == "task"


@pytest.mark.parametrize("call,field,msg", [
    (lambda c, u, e: s.parse_datetime(1, "start_time"), "start_time", None),
    (lambda c, u, e: s.parse_date("bad", "scheduled_date"), "scheduled_date", None),
    (lambda c, u, e: s._require_text({"d": "ab"}, "d", 10, min_len=5), "d", None),
    (lambda c, u, e: s.validate_equipment({"asset_tag": "x"}), "asset_tag", "asset_tag must match LAB-0000 format"),
    (lambda c, u, e: s.search_equipment(c, status="bad"), "status", "Unknown status filter"),
    (lambda c, u, e: s.change_status(c, e["id"], "bad", 1, FIXED_NOW), "status", "Unknown status"),
    (lambda c, u, e: s.schedule_maintenance(c, e["id"], {"task": "x", "scheduled_date": None}, u["admin"],
                                            FIXED_NOW), "scheduled_date", None),
    (lambda c, u, e: s.schedule_maintenance(c, e["id"], {"task": "x", "scheduled_date": "2026-11-20",
                                                         "technician_id": 99999}, u["admin"], FIXED_NOW),
     "technician_id", "technician_id must refer to a technician"),
])
def test_validation_errors_carry_field(conn, users, equipment, call, field, msg):
    with pytest.raises(s.ValidationError) as e:
        call(conn, users, equipment)
    assert e.value.field == field
    if msg:
        assert e.value.message == msg


def test_unknown_fault_status_field(conn, users, equipment):
    f = s.report_fault(conn, equipment["id"], {"description": "Long enough text", "severity": "low"},
                       users["staff1"], FIXED_NOW)
    with pytest.raises(s.ValidationError) as e:
        s.update_fault_status(conn, f["id"], "closed", users["tech1"], FIXED_NOW)
    assert (e.value.field, e.value.message) == ("status", "Unknown fault status")


def test_duplicate_tag_on_update_reports_field(conn, users, equipment):
    s.create_equipment(conn, {"asset_tag": "LAB-0002", "name": "B", "location": "X"}, users["admin"]["id"], FIXED_NOW)
    with pytest.raises(s.Conflict) as e:
        s.update_equipment(conn, equipment["id"], {"asset_tag": "LAB-0002"}, users["admin"]["id"], FIXED_NOW)
    assert (e.value.field, e.value.message) == ("asset_tag", "asset_tag already exists")


def test_maintenance_status_changes_attributed_in_audit(conn, users, equipment):
    m = s.schedule_maintenance(conn, equipment["id"], {"task": "x", "scheduled_date": "2026-11-20",
                                                       "technician_id": users["tech1"]["id"]}, users["admin"], FIXED_NOW)
    s.start_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    s.complete_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    rows = conn.execute("SELECT user_id, detail FROM audit_log WHERE action='status' ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [
        (users["tech1"]["id"], "available->under_maintenance (maintenance started)"),
        (users["tech1"]["id"], "under_maintenance->available (maintenance completed)"),
    ]


def test_lifecycle_conflict_messages(conn, users, equipment):
    m = s.schedule_maintenance(conn, equipment["id"], {"task": "x", "scheduled_date": "2026-11-20",
                                                       "technician_id": users["tech1"]["id"]}, users["admin"], FIXED_NOW)
    with pytest.raises(s.Conflict) as e:
        s.complete_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    assert e.value.message == "Only in-progress maintenance can be completed"
    s.start_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    with pytest.raises(s.Conflict) as e:
        s.start_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    assert e.value.message == "Only scheduled maintenance can be started"
