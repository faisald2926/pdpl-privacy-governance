"""Background job status (progress UI) and the job list."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.core.dependencies import SessionDep
from app.core.errors import not_found
from app.core.jobs import Job, JobStatus
from app.core.pagination import Page, PageQuery, paginate
from app.core.security.deps import CurrentUserDep, require
from app.core.security.principal import CurrentUser
from app.platform.schemas import JobOut

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("")
def list_jobs(
    _: Annotated[CurrentUser, Depends(require("jobs.read"))],
    session: SessionDep,
    page: PageQuery,
    kind: str | None = None,
    status: JobStatus | None = None,
) -> Page[JobOut]:
    stmt = select(Job).order_by(Job.created_at.desc(), Job.id)
    if kind:
        stmt = stmt.where(Job.kind == kind)
    if status:
        stmt = stmt.where(Job.status == status)
    return paginate(session, stmt, page, JobOut.of)


@router.get("/{job_id}")
def get_job(job_id: uuid.UUID, _: CurrentUserDep, session: SessionDep) -> JobOut:
    job = session.get(Job, job_id)
    if job is None:
        raise not_found("job")
    return JobOut.of(job)
