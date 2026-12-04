"""Q1 Unit tests: equipment validation and CRUD.

Technique: equivalence partitioning (EP) + boundary value analysis (BVA).
Traceability: REQ-EQ-01..05, REQ-DM-02 / RISK-05, RISK-06
"""
import pytest

from app import services as s
from tests.conftest import FIXED_NOW

pytestmark = pytest.mark.unit

VALID = {"asset_tag": "LAB-0001", "name": "Oscilloscope", "location": "G.12"}


# --- asset_tag: EP classes ---------------------------------------------------
@pytest.mark.parametrize("tag,ok", [
    ("LAB-0001", True),       # valid partition
    ("lab-0001", True),       # valid: normalised to upper case
    ("  LAB-9999  ", True),   # valid: whitespace trimmed
    ("LAB-000", False),       # BVA: 3 digits (one below)
    ("LAB-00001", False),     # BVA: 5 digits (one above)
    ("LAB0001", False),       # missing separator
    ("XYZ-0001", False),      # wrong prefix
    ("LAB-00A1", False),      # non-digit
    ("", False),              # empty
    (None, False),            # missing
    (1234, False),            # wrong type
])
def test_asset_tag_partitions(tag, ok):
    data = {**VALID, "asset_tag": tag}
    if ok:
        assert s.validate_equipment(data)["asset_tag"] == tag.strip().upper()
    else:
        with pytest.raises(s.ValidationError) as e:
            s.validate_equipment(data)
        assert e.value.field == "asset_tag"


# --- name length: BVA around 1 and 100 --------------------------------------
@pytest.mark.parametrize("length,ok", [(0, False), (1, True), (2, True), (99, True), (100, True), (101, False)])
def test_name_length_boundaries(length, ok):
    data = {**VALID, "name": "x" * length}
    if ok:
        assert len(s.validate_equipment(data)["name"]) == length
    else:
        with pytest.raises(s.ValidationError):
            s.validate_equipment(data)


@pytest.mark.parametrize("length,ok", [(0, True), (500, True), (501, False)])
def test_description_length_boundaries(length, ok):
    data = {**VALID, "description": "d" * length}
    if ok:
        s.validate_equipment(data)
    else:
        with pytest.raises(s.ValidationError):
            s.validate_equipment(data)


def test_whitespace_only_name_rejected():
    with pytest.raises(s.ValidationError, match="name is required"):
        s.validate_equipment({**VALID, "name": "   "})


def test_partial_validation_only_checks_supplied_fields():
    assert s.validate_equipment({"name": "New"}, partial=True) == {"name": "New"}


def test_create_and_get(conn, users):
    eq = s.create_equipment(conn, VALID, users["admin"]["id"], FIXED_NOW)
    assert eq["status"] == "available"
    assert s.get_equipment(conn, eq["id"])["asset_tag"] == "LAB-0001"


def test_duplicate_asset_tag_is_conflict(conn, users, equipment):
    with pytest.raises(s.Conflict):
        s.create_equipment(conn, {**VALID, "asset_tag": "lab-0001"}, users["admin"]["id"], FIXED_NOW)


def test_update_ignores_non_whitelisted_fields(conn, users, equipment):
    """Mass-assignment guard: 'status' must not be settable through update."""
    with pytest.raises(s.ValidationError, match="No updatable fields"):
        s.update_equipment(conn, equipment["id"], {"status": "out_of_service"}, users["admin"]["id"], FIXED_NOW)
    assert s.get_equipment(conn, equipment["id"])["status"] == "available"


def test_update_missing_equipment(conn, users):
    with pytest.raises(s.NotFound):
        s.update_equipment(conn, 999, {"name": "x"}, users["admin"]["id"], FIXED_NOW)


def test_update_to_duplicate_tag_conflicts(conn, users, equipment):
    other = s.create_equipment(conn, {**VALID, "asset_tag": "LAB-0002"}, users["admin"]["id"], FIXED_NOW)
    with pytest.raises(s.Conflict):
        s.update_equipment(conn, other["id"], {"asset_tag": "LAB-0001"}, users["admin"]["id"], FIXED_NOW)


def test_search_by_name_tag_and_status(conn, users):
    for i, (name, loc) in enumerate([("Oscilloscope", "G.12"), ("Centrifuge", "Bio 2"), ("Scope stand", "G.12")]):
        s.create_equipment(conn, {"asset_tag": f"LAB-00{i:02d}", "name": name, "location": loc},
                           users["admin"]["id"], FIXED_NOW)
    assert {e["name"] for e in s.search_equipment(conn, q="scope")} == {"Oscilloscope", "Scope stand"}
    assert [e["name"] for e in s.search_equipment(conn, q="LAB-0001")] == ["Centrifuge"]
    assert len(s.search_equipment(conn, location="G.12")) == 2
    assert len(s.search_equipment(conn, status="available")) == 3
    assert s.search_equipment(conn, status="booked") == []


def test_search_rejects_unknown_status(conn):
    with pytest.raises(s.ValidationError):
        s.search_equipment(conn, status="broken")
