from __future__ import annotations

import argparse
import csv
import math
import sys
from dataclasses import dataclass
from pathlib import Path

from geoalchemy2 import Geometry, WKTElement
from sqlalchemy import cast, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[1]
REQUIRED_CSV_COLUMNS = frozenset(
    {
        "code",
        "name",
        "facility_type",
        "ward",
        "lat",
        "lng",
        "is_pilot",
        "dhis2_org_unit_id",
    }
)
ALLOWED_FACILITY_TYPES = frozenset({"hospital", "health_centre", "dispensary"})
TRUE_VALUES = frozenset({"true", "1", "yes"})
FALSE_VALUES = frozenset({"false", "0", "no"})


def _ensure_backend_on_sys_path() -> None:
    backend_dir_str = str(BACKEND_DIR)
    if backend_dir_str not in sys.path:
        sys.path.insert(0, backend_dir_str)


def resolve_default_facilities_csv() -> Path:
    candidates = (
        BACKEND_DIR / "fixtures" / "facilities" / "mbeya_facilities_synthetic.csv",
        BACKEND_DIR.parent / "fixtures" / "facilities" / "mbeya_facilities_synthetic.csv",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"Could not locate default facilities CSV in any of: {[str(c) for c in candidates]}"
    )


@dataclass(frozen=True)
class FacilitySeedRow:
    code: str
    name: str
    facility_type: str
    ward: str | None
    lat: float | None
    lng: float | None
    is_pilot: bool
    dhis2_org_unit_id: str | None


def _parse_bool(raw_value: str, *, row_number: int, column: str) -> bool:
    normalized = raw_value.strip().lower()
    if normalized in TRUE_VALUES:
        return True
    if normalized in FALSE_VALUES:
        return False
    raise ValueError(f"Row {row_number}: invalid boolean for '{column}': '{raw_value}'.")


def _parse_coordinates(
    raw_lat: str,
    raw_lng: str,
    *,
    row_number: int,
) -> tuple[float | None, float | None]:
    stripped_lat = raw_lat.strip()
    stripped_lng = raw_lng.strip()
    if not stripped_lat and not stripped_lng:
        return None, None
    if not stripped_lat or not stripped_lng:
        raise ValueError(f"Row {row_number}: lat and lng must both be provided or both be blank.")

    try:
        lat = float(stripped_lat)
        lng = float(stripped_lng)
    except ValueError as exc:
        raise ValueError(
            f"Row {row_number}: invalid coordinate values lat='{raw_lat}', lng='{raw_lng}'."
        ) from exc

    if not math.isfinite(lat) or not (-90.0 <= lat <= 90.0):
        raise ValueError(f"Row {row_number}: lat must be a finite number between -90 and 90.")
    if not math.isfinite(lng) or not (-180.0 <= lng <= 180.0):
        raise ValueError(f"Row {row_number}: lng must be a finite number between -180 and 180.")
    return lat, lng


