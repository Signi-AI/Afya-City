import csv
import json
from pathlib import Path

EXPECTED_HEADER = [
    "code",
    "name",
    "facility_type",
    "ward",
    "lat",
    "lng",
    "is_pilot",
    "dhis2_org_unit_id",
]
ALLOWED_FACILITY_TYPES = {"hospital", "health_centre", "dispensary"}


def _resolve_fixtures_dir() -> Path:
    backend_dir = Path(__file__).resolve().parents[1]
    candidates = (
        backend_dir / "fixtures",
        backend_dir.parent / "fixtures",
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(
        f"Could not locate fixtures directory in any of: {[str(c) for c in candidates]}"
    )


FIXTURES_DIR = _resolve_fixtures_dir()
FACILITIES_CSV_PATH = FIXTURES_DIR / "facilities" / "mbeya_facilities_synthetic.csv"
GROUND_TRUTH_PATH = FIXTURES_DIR / "synthetic" / "ground_truth.json"


def _load_facility_rows() -> tuple[list[str], list[dict[str, str]]]:
    with FACILITIES_CSV_PATH.open("r", encoding="utf-8", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        header = list(reader.fieldnames or [])
        rows = list(reader)
    return header, rows


def test_facility_csv_exists_with_lf_newlines_and_exact_header() -> None:
    assert FACILITIES_CSV_PATH.is_file()
    raw_bytes = FACILITIES_CSV_PATH.read_bytes()
    assert b"\r\n" not in raw_bytes
    assert raw_bytes.endswith(b"\n")

    header, _ = _load_facility_rows()
    assert header == EXPECTED_HEADER


def test_facility_csv_contains_19_valid_synthetic_rows() -> None:
    _, rows = _load_facility_rows()
    assert len(rows) == 19

    codes: set[str] = set()
    dhis2_ids: set[str] = set()
    blank_dhis2_count = 0

    for row in rows:
        code = row["code"].strip()
        assert code.startswith("SYN-MBY-")
        assert code not in codes
        codes.add(code)

        assert row["name"].strip()
        assert row["ward"].strip()
        assert row["facility_type"] in ALLOWED_FACILITY_TYPES
        assert row["is_pilot"] in {"true", "false"}

        lat = float(row["lat"])
        lng = float(row["lng"])
        assert -9.2 <= lat <= -8.6
        assert 33.2 <= lng <= 33.8

        dhis2_id = row["dhis2_org_unit_id"].strip()
        if not dhis2_id:
            blank_dhis2_count += 1
        else:
            assert dhis2_id.startswith("SYN_OU_")
            assert dhis2_id not in dhis2_ids
            dhis2_ids.add(dhis2_id)

    assert blank_dhis2_count >= 1


def test_facility_csv_pilot_rows_match_synthetic_ground_truth() -> None:
    _, rows = _load_facility_rows()
    pilot_rows = [row for row in rows if row["is_pilot"] == "true"]
    assert len(pilot_rows) == 6

    pilot_type_counts = {
        "hospital": sum(1 for row in pilot_rows if row["facility_type"] == "hospital"),
        "health_centre": sum(1 for row in pilot_rows if row["facility_type"] == "health_centre"),
    }
    assert pilot_type_counts == {"hospital": 2, "health_centre": 4}

    ground_truth = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    expected_pilot_names = {
        record["facility"]
        for report in ground_truth["reports"]
        for record in report["records"]
        if not record["facility"].startswith("Kituo cha Afya ")
    }
    assert {row["name"] for row in pilot_rows} == expected_pilot_names
