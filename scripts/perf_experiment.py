"""Performance experiment (Q4).

Hypothesis: read endpoints scale roughly linearly with data volume; endpoints
that return unbounded lists will breach a 200 ms p95 budget first.

Method: for each dataset size, build a fresh SQLite DB, seed N equipment with
4 bookings each, then time R repetitions of each endpoint through the Flask
test client (in-process, so network cost is excluded). Writes JSON + CSV to
evidence/performance/.

Usage: python scripts/perf_experiment.py [--sizes 100 1000 5000] [--reps 50]
"""
import argparse
import csv
import json
import os
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("LABTRACK_HASH_METHOD", "pbkdf2:sha256:1000")

from app import create_app  # noqa: E402
from app.auth import create_user  # noqa: E402
from app.db import connect, init_db  # noqa: E402

NOW = datetime(2026, 11, 16, 9, 0)
BUDGET_MS = 200


def seed(db, n):
    c = connect(db)
    init_db(c)
    admin = create_user(c, "admin", "pw", "admin")
    staff = create_user(c, "staff1", "pw", "staff")
    c.execute("BEGIN")
    for i in range(n):
        c.execute("INSERT INTO equipment (asset_tag,name,description,location,status,created_at) VALUES (?,?,?,?,?,?)",
                  (f"LAB-{i:04d}" if i < 10000 else f"LAB-X{i}", f"Device {i}", "perf", f"Room {i % 40}",
                   "available", NOW.isoformat()))
        for k in range(4):
            st = NOW + timedelta(days=1 + k, hours=i % 8)
            c.execute("INSERT INTO bookings (equipment_id,user_id,start_time,end_time,purpose,status,created_at)"
                      " VALUES (?,?,?,?,?,?,?)", (i + 1, staff, st.strftime("%Y-%m-%dT%H:%M"),
                                                (st + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"), "", "active",
                                                NOW.isoformat()))
        if i % 10 == 0:
            c.execute("INSERT INTO maintenance (equipment_id,task,scheduled_date,status) VALUES (?,?,?,?)",
                      (i + 1, "check", (NOW.date() - timedelta(days=i % 3)).isoformat(), "scheduled"))
    c.execute("COMMIT")
    c.close()
    return admin


def timed(fn, reps):
    out = []
    for _ in range(reps):
        t = time.perf_counter()
        r = fn()
        out.append((time.perf_counter() - t) * 1000)
        assert r.status_code < 400, r.status_code
    out.sort()
    return {"p50": round(statistics.median(out), 2), "p95": round(out[int(len(out) * 0.95) - 1], 2),
            "max": round(out[-1], 2)}


def run(sizes, reps):
    results = []
    for n in sizes:
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "perf.sqlite")
            seed(db, n)
            app = create_app({"DATABASE": db, "TESTING": True, "SECRET_KEY": "x", "CLOCK": lambda: NOW})
            c = app.test_client()
            c.post("/api/login", json={"username": "admin", "password": "pw"})
            counter = iter(range(10_000))
            cases = {
                "GET /api/equipment?q=Device 1": lambda: c.get("/api/equipment?q=Device 1"),
                "GET /api/equipment/<id>": lambda: c.get(f"/api/equipment/{n // 2}"),
                "GET /api/bookings (admin, all)": lambda: c.get("/api/bookings"),
                "GET /api/reports/summary": lambda: c.get("/api/reports/summary"),
                "POST /api/equipment/<id>/bookings": lambda: c.post(
                    f"/api/equipment/{(next(counter) % n) + 1}/bookings",
                    json={"start_time": "2026-12-20T10:00", "end_time": "2026-12-20T11:00"}),
            }
            for name, fn in cases.items():
                try:
                    stats = timed(fn, reps)
                except AssertionError:
                    stats = {"p50": None, "p95": None, "max": None}
                row = {"n_equipment": n, "n_bookings": n * 4, "endpoint": name, **stats,
                       "within_budget": stats["p95"] is not None and stats["p95"] <= BUDGET_MS}
                results.append(row)
                print(f"{n:>6} {name:<40} p50={stats['p50']:>8} p95={stats['p95']:>8} ms")
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="+", default=[100, 1000, 5000])
    ap.add_argument("--reps", type=int, default=50)
    ap.add_argument("--out", default="evidence/performance")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    res = run(a.sizes, a.reps)
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump({"budget_ms": BUDGET_MS, "results": res}, f, indent=2)
    with open(os.path.join(a.out, "results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(res[0]))
        w.writeheader()
        w.writerows(res)
