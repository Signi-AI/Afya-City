# Mbeya City Facility Registry Fixtures

> **Synthetic Placeholder Notice:** `mbeya_facilities_synthetic.csv` contains **100% synthetic placeholder rows** created to unblock Week 2 development (`BE-W2-4`) and serve as the exact CSV schema template for Mbeya City data collection. It is not the official Mbeya City Council master facility list.

> **Privacy Rule:** Never include staff credentials, personal phone numbers, or patient data in facility CSV files.

## Required CSV Format

- **Encoding:** UTF-8 (no BOM)
- **Line endings:** LF (`\n`)
- **Delimiter:** Comma (`,`), exact header names in the order shown below
- **Pilot scope:** 19 public health facilities total, with exactly **6 pilot facilities** (`is_pilot=true`: 2 `hospital`, 4 `health_centre`)

| Column | Required | Type / Format | Rules & Example |
|---|---|---|---|
| `code` | Yes | String (max 50 chars) | Unique facility code (`SYN-MBY-001` in synthetic fixture; official facility code in real data) |
| `name` | Yes | String (max 200 chars) | Official facility name (`Mbeya Zonal Referral Hospital`) |
| `facility_type` | Yes | Enum string | Must be one of: `hospital`, `health_centre`, `dispensary` |
| `ward` | Yes | String (max 100 chars) | Mbeya City ward name (`Forest`, `Igawilo`) |
| `lat` | Yes | Decimal degrees (WGS-84) | Latitude; negative south of equator for Mbeya (`-8.9094`) |
| `lng` | Yes | Decimal degrees (WGS-84) | Longitude; positive east of prime meridian for Mbeya (`33.4608`) |
| `is_pilot` | Yes | Boolean string | Strictly lowercase `true` or `false` (`true` for the 6 pilot facilities) |
| `dhis2_org_unit_id` | No | String (max 64 chars) | Unique DHIS2 `organisationUnit` ID if known; leave blank when unknown (`SYN_OU_001` in synthetic fixture) |

## Replacing With Official Data

1. Collect Mbeya City's 19 public health facilities using the exact 8-column header from `mbeya_facilities_synthetic.csv`.
2. Verify there are no duplicate `code` or non-blank `dhis2_org_unit_id` values, valid WGS-84 coordinates, and exactly 6 rows marked `is_pilot=true`.
3. Once approved, run the idempotent `backend/scripts/seed_facilities.py` seeder (`BE-W2-4`) against the approved CSV to load or update PostgreSQL/PostGIS `facilities`.
4. Do not overwrite or remove `mbeya_facilities_synthetic.csv` while automated tests depend on it.
