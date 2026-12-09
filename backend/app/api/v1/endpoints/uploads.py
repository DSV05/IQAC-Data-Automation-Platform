"""
Upload Module Endpoints
=======================
POST /api/v1/uploads/              — upload an Excel file
GET  /api/v1/uploads/              — list upload jobs
GET  /api/v1/uploads/{id}          — get job details + errors
GET  /api/v1/uploads/{id}/report   — download Excel error report
GET  /api/v1/uploads/templates/{entity} — download blank template
"""
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import select
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import CurrentUser
from app.core.permissions import has_permission, require_permission
from app.db.session import get_db
from app.models.user import User
from app.repositories.upload import UploadRepository
from app.services.upload import UploadService

router = APIRouter()


def get_upload_service(db: AsyncSession = Depends(get_db)) -> UploadService:
    return UploadService(db)


# ── Upload a file ─────────────────────────────────────────────────────────────

@router.post("/preview")
async def preview_upload(file: UploadFile = File(...), entity_type: str = Form(...),
                         academic_year: str = Form(...), mode: str = Form("insert"),
                         current_user: User = Depends(require_permission("uploads:create")),
                         service: UploadService = Depends(get_upload_service)):
    return await service.preview(file, entity_type, academic_year, current_user, mode)


@router.post("", status_code=201)
async def upload_file(
    file: UploadFile = File(...),
    entity_type: str = Form(...),
    academic_year: str = Form(...),
    mode: str = Form("insert"),
    current_user: User = Depends(require_permission("uploads:create")),
    service: UploadService = Depends(get_upload_service),
):
    """
    Upload an Excel or CSV file for a given entity type and academic year.
    Returns validation results immediately — no background tasks needed for
    files under 50MB.

    mode="insert" (default): creates new records; existing matches are
    updated with whatever the file provides (unchanged prior behavior).
    mode="update": only the entity's natural key (e.g. enrollment_no) is
    required — every other column becomes optional, so a file containing
    just the key plus a couple of fields (e.g. CGPA) validates and updates
    only those fields on the matching existing record. Rows with no match
    are skipped rather than inserted incomplete.
    """
    return await service.process_upload(
        file=file,
        entity_type=entity_type,
        academic_year=academic_year,
        current_user=current_user,
        mode=mode,
    )


# ── List jobs ─────────────────────────────────────────────────────────────────

@router.get("")
async def list_upload_jobs(
    page: int = 1,
    size: int = 20,
    entity_type: Optional[str] = None,
    status: Optional[str] = None,
    current_user: User = Depends(require_permission("uploads:create")),
    service: UploadService = Depends(get_upload_service),
):
    return await service.list_jobs(page=page, size=size,
                                   entity_type=entity_type, status_filter=status,
                                   owner=None if has_permission(current_user, "uploads:manage") else current_user.id)


# ── Clear jobs (bulk) ─────────────────────────────────────────────────────────
# NOTE: registered before "/{job_id}" so "clear" isn't parsed as a job id.

@router.delete("/clear")
async def clear_upload_jobs(
    status: Optional[str] = Query(
        None,
        description="Comma-separated statuses to clear (e.g. 'failed,processing'). Omit to clear all.",
    ),
    current_user: User = Depends(require_permission("uploads:manage")),
    service: UploadService = Depends(get_upload_service),
):
    statuses = [s.strip() for s in status.split(",")] if status else None
    deleted = await service.clear_jobs(statuses)
    return {"deleted": deleted}


# ── Delete a single job ───────────────────────────────────────────────────────

@router.delete("/{job_id}", status_code=204)
async def delete_upload_job(
    job_id: uuid.UUID,
    current_user: User = Depends(require_permission("uploads:manage")),
    service: UploadService = Depends(get_upload_service),
):
    await service.delete_job(job_id)


# ── Get job details ───────────────────────────────────────────────────────────

