"""CSV / Excel data ingestion."""

from __future__ import annotations

import json
import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, UploadFile, status
from sqlalchemy import select

from app.api.deps import DB, CurrentTenant, ManagerTenant, client_ip
from app.core.config import get_settings
from app.core.errors import DomainError, NotFound
from app.models import DataQualityIssue, ImportJob
from app.pipelines.ingestion import importer
from app.pipelines.ingestion.mapping import SCHEMAS
from app.pipelines.validation.files import validate_and_read
from app.schemas.core import DataQualityIssueOut, ImportJobDetail, ImportJobOut, ImportKind, ImportPreviewOut

router = APIRouter(prefix="/imports", tags=["data ingestion"])
CHUNK = 1024 * 1024


async def _read_limited(file: UploadFile) -> bytes:
    limit = get_settings().max_upload_mb * 1024 * 1024
    buf = bytearray()
    while chunk := await file.read(CHUNK):
        buf.extend(chunk)
        if len(buf) > limit:
            raise DomainError(f"File exceeds the {get_settings().max_upload_mb} MB limit", code="file_too_large", status_code=413)
    return bytes(buf)


def _mapping(raw: str | None) -> dict[str, str] | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DomainError("column_mapping must be a JSON object") from exc
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
        raise DomainError("column_mapping must map field names to column names")
    return data


@router.get("/templates", summary="Expected fields (and accepted header synonyms) per import type")
def templates() -> dict:
    return {
        kind: [{"field": s.name, "required": s.required, "synonyms": list(s.synonyms)} for s in specs] for kind, specs in SCHEMAS.items()
    }


@router.post("/preview", response_model=ImportPreviewOut, summary="Validate a file and preview mapping + data-quality issues (no writes)")
async def preview(
    db: DB,
    tenant: ManagerTenant,
    kind: Annotated[ImportKind, Form()],
    file: Annotated[UploadFile, File()],
    column_mapping: Annotated[str | None, Form()] = None,
) -> ImportPreviewOut:
    s = get_settings()
    vf = validate_and_read(
        file.filename or "upload", await _read_limited(file), max_bytes=s.max_upload_mb * 1024 * 1024, max_rows=s.max_import_rows
    )
    return ImportPreviewOut(**importer.preview(db, tenant, kind, vf.frame, _mapping(column_mapping)))


@router.post("/upload", response_model=ImportJobOut, status_code=status.HTTP_201_CREATED)
async def upload(
    db: DB,
    tenant: ManagerTenant,
    request: Request,
    kind: Annotated[ImportKind, Form()],
    file: Annotated[UploadFile, File()],
    column_mapping: Annotated[str | None, Form()] = None,
    apply_corrections: Annotated[bool, Form()] = False,
) -> ImportJobOut:
    s = get_settings()
    vf = validate_and_read(
        file.filename or "upload", await _read_limited(file), max_bytes=s.max_upload_mb * 1024 * 1024, max_rows=s.max_import_rows
    )
    job = importer.run_import(
        db,
        tenant,
        kind=kind,
        filename=vf.filename,
        sha256=vf.sha256,
        raw=vf.frame,
        mapping_override=_mapping(column_mapping),
        apply_corrections=apply_corrections,
        ip=client_ip(request),
    )
    return ImportJobOut.model_validate(job)


@router.get("", response_model=list[ImportJobOut])
def list_jobs(db: DB, tenant: CurrentTenant, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[ImportJobOut]:
    rows = db.scalars(
        select(ImportJob).where(ImportJob.business_id == tenant.business_id).order_by(ImportJob.created_at.desc()).limit(limit)
    )
    return [ImportJobOut.model_validate(j) for j in rows]


@router.get("/{job_id}", response_model=ImportJobDetail)
def get_job(job_id: uuid.UUID, db: DB, tenant: CurrentTenant) -> ImportJobDetail:
    job = db.get(ImportJob, job_id)
    if not job or job.business_id != tenant.business_id:
        raise NotFound("Import not found")
    issues = db.scalars(
        select(DataQualityIssue).where(DataQualityIssue.import_job_id == job_id).order_by(DataQualityIssue.row_number).limit(1000)
    )
    return ImportJobDetail(**ImportJobOut.model_validate(job).model_dump(), issues=[DataQualityIssueOut.model_validate(i) for i in issues])
