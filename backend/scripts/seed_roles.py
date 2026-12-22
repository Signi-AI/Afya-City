import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _ensure_backend_on_sys_path() -> None:
    backend_dir_str = str(BACKEND_DIR)
    if backend_dir_str not in sys.path:
        sys.path.insert(0, backend_dir_str)


@dataclass(frozen=True)
class CanonicalRoleSpec:
    key: str
    name: str
    description: str
    requires_totp: bool
    is_facility_scoped: bool


CANONICAL_ROLES: tuple[CanonicalRoleSpec, ...] = (
    CanonicalRoleSpec(
        key="lab_tech",
        name="Lab Technician",
        description="Upload weekly reports, view and fix own facility flagged rows.",
        requires_totp=False,
        is_facility_scoped=True,
    ),
    CanonicalRoleSpec(
        key="lab_supervisor",
        name="Lab Supervisor",
        description=(
            "Edit flagged rows (logged), approve or reject batches for own and backup facilities."
        ),
        requires_totp=False,
        is_facility_scoped=True,
    ),
    CanonicalRoleSpec(
        key="facility_manager",
        name="Facility Manager",
        description="View own facility dashboard and weekly reporting status.",
        requires_totp=False,
        is_facility_scoped=True,
    ),
    CanonicalRoleSpec(
        key="cmoh",
        name="City Medical Officer of Health",
        description=(
            "View city dashboard, review alerts, classify and record actions, "
            "dispatch notifications."
        ),
        requires_totp=True,
        is_facility_scoped=False,
    ),
    CanonicalRoleSpec(
        key="city_health_staff",
        name="City Health Staff",
        description="View city dashboard and monthly review reports.",
        requires_totp=False,
        is_facility_scoped=False,
    ),
    CanonicalRoleSpec(
        key="clinician",
        name="Clinician",
        description="Receive and view approved alerts and prescribing guidance.",
        requires_totp=False,
        is_facility_scoped=False,
    ),
    CanonicalRoleSpec(
        key="admin",
        name="System Administrator",
        description="Create and manage accounts, facilities, backup approvers, and settings.",
        requires_totp=True,
        is_facility_scoped=False,
    ),
    CanonicalRoleSpec(
        key="evaluator",
        name="Pilot Evaluator",
        description=(
            "Read-only access to pilot KPI metrics, accuracy evaluations, and audit/AI logs."
        ),
        requires_totp=False,
        is_facility_scoped=False,
    ),
)


def seed_roles(db: Session) -> dict[str, int]:
    _ensure_backend_on_sys_path()
    from app.models.auth import Role

    existing_roles = {role.key: role for role in db.scalars(select(Role)).all()}
    summary = {"created": 0, "updated": 0, "unchanged": 0}

    for spec in CANONICAL_ROLES:
        existing = existing_roles.get(spec.key)
        if existing is None:
            db.add(
                Role(
                    key=spec.key,
                    name=spec.name,
                    description=spec.description,
                    requires_totp=spec.requires_totp,
                    is_facility_scoped=spec.is_facility_scoped,
                )
            )
            summary["created"] += 1
            continue

        changed = False
        if existing.name != spec.name:
            existing.name = spec.name
            changed = True
        if existing.description != spec.description:
            existing.description = spec.description
            changed = True
        if existing.requires_totp != spec.requires_totp:
            existing.requires_totp = spec.requires_totp
            changed = True
        if existing.is_facility_scoped != spec.is_facility_scoped:
            existing.is_facility_scoped = spec.is_facility_scoped
            changed = True

        if changed:
            summary["updated"] += 1
        else:
            summary["unchanged"] += 1

    db.flush()
    return summary


def main() -> int:
    _ensure_backend_on_sys_path()
    from app.core.db import SessionLocal

    with SessionLocal() as db:
        summary = seed_roles(db)
        db.commit()
    print(
        f"Roles seeded: created={summary['created']} "
        f"updated={summary['updated']} unchanged={summary['unchanged']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
