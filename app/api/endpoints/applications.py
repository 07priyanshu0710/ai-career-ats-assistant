from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.application_entry import ApplicationEntry
from app.models.resume import Resume
from app.models.user import User
from app.schemas.application import ApplicationCreate, ApplicationResponse, ApplicationUpdate

router = APIRouter()


async def _get_owned_application(app_id: int, user_id: int, db: AsyncSession) -> ApplicationEntry:
    entry = await db.get(ApplicationEntry, app_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    if entry.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only access your own applications.",
        )
    return entry


@router.get("", response_model=List[ApplicationResponse])
async def list_applications(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ApplicationEntry)
        .where(ApplicationEntry.user_id == current_user.id)
        .order_by(ApplicationEntry.updated_at.desc(), ApplicationEntry.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all()


@router.post("", response_model=ApplicationResponse, status_code=status.HTTP_201_CREATED)
async def create_application(
    payload: ApplicationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if payload.resume_id is not None:
        resume = await db.get(Resume, payload.resume_id)
        if resume is None or resume.user_id != current_user.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")

    company = payload.company.strip()
    role_title = payload.role_title.strip()
    if not company or not role_title:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="'company' and 'role_title' cannot be blank.",
        )

    entry = ApplicationEntry(
        user_id=current_user.id,
        resume_id=payload.resume_id,
        company=company,
        role_title=role_title,
        status=payload.status,
        job_url=payload.job_url.strip() if payload.job_url else None,
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


@router.patch("/{app_id}", response_model=ApplicationResponse)
async def update_application(
    app_id: int,
    payload: ApplicationUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    entry = await _get_owned_application(app_id, current_user.id, db)
    updates = payload.model_dump(exclude_unset=True)
    for required_field in ("company", "role_title", "status"):
        if required_field in updates:
            val = updates[required_field]
            if val is None or (isinstance(val, str) and not val.strip()):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"'{required_field}' cannot be null or blank.",
                )
    if "resume_id" in updates and updates["resume_id"] is not None:
        resume = await db.get(Resume, updates["resume_id"])
        if resume is None or resume.user_id != current_user.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
    for field, value in updates.items():
        setattr(entry, field, value.strip() if isinstance(value, str) else value)
    await db.commit()
    await db.refresh(entry)
    return entry


@router.delete("/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_application(
    app_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    entry = await _get_owned_application(app_id, current_user.id, db)
    await db.delete(entry)
    await db.commit()
    return None
