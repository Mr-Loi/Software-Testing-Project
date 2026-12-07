"""Q1 Unit tests: status state machine, faults, maintenance, overdue, reports.

Techniques: state transition testing (full 4x4 matrix incl. invalid
transitions), BVA on fault description and overdue date, decision tables.
Traceability: REQ-ST-01, REQ-FT-01..03, REQ-MT-01..04, REQ-RP-01 /
RISK-03, RISK-04, RISK-07
"""
import itertools
from datetime import timedelta

import pytest

from app import services as s
from tests.conftest import FIXED_NOW

pytestmark = pytest.mark.unit

# Manual transitions only. available <-> booked is system-managed (ISS-04,
# tests/unit/test_booking_status_sync.py) so it is refused here.
VALID_TRANSITIONS = {
    ("available", "under_maintenance"), ("available", "out_of_service"),
    ("booked", "under_maintenance"), ("booked", "out_of_service"),
    ("under_maintenance", "available"), ("under_maintenance", "out_of_service"),
    ("out_of_service", "under_maintenance"),
}


@pytest.mark.parametrize("src,dst", list(itertools.product(s.STATUSES, s.STATUSES)))
def test_status_transition_matrix(conn, users, equipment, src, dst):
    conn.execute("UPDATE equipment SET status=? WHERE id=?", (src, equipment["id"]))
    if src == dst or (src, dst) in VALID_TRANSITIONS:
        assert s.change_status(conn, equipment["id"], dst, users["admin"]["id"], FIXED_NOW)["status"] == dst
    else:
        with pytest.raises(s.Conflict, match="Invalid status transition"):
            s.change_status(conn, equipment["id"], dst, users["admin"]["id"], FIXED_NOW)
        assert s.get_equipment(conn, equipment["id"])["status"] == src


def test_unknown_status_rejected(conn, users, equipment):
    with pytest.raises(s.ValidationError):
        s.change_status(conn, equipment["id"], "broken", users["admin"]["id"], FIXED_NOW)


def test_status_change_is_audited(conn, users, equipment):
    s.change_status(conn, equipment["id"], "out_of_service", users["admin"]["id"], FIXED_NOW)
    row = conn.execute("SELECT detail FROM audit_log WHERE action='status'").fetchone()
    assert row["detail"].startswith("available->out_of_service")


# --- faults -----------------------------------------------------------------
@pytest.mark.parametrize("length,ok", [(9, False), (10, True), (11, True), (1000, True), (1001, False)])
def test_fault_description_boundaries(conn, users, equipment, length, ok):
    data = {"description": "x" * length, "severity": "low"}
    if ok:
        s.report_fault(conn, equipment["id"], data, users["staff1"], FIXED_NOW)
    else:
        with pytest.raises(s.ValidationError):
            s.report_fault(conn, equipment["id"], data, users["staff1"], FIXED_NOW)


@pytest.mark.parametrize("severity", ["", "urgent", "CRITICAL", None, 3])
def test_invalid_severity(conn, users, equipment, severity):
    with pytest.raises(s.ValidationError):
        s.report_fault(conn, equipment["id"], {"description": "Display is flickering", "severity": severity},
                       users["staff1"], FIXED_NOW)


# Decision table: severity x current status -> resulting equipment status
@pytest.mark.parametrize("severity,before,after", [
    ("low", "available", "available"),
    ("medium", "available", "available"),
    ("high", "available", "available"),
    ("critical", "available", "out_of_service"),
    ("critical", "booked", "out_of_service"),
    ("critical", "under_maintenance", "out_of_service"),
    ("critical", "out_of_service", "out_of_service"),
])
def test_fault_severity_effect_on_status(conn, users, equipment, severity, before, after):
    conn.execute("UPDATE equipment SET status=? WHERE id=?", (before, equipment["id"]))
    s.report_fault(conn, equipment["id"], {"description": "Smoke from the PSU unit", "severity": severity},
                   users["staff1"], FIXED_NOW)
    assert s.get_equipment(conn, equipment["id"])["status"] == after


def test_fault_status_transitions(conn, users, equipment):
    f = s.report_fault(conn, equipment["id"], {"description": "Fan is very noisy", "severity": "low"},
                       users["staff1"], FIXED_NOW)
    f = s.update_fault_status(conn, f["id"], "in_progress", users["tech1"], FIXED_NOW)
    assert f["resolved_at"] is None
    f = s.update_fault_status(conn, f["id"], "resolved", users["tech1"], FIXED_NOW)
    assert f["resolved_at"] == FIXED_NOW.strftime(s.ISO)
    with pytest.raises(s.Conflict):
        s.update_fault_status(conn, f["id"], "open", users["tech1"], FIXED_NOW)


def test_fault_unknown_status(conn, users, equipment):
    f = s.report_fault(conn, equipment["id"], {"description": "Fan is very noisy", "severity": "low"},
                       users["staff1"], FIXED_NOW)
    with pytest.raises(s.ValidationError):
        s.update_fault_status(conn, f["id"], "closed", users["tech1"], FIXED_NOW)


