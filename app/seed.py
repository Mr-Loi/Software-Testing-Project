"""Demo data. Passwords are for local demo only."""
from datetime import timedelta

from . import services as s
from .auth import create_user

DEMO_USERS = [("admin", "Admin#2026", "admin"), ("tech1", "Tech#2026", "technician"),
              ("tech2", "Tech#2026", "technician"), ("staff1", "Staff#2026", "staff"),
              ("staff2", "Staff#2026", "staff")]

DEMO_EQUIPMENT = [
    ("LAB-0001", "Oscilloscope Rigol DS1054Z", "4-channel 50MHz", "Room G.12"),
    ("LAB-0002", "Centrifuge Eppendorf 5424", "Microcentrifuge", "Bio Lab 2"),
    ("LAB-0003", "3D Printer Prusa MK4", "PLA/PETG", "Makerspace"),
    ("LAB-0004", "Spectrophotometer", "UV-Vis", "Chem Lab 1"),
    ("LAB-0005", "Raspberry Pi 5 kit", "Networking practicals", "Room G.12"),
    ("LAB-0006", "Fume cupboard", "Ducted", "Chem Lab 1"),
]


def seed(conn, now):
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        return
    ids = {u: create_user(conn, u, p, r) for u, p, r in DEMO_USERS}
    admin = {"id": ids["admin"], "role": "admin"}
    eq = [s.create_equipment(conn, {"asset_tag": t, "name": n, "description": d, "location": loc},
                             admin["id"], now) for t, n, d, loc in DEMO_EQUIPMENT]
    staff = {"id": ids["staff1"], "role": "staff"}
    start = (now + timedelta(days=1)).replace(hour=10, minute=0)
    s.create_booking(conn, eq[0]["id"], {"start_time": start.strftime(s.ISO),
                                         "end_time": (start + timedelta(hours=2)).strftime(s.ISO)}, staff, now)
    s.report_fault(conn, eq[2]["id"], {"description": "Nozzle clogs after ten minutes", "severity": "medium"},
                   staff, now)
    s.schedule_maintenance(conn, eq[1]["id"], {"task": "Annual rotor inspection",
                                               "scheduled_date": now.date().isoformat(),
                                               "technician_id": ids["tech1"]}, admin, now)
