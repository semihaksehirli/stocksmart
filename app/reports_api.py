"""Saved reports. Everyone signed in can read and create them; only owners can delete."""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app import reports
from app.db import get_db
from app.deps import current_user, owner_only
from app.models import Report, User

router = APIRouter(prefix="/saved-reports", tags=["Reports"])


class ReportIn(BaseModel):
    title: Optional[str] = Field(default=None, max_length=120)
    body: Optional[str] = Field(default=None, max_length=20000, description="Leave empty to generate a live snapshot")


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    kind: str
    created_by: str
    created_role: str
    via: str
    note: Optional[str]
    created_at: datetime


class ReportFull(ReportOut):
    body: str


@router.get("", response_model=list[ReportOut])
def list_saved(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return reports.list_reports(db)


@router.post("", response_model=ReportFull, status_code=status.HTTP_201_CREATED)
def create_saved(body: ReportIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return reports.create_report(db, user, body.title, body.body)


@router.get("/{report_id}", response_model=ReportFull)
def get_saved(report_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    return r


@router.get("/{report_id}/download")
def download_saved(report_id: int, format: str = Query("pdf", pattern="^(pdf|csv)$"),
                   db: Session = Depends(get_db), _: User = Depends(current_user)):
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    stem = reports._file_stem(r)
    if format == "csv":
        data, media = reports.report_csv(r).encode("utf-8-sig"), "text/csv"
    else:
        data, media = reports.report_pdf(r), "application/pdf"
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{stem}.{format}"'})


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved(report_id: int, db: Session = Depends(get_db), _: User = Depends(owner_only)):
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    db.delete(r)
    db.commit()
