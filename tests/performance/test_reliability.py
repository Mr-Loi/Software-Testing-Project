"""Q4 Reliability & data-integrity experiments.

E1 Concurrency: N threads race to book the same slot -> exactly one wins.
E2 Fault injection: make the second write of a multi-step operation fail and
   check the first write is rolled back (atomicity).
Traceability: REQ-DM-01/03 / RISK-01, RISK-05
"""
import sqlite3
import threading
from datetime import timedelta

import pytest

from app import services as s
from app.db import connect, init_db
from tests.conftest import FIXED_NOW, login

pytestmark = pytest.mark.perf


@pytest.mark.parametrize("threads", [2, 8, 20])
def test_concurrent_double_booking_prevented(tmp_path, threads):
    db = str(tmp_path / "race.sqlite")
    c = connect(db)
    init_db(c)
    from app.auth import create_user
    ids = [create_user(c, f"u{i}", "pw", "staff") for i in range(threads)]
    eq = s.create_equipment(c, {"asset_tag": "LAB-0001", "name": "E", "location": "L"}, ids[0], FIXED_NOW)
    c.close()

    start = (FIXED_NOW + timedelta(days=1)).strftime(s.ISO)
    end = (FIXED_NOW + timedelta(days=1, hours=1)).strftime(s.ISO)
    barrier = threading.Barrier(threads)
    results = []

    def worker(uid):
        conn = connect(db)
        barrier.wait()
        try:
            s.create_booking(conn, eq["id"], {"start_time": start, "end_time": end},
                             {"id": uid, "role": "staff"}, FIXED_NOW)
            results.append("ok")
        except s.Conflict:
            results.append("conflict")
        finally:
            conn.close()

    ts = [threading.Thread(target=worker, args=(u,)) for u in ids]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert results.count("ok") == 1 and results.count("conflict") == threads - 1
    check = connect(db)
    assert check.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 1
    check.close()


def _fail_on(conn, table, column, value):
    """Install a trigger that makes a specific UPDATE fail (fault injection)."""
    conn.execute(f"""CREATE TRIGGER inject_fault BEFORE UPDATE OF {column} ON {table}
                     WHEN NEW.{column} = '{value}' BEGIN SELECT RAISE(ABORT, 'injected failure'); END""")


def test_critical_fault_report_is_atomic(conn, users, equipment):
    """If taking equipment out of service fails, the fault must not be half-recorded."""
    _fail_on(conn, "equipment", "status", "out_of_service")
    with pytest.raises(sqlite3.DatabaseError):
        s.report_fault(conn, equipment["id"], {"description": "Burning smell from unit", "severity": "critical"},
                       users["staff1"], FIXED_NOW)
    faults = conn.execute("SELECT COUNT(*) FROM faults").fetchone()[0]
    status = s.get_equipment(conn, equipment["id"])["status"]
    assert (faults, status) == (0, "available"), "fault stored but equipment still bookable (inconsistent)"


def test_complete_maintenance_is_atomic(conn, users, equipment):
    m = s.schedule_maintenance(conn, equipment["id"], {"task": "Service", "scheduled_date": "2026-11-16",
                                                       "technician_id": users["tech1"]["id"]},
                               users["admin"], FIXED_NOW)
    s.start_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    _fail_on(conn, "equipment", "status", "available")
    with pytest.raises(sqlite3.DatabaseError):
        s.complete_maintenance(conn, m["id"], users["tech1"], FIXED_NOW)
    assert s.get_maintenance(conn, m["id"])["status"] == "in_progress"


def test_complete_maintenance_when_equipment_went_out_of_service(app, as_role, admin_eq):
    """Exploratory scenario turned into a test: a critical fault is reported
    while maintenance is in progress, then the technician completes the task."""
    admin, tech = as_role("admin"), as_role("tech1")
    tech_id = tech.get("/api/me").json["user"]["id"]
    m = admin.post(f"/api/equipment/{admin_eq['id']}/maintenance",
                   json={"task": "Service", "scheduled_date": "2026-11-16", "technician_id": tech_id}).json
    tech.post(f"/api/maintenance/{m['id']}/start")
    as_role("staff1").post(f"/api/equipment/{admin_eq['id']}/faults",
                           json={"description": "Casing cracked badly", "severity": "critical"})
    r = tech.post(f"/api/maintenance/{m['id']}/complete")
    record = [x for x in admin.get("/api/maintenance").json if x["id"] == m["id"]][0]
    eq = admin.get(f"/api/equipment/{admin_eq['id']}").json
    # Whatever the outcome, response and stored state must agree.
    if r.status_code == 200:
        assert record["status"] == "completed"
    else:
        assert record["status"] == "in_progress", f"API said {r.status_code} but record is {record['status']}"
    assert eq["status"] == "out_of_service", "an open critical fault must keep equipment out of service"


def test_app_recovers_after_db_locked(app, tmp_path):
    """A long-held write lock should produce a handled error, not a hang or crash."""
    app.config["PROPAGATE_EXCEPTIONS"] = False
    c = login(app, "admin")
    blocker = sqlite3.connect(app.config["DATABASE"], timeout=0)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        import app.db as dbmod
        orig = dbmod.connect

        def fast_connect(path):
            conn = orig(path)
            conn.execute("PRAGMA busy_timeout = 200")
            return conn
        dbmod.connect = fast_connect
        r = c.post("/api/equipment", json={"asset_tag": "LAB-0777", "name": "n", "location": "l"})
        assert r.status_code in (500, 503)
    finally:
        dbmod.connect = orig
        blocker.rollback()
        blocker.close()
    assert c.post("/api/equipment", json={"asset_tag": "LAB-0777", "name": "n", "location": "l"}).status_code == 201
