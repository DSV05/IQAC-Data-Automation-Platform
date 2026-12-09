"""
Database Inserter — generic ID-based upsert engine.
=====================================================
Every exported/template file carries a hidden "Record ID" column (see
excel_validator.py's RECORD_ID_FIELD). On upload:

  - Row has a Record ID that matches an existing row -> only the fields
    that actually changed are written (an untouched cell stays untouched).
  - Row has no Record ID, or the ID doesn't match anything -> inserted as
    a brand-new row.

This works identically for every entity type — there is no per-entity
"natural key" guessing anymore. A data operator can download the current
data, add new rows at the bottom, edit any existing row's cells, leave
everything else exactly as it was, and upload the same file back.
"""
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.utils.column_maps import get_natural_keys
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.master import (
    HigherStudyRepository, AwardRepository, EnergyRepository, EventRepository, FacultyRepository,
    MoURepository, PatentRepository, PlacementRepository, ProjectRepository, ResearchRepository,
    SDGRepository, StudentRepository, WasteRepository, WaterRepository,
    ConsultancyRepository,
)

# entity_type -> RepositoryClass. Matching on upload is always by Record ID
# (see below) — this map is just how we find the right repo per entity.
_REPO_MAP: dict[str, type] = {
    "higher_studies": HigherStudyRepository,
    "faculty": FacultyRepository,
    "students": StudentRepository,
    "research": ResearchRepository,
    "patents": PatentRepository,
    "placements": PlacementRepository,
    "funded_projects": ProjectRepository,
    "consultancy": ConsultancyRepository,
    "mous": MoURepository,
    "events": EventRepository,
    "energy": EnergyRepository,
    "water": WaterRepository,
    "waste": WasteRepository,
    "awards": AwardRepository,
    "sdg_activities": SDGRepository,
}

# entity_type -> fields required to be present for a NEW insert to succeed
# without violating a DB NOT NULL constraint. NOT used for matching — only
# to skip a single row cleanly instead of crashing the whole batch on a
# foreign-key violation.
_INSERT_REQUIRES: dict[str, list[str]] = {
    "faculty": ["department_id"],
    "students": ["department_id"],
    "research": ["department_id"],
    "patents": ["department_id"],
    "placements": ["department_id"],
    "funded_projects": ["department_id"],
    "consultancy": ["department_id"],
    # mous, events, energy, water, waste, awards, sdg_activities: no
    # required FK — safe to insert with whatever the row provides.
}


async def insert_rows(
    db: AsyncSession,
    entity_type: str,
    valid_rows: list[dict],
    mode: str = "insert",  # kept for API compatibility; matching is always by Record ID now
    upload_job_id: uuid.UUID | None = None,
    preview_rows: list[dict] | None = None,
    actor: object | None = None,  # the uploading User, for audit logging
) -> tuple[int, int, int]:
    inserted = 0
    updated = 0
    skipped = 0

    repo_cls = _REPO_MAP.get(entity_type)
    if repo_cls is None:
        # Entity not yet wired up for upload at all (e.g. consultancy,
        # higher_studies, funded_projects) — nothing to do.
        return 0, 0, 0

    repo = repo_cls(db, actor=actor, source="upload", upload_job_id=upload_job_id)
    required_for_insert = _INSERT_REQUIRES.get(entity_type, [])

    def preview(row_number, action, detail):
        if preview_rows is not None and len(preview_rows) < 200:
            preview_rows.append({"row": row_number, "action": action, "detail": detail})

    for row in valid_rows:
        # Relationship display values and validator metadata must never reach
        # SQLAlchemy's model constructor/update calls.
        row_number = row.pop("_row_number", None)
        row.pop("department", None)
        custom_values = row.pop("_custom_fields", None)
        record_id_raw = row.pop("_record_id", None)
        record_id: uuid.UUID | None = None
        if record_id_raw:
            try:
                record_id = uuid.UUID(str(record_id_raw))
            except (ValueError, AttributeError):
                record_id = None  # malformed/stray value — treat as a new row, don't error out

        existing = await db.get(repo.model, record_id) if record_id else None

        if mode == "update" and not record_id_raw and get_natural_keys(entity_type):
            keys = get_natural_keys(entity_type)
            stmt = select(repo.model).where(repo.model.academic_year == row["academic_year"])
            for key in keys:
                stmt = stmt.where(getattr(repo.model, key) == row.get(key))
            existing = (await db.execute(stmt)).scalar_one_or_none()
        if existing is not None and existing.academic_year != row["academic_year"]:
            preview(row_number, "Skip", "Record belongs to another year")
            skipped += 1
            continue
        if existing is not None:
            # Only write fields that actually changed, so untouched cells
            # never overwrite good data with a stale re-upload.
            changed = {
                k: v for k, v in row.items()
                if k != "academic_year" and getattr(existing, k, object()) != v
            }
            if custom_values:
                merged_custom = {**(existing.custom_fields or {}), **custom_values}
                if merged_custom != (existing.custom_fields or {}):
                    changed["custom_fields"] = merged_custom
            if changed:
                await repo.update(existing, **changed)
                preview(row_number, "Update", ", ".join(changed))
                updated += 1
            else:
                preview(row_number, "Skip", "No field changes")
                skipped += 1
            continue

        # New row (no Record ID, or the ID didn't match anything we have —
        # e.g. someone copy-pasted a row from a different year's export).
        if mode == "update":
            preview(row_number, "Skip", "No matching record")
            skipped += 1
            continue
        if any(not row.get(f) for f in required_for_insert):
            preview(row_number, "Skip", "Missing a required relationship")
            # Would violate a NOT NULL constraint — skip this one row only,
            # rest of the batch proceeds normally.
            skipped += 1
            continue
        if custom_values:
            row["custom_fields"] = custom_values
        try:
            async with db.begin_nested():
                await repo.create(**row)
            preview(row_number, "Insert", "New record")
            inserted += 1
        except IntegrityError:
            preview(row_number, "Skip", "Conflicts with an existing record or database constraint")
            skipped += 1

    return inserted, updated, skipped