def load_facility_seed_rows(csv_path: Path) -> list[FacilitySeedRow]:
    if not csv_path.is_file():
        raise FileNotFoundError(f"Facilities CSV file not found: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        raw_fieldnames = list(reader.fieldnames or [])
        fieldnames = set(raw_fieldnames)
        if len(raw_fieldnames) != len(fieldnames):
            raise ValueError("CSV header contains duplicate column names.")
        missing_columns = sorted(REQUIRED_CSV_COLUMNS - fieldnames)
        if missing_columns:
            raise ValueError(f"CSV is missing required columns: {', '.join(missing_columns)}.")

        rows: list[FacilitySeedRow] = []
        seen_codes: set[str] = set()
        seen_dhis2_ids: set[str] = set()

        for row_number, raw_row in enumerate(reader, start=2):
            if None in raw_row or any(value is None for value in raw_row.values()):
                raise ValueError(f"Row {row_number}: column count does not match CSV header.")
            code = (raw_row.get("code") or "").strip()
            if not code or len(code) > 50 or any(char.isspace() for char in code):
                raise ValueError(f"Row {row_number}: invalid facility code '{code}'.")
            code_key = code.lower()
            if code_key in seen_codes:
                raise ValueError(f"Row {row_number}: duplicate facility code '{code}' in CSV.")
            seen_codes.add(code_key)

            name = (raw_row.get("name") or "").strip()
            if not name or len(name) > 200:
                raise ValueError(f"Row {row_number}: facility name is required (max 200 chars).")

            facility_type = (raw_row.get("facility_type") or "").strip()
            if facility_type not in ALLOWED_FACILITY_TYPES:
                raise ValueError(
                    f"Row {row_number}: invalid facility_type '{facility_type}'. "
                    f"Allowed: {', '.join(sorted(ALLOWED_FACILITY_TYPES))}."
                )

            ward_raw = (raw_row.get("ward") or "").strip()
            if len(ward_raw) > 100:
                raise ValueError(f"Row {row_number}: ward exceeds 100 characters.")
            ward = ward_raw or None

            dhis2_raw = (raw_row.get("dhis2_org_unit_id") or "").strip()
            if len(dhis2_raw) > 64 or any(char.isspace() for char in dhis2_raw):
                raise ValueError(f"Row {row_number}: invalid dhis2_org_unit_id '{dhis2_raw}'.")
            dhis2_org_unit_id = dhis2_raw or None
            if dhis2_org_unit_id is not None:
                if dhis2_org_unit_id in seen_dhis2_ids:
                    raise ValueError(
                        f"Row {row_number}: duplicate dhis2_org_unit_id "
                        f"'{dhis2_org_unit_id}' in CSV."
                    )
                seen_dhis2_ids.add(dhis2_org_unit_id)

            lat, lng = _parse_coordinates(
                raw_row.get("lat") or "",
                raw_row.get("lng") or "",
                row_number=row_number,
            )
            is_pilot = _parse_bool(
                raw_row.get("is_pilot") or "",
                row_number=row_number,
                column="is_pilot",
            )

            rows.append(
                FacilitySeedRow(
                    code=code,
                    name=name,
                    facility_type=facility_type,
                    ward=ward,
                    lat=lat,
                    lng=lng,
                    is_pilot=is_pilot,
                    dhis2_org_unit_id=dhis2_org_unit_id,
                )
            )

    if not rows:
        raise ValueError("Facilities CSV contains no data rows.")
    return rows


def _coords_match(
    existing_lat: float | None,
    existing_lng: float | None,
    target_lat: float | None,
    target_lng: float | None,
) -> bool:
    if existing_lat is None and existing_lng is None and target_lat is None and target_lng is None:
        return True
    if (
        existing_lat is None
        or existing_lng is None
        or target_lat is None
        or target_lng is None
    ):
        return False
    return math.isclose(existing_lat, target_lat, abs_tol=1e-9) and math.isclose(
        existing_lng, target_lng, abs_tol=1e-9
    )


def seed_facilities(db: Session, csv_path: Path | None = None) -> dict[str, int]:
    _ensure_backend_on_sys_path()
    from app.models.facility import Facility

    resolved_csv = csv_path if csv_path is not None else resolve_default_facilities_csv()
    seed_rows = load_facility_seed_rows(resolved_csv)

    existing_rows = db.execute(
        select(
            Facility,
            func.ST_Y(cast(Facility.location, Geometry)).label("lat"),
            func.ST_X(cast(Facility.location, Geometry)).label("lng"),
        )
    ).all()
    existing_by_code = {
        row[0].code.lower(): (row[0], row[1], row[2]) for row in existing_rows
    }

    csv_code_keys = {spec.code.lower() for spec in seed_rows}
    final_dhis2_owners: dict[str, str] = {
        facility.dhis2_org_unit_id: facility.code
        for code_key, (facility, _, _) in existing_by_code.items()
        if code_key not in csv_code_keys and facility.dhis2_org_unit_id is not None
    }
    for spec in seed_rows:
        if spec.dhis2_org_unit_id is not None:
            conflicting_code = final_dhis2_owners.get(spec.dhis2_org_unit_id)
            if conflicting_code is not None:
                raise ValueError(
                    f"Facility '{spec.code}': dhis2_org_unit_id '{spec.dhis2_org_unit_id}' "
                    f"already belongs to facility '{conflicting_code}'."
                )
            final_dhis2_owners[spec.dhis2_org_unit_id] = spec.code

    # Clear changing DHIS2 IDs first so in-batch swaps never hit the unique index.
    cleared_dhis2_codes: set[str] = set()
    for spec in seed_rows:
        code_key = spec.code.lower()
        existing_entry = existing_by_code.get(code_key)
        if existing_entry is None:
            continue
        facility = existing_entry[0]
        if (
            facility.dhis2_org_unit_id is not None
            and facility.dhis2_org_unit_id != spec.dhis2_org_unit_id
        ):
            facility.dhis2_org_unit_id = None
            cleared_dhis2_codes.add(code_key)
    if cleared_dhis2_codes:
        db.flush()

    summary = {"created": 0, "updated": 0, "unchanged": 0}
    for spec in seed_rows:
        code_key = spec.code.lower()
        location_value = (
            WKTElement(f"POINT({spec.lng} {spec.lat})", srid=4326)
            if spec.lat is not None and spec.lng is not None
            else None
        )
        existing_entry = existing_by_code.get(code_key)
        if existing_entry is None:
            db.add(
                Facility(
                    code=spec.code,
                    name=spec.name,
                    facility_type=spec.facility_type,
                    ward=spec.ward,
                    dhis2_org_unit_id=spec.dhis2_org_unit_id,
                    location=location_value,
                    is_pilot=spec.is_pilot,
                    is_active=True,
                )
            )
            summary["created"] += 1
            continue

        facility, existing_lat, existing_lng = existing_entry
        changed = code_key in cleared_dhis2_codes
        if facility.code != spec.code:
            facility.code = spec.code
            changed = True
        if facility.name != spec.name:
            facility.name = spec.name
            changed = True
        if facility.facility_type != spec.facility_type:
            facility.facility_type = spec.facility_type
            changed = True
        if facility.ward != spec.ward:
            facility.ward = spec.ward
            changed = True
        if facility.dhis2_org_unit_id != spec.dhis2_org_unit_id:
            facility.dhis2_org_unit_id = spec.dhis2_org_unit_id
            changed = True
        if facility.is_pilot != spec.is_pilot:
            facility.is_pilot = spec.is_pilot
            changed = True
        if not _coords_match(existing_lat, existing_lng, spec.lat, spec.lng):
            facility.location = location_value
            changed = True

        if changed:
            summary["updated"] += 1
        else:
            summary["unchanged"] += 1

    db.flush()
    return summary


def main(argv: list[str] | None = None) -> int:
    _ensure_backend_on_sys_path()
    from app.core.db import SessionLocal

    parser = argparse.ArgumentParser(
        description="Idempotently seed Mbeya facilities from a CSV into PostgreSQL/PostGIS."
    )
    parser.add_argument(
        "--csv",
        dest="csv_path",
        type=Path,
        default=None,
        help=(
            "Path to facilities CSV "
            "(defaults to fixtures/facilities/mbeya_facilities_synthetic.csv)."
        ),
    )
    args = parser.parse_args(argv)

    try:
        with SessionLocal() as db:
            try:
                summary = seed_facilities(db, csv_path=args.csv_path)
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise ValueError(
                    "Database uniqueness or constraint violation while seeding facilities."
                ) from exc
            except Exception:
                db.rollback()
                raise
        print(
            f"Facilities seeded: created={summary['created']} "
            f"updated={summary['updated']} unchanged={summary['unchanged']}"
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