# --- maintenance ------------------------------------------------------------------
def sched(conn, eq, users, days=0, tech="tech1"):
    return s.schedule_maintenance(conn, eq["id"], {
        "task": "Calibrate", "scheduled_date": (FIXED_NOW.date() + timedelta(days=days)).isoformat(),
        "technician_id": users[tech]["id"] if tech else None}, users["admin"], FIXED_NOW)


@pytest.mark.parametrize("days,ok", [(-1, False), (0, True), (1, True)])
def test_schedule_date_boundary(conn, users, equipment, days, ok):
    if ok:
        assert sched(conn, equipment, users, days)["status"] == "scheduled"
    else:
        with pytest.raises(s.ValidationError, match="past"):
            sched(conn, equipment, users, days)


@pytest.mark.parametrize("tech_id", ["staff1", "admin"])
def test_only_technicians_can_be_assigned(conn, users, equipment, tech_id):
    with pytest.raises(s.ValidationError, match="technician"):
        sched(conn, equipment, users, tech=tech_id)


@pytest.mark.parametrize("bad", ["2", 2.0, True, 99999])
def test_assign_invalid_technician_ids(conn, users, equipment, bad):
    m = sched(conn, equipment, users, tech=None)
    with pytest.raises(s.ValidationError):
        s.assign_technician(conn, m["id"], bad, users["admin"], FIXED_NOW)


def test_maintenance_lifecycle_updates_equipment(conn, users, equipment):
    m = sched(conn, equipment, users)
    s.start_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    assert s.get_equipment(conn, equipment["id"])["status"] == "under_maintenance"
    m = s.complete_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    assert m["status"] == "completed" and m["completed_at"]
    assert s.get_equipment(conn, equipment["id"])["status"] == "available"


def test_only_assigned_technician_or_admin(conn, users, equipment):
    m = sched(conn, equipment, users)
    with pytest.raises(s.Forbidden):
        s.start_maintenance(conn, m["id"], users["tech2"], FIXED_NOW)
    s.start_maintenance(conn, m["id"], users["admin"], FIXED_NOW)


def test_cannot_complete_before_start_or_twice(conn, users, equipment):
    m = sched(conn, equipment, users)
    with pytest.raises(s.Conflict):
        s.complete_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    s.start_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    with pytest.raises(s.Conflict):
        s.start_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)


def test_cannot_reassign_closed_task(conn, users, equipment):
    m = sched(conn, equipment, users)
    s.start_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    s.complete_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    with pytest.raises(s.Conflict):
        s.assign_technician(conn, m["id"], users["tech2"]["id"], users["admin"], FIXED_NOW)


# Overdue: decision table on (due date vs today) x status
@pytest.mark.parametrize("due_offset,status,overdue", [
    (-1, "scheduled", True), (0, "scheduled", False), (1, "scheduled", False),
    (-1, "in_progress", True), (-1, "completed", False), (-1, "cancelled", False),
    (-30, "scheduled", True),
])
def test_is_overdue(due_offset, status, overdue):
    today = FIXED_NOW.date()
    m = {"status": status, "scheduled_date": (today + timedelta(days=due_offset)).isoformat()}
    assert s.is_overdue(m, today) is overdue


def test_overdue_list_filter(conn, users, equipment):
    sched(conn, equipment, users, days=0)
    later = FIXED_NOW.date() + timedelta(days=2)
    assert len(s.list_maintenance(conn, later, overdue_only=True)) == 1
    assert s.list_maintenance(conn, FIXED_NOW.date(), overdue_only=True) == []


# --- reports ----------------------------------------------------------------------
def test_summary_report_counts(conn, users):
    admin = users["admin"]
    eqs = [s.create_equipment(conn, {"asset_tag": f"LAB-000{i}", "name": f"E{i}", "location": "L"},
                              admin["id"], FIXED_NOW) for i in range(4)]
    s.report_fault(conn, eqs[0]["id"], {"description": "Totally broken now", "severity": "critical"},
                   users["staff1"], FIXED_NOW)
    f = s.report_fault(conn, eqs[1]["id"], {"description": "Minor scratch here", "severity": "low"},
                       users["staff1"], FIXED_NOW)
    s.update_fault_status(conn, f["id"], "resolved", users["tech1"], FIXED_NOW)
    sched(conn, eqs[2], users, days=0)
    r = s.summary_report(conn, FIXED_NOW + timedelta(days=1))
    assert r["equipment_total"] == 4
    assert r["equipment_by_status"]["out_of_service"] == 1
    assert r["availability_pct"] == 75.0
    assert r["outstanding_faults_total"] == 1 and r["outstanding_faults"]["critical"] == 1
    assert r["maintenance_overdue"] == 1 and r["maintenance_scheduled"] == 1


def test_summary_report_empty_db(conn):
    r = s.summary_report(conn, FIXED_NOW)
    assert r["equipment_total"] == 0 and r["availability_pct"] == 0.0


def test_completed_in_last_30_days_boundary(conn, users, equipment):
    m = sched(conn, equipment, users)
    s.start_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    s.complete_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    assert s.summary_report(conn, FIXED_NOW + timedelta(days=30))["maintenance_completed_30d"] == 1
    assert s.summary_report(conn, FIXED_NOW + timedelta(days=30, minutes=1))["maintenance_completed_30d"] == 0