@router.get("/{job_id}")
async def get_upload_job(
    job_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    repo = UploadRepository(db)
    job = await repo.get_with_uploader(job_id)
    if not job or (not has_permission(current_user, "uploads:manage") and job.uploaded_by != current_user.id):
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Upload job not found")

    return {
        "id": str(job.id),
        "entity_type": job.entity_type.value,
        "academic_year": job.academic_year,
        "original_filename": job.original_filename,
        "file_size_bytes": job.file_size_bytes,
        "status": job.status.value,
        "total_rows": job.total_rows,
        "inserted_rows": job.inserted_rows,
        "updated_rows": job.updated_rows,
        "error_rows": job.error_rows,
        "skipped_rows": job.skipped_rows,
        "column_mapping": job.column_mapping,
        "validation_errors": job.validation_errors or [],
        "error_message": job.error_message,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "uploaded_by": job.uploader.full_name if job.uploader else None,
    }


# ── Download error report ─────────────────────────────────────────────────────

@router.get("/{job_id}/report")
async def download_error_report(
    job_id: uuid.UUID,
    current_user: CurrentUser,
    service: UploadService = Depends(get_upload_service),
):
    report_bytes, filename = await service.get_error_report(job_id, owner=None if has_permission(current_user, "uploads:manage") else current_user.id)
    return Response(
        content=report_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Download template / current data (unified) ────────────────────────────────

@router.get("/templates/{entity_type}")
async def download_template(
    entity_type: str,
    current_user: CurrentUser,
    request: Request,
    academic_year: Optional[str] = Query(
        None,
        description="If given, the file is pre-filled with all existing records "
                    "for that year (plus a hidden Record ID column) so it can be "
                    "edited and re-uploaded as an update. Omit for a blank template.",
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Download an Excel file for a given entity — either a blank template, or
    (when `academic_year` is given) the current data for that year, ready to
    edit and upload straight back.

    Every row carries a "Record ID" in column A. On re-upload: a row whose
    Record ID matches an existing record updates only the cells that
    actually changed; a row with no Record ID (or one that matches nothing)
    is inserted as a brand-new record. Nothing else is touched.

    Accepts optional query params of the form `label_<db_field>=Custom Label`
    (e.g. `?label_impact_factor=IF`) to override the header text shown for
    that column — used by the Master Data "Edit Template" admin feature.
    Only the displayed header changes; the underlying db_field/order is
    untouched, so uploads still map correctly regardless of label overrides.
    """
    import enum
    import io
    from datetime import date, datetime

    import xlsxwriter
    from fastapi import HTTPException

    from app.utils.column_maps import get_column_specs
    from app.utils.db_inserter import _REPO_MAP
    from app.models.user import Department
    from app.models.custom_column import CustomColumnDef

    specs = get_column_specs(entity_type)
    if not specs:
        raise HTTPException(status_code=404, detail=f"No template for entity: {entity_type}")

    # Admin-added extra columns (Master Data → Edit Template → "+ Add Column")
    # are appended after the entity's normal fields. They have no matching
    # DB attribute, so they're always written blank — new columns exist so
    # operators can start filling data that isn't tracked yet.
    custom_columns = (
        (await db.execute(
            select(CustomColumnDef)
            .where(CustomColumnDef.entity_type == entity_type)
            .order_by(CustomColumnDef.created_at)
        )).scalars().all()
    )

    label_overrides = {
        key[len("label_"):]: value
        for key, value in request.query_params.items()
        if key.startswith("label_") and value
    }

    from app.models.custom_column import TemplateHeaders
    headers = await db.get(TemplateHeaders, entity_type)
    if headers:
        label_overrides.update(headers.labels)

    def to_cell_value(v):
        if v is None:
            return ""
        if isinstance(v, enum.Enum):
            return v.value
        if isinstance(v, bool):
            return "Yes" if v else "No"
        if isinstance(v, (date, datetime)):
            return v.strftime("%d/%m/%Y")
        return v

    existing_rows: list = []
    if academic_year:
        repo_cls = _REPO_MAP.get(entity_type)
        if repo_cls is not None:
            repo = repo_cls(db, actor=current_user)
            existing_rows, _ = await repo.list(
                page=1, size=100_000,
                filters=[repo.model.academic_year == academic_year],
            )

    department_labels: dict[uuid.UUID, str] = {}
    if existing_rows:
        department_ids = {item.department_id for item in existing_rows if getattr(item, "department_id", None)}
        if department_ids:
            department_labels = {
                department.id: department.code
                for department in (await db.execute(select(Department).where(Department.id.in_(department_ids)))).scalars()
            }

    output = io.BytesIO()
    wb = xlsxwriter.Workbook(output, {"in_memory": True})
    ws = wb.add_worksheet(entity_type.title()[:31])

    header_fmt = wb.add_format({
        "bold": True, "bg_color": "#003087", "font_color": "white",
        "border": 1, "align": "center",
    })
    required_fmt = wb.add_format({
        "bold": True, "bg_color": "#FFF9C4", "border": 1, "align": "center",
    })
    id_header_fmt = wb.add_format({
        "bold": True, "bg_color": "#6B7280", "font_color": "white",
        "border": 1, "align": "center",
    })
    id_cell_fmt = wb.add_format({"font_color": "#9CA3AF", "border": 1, "align": "left"})
    data_cell_fmt = wb.add_format({"border": 1})
    note_fmt = wb.add_format({"italic": True, "font_color": "#666666"})
    sample_fmt = wb.add_format({"italic": True, "font_color": "#999999", "border": 1})

    # Column A is always the Record ID — the anchor that makes re-upload an
    # update instead of a duplicate insert. Data columns start at column B.
    ws.write(0, 0, "Record ID", id_header_fmt)
    ws.set_column(0, 0, 38)
    for col_idx, spec in enumerate(specs, start=1):
        label = label_overrides.get(spec.db_field, spec.db_field.replace("_", " ").title())
        if spec.required:
            label += " *"
        fmt = required_fmt if spec.required else header_fmt
        ws.write(0, col_idx, label, fmt)
        ws.set_column(col_idx, col_idx, 20)

    custom_col_start = len(specs) + 1
    for offset, custom_col in enumerate(custom_columns):
        col_idx = custom_col_start + offset
        label = label_overrides.get(custom_col.field_key, custom_col.label)
        ws.write(0, col_idx, label, header_fmt)
        ws.set_column(col_idx, col_idx, 20)

    if existing_rows:
        for r, item in enumerate(existing_rows, start=1):
            ws.write(r, 0, str(item.id), id_cell_fmt)
            for col_idx, spec in enumerate(specs, start=1):
                if spec.db_field == "department":
                    value = department_labels.get(getattr(item, "department_id", None), "")
                else:
                    value = getattr(item, spec.db_field, None)
                ws.write(r, col_idx, to_cell_value(value), data_cell_fmt)
            # Custom columns read from each record's custom_fields JSONB —
            # filled in only after a prior upload has written a value back;
            # blank until then.
            record_custom = getattr(item, "custom_fields", None) or {}
            for offset, custom_col in enumerate(custom_columns):
                ws.write(r, custom_col_start + offset, to_cell_value(record_custom.get(custom_col.field_key)), data_cell_fmt)
        note_row = len(existing_rows) + 2
        relationship_note = ""
        if entity_type in {"faculty", "students", "research", "patents", "placements", "funded_projects", "consultancy"}:
            relationship_note = " New rows must include a valid Department name or code."
        ws.write(note_row, 0,
                 f"↑ {len(existing_rows)} existing record(s) for {academic_year}. "
                 f"Edit any cell above to update that record. Add new rows below "
                 f"(leave Record ID blank) to insert new records. Don't edit "
                 f"Record ID on existing rows.{relationship_note}",
                 note_fmt)
    else:
        # No data yet (or blank-template request) — same friendly hints as before.
        ws.write(1, 0, "* Required fields (highlighted in yellow)", note_fmt)
        ws.write(2, 0, "Leave Record ID blank for new rows — it's filled in automatically "
                       "when you download this file again after uploading.", note_fmt)
        if entity_type in {"faculty", "students", "research", "patents", "placements", "funded_projects", "consultancy"}:
            relation_note = "New rows require a valid Department name or code."
            ws.write(3, 0, relation_note, note_fmt)
        hints = {
            "department": "CSE / Computer Science and Engineering",
            "level": "ug / pg / diploma",
            "duration_years": "4",
            "employee_id": "EMP001", "full_name": "Dr. Rajesh Kumar",
            "gender": "male / female / other",
            "designation": "professor / assistant_professor",
            "qualification": "phd / mtech / mba",
            "employment_type": "permanent / contract / visiting",
            "experience_teaching": "12.5",
            "enrollment_no": "201900001", "current_year": "3",
            "year_of_admission": "2021",
            "category": "general / obc / sc / st",
            "publication_year": "2024", "indexing": "scopus / wos / ugc_care",
            "package_lpa": "6.5",
        }
        for col_idx, spec in enumerate(specs, start=1):
            hint = hints.get(spec.db_field, "")
            if hint:
                ws.write(4, col_idx, f"e.g. {hint}", sample_fmt)

    wb.close()

    filename = f"{entity_type}_{academic_year}.xlsx" if academic_year else f"template_{entity_type}.xlsx"
    return Response(
        content=output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
