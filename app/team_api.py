"""Employee management for owners: create logins, choose what each employee may do, turn accounts off."""
import json
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import auth
from app.db import get_db
from app.deps import owner_only
from app.models import ACCESS_DEFAULTS, ACCESS_LABELS, Role, User

router = APIRouter(prefix="/team", tags=["Team"], dependencies=[Depends(owner_only)])

USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,49}$")


def _clean_access(value: Optional[dict]) -> Optional[dict]:
    if value is None:
        return None
    unknown = set(value) - set(ACCESS_LABELS)
    if unknown:
        raise ValueError("Unknown access setting: " + ", ".join(sorted(unknown)))
    return {k: bool(v) for k, v in value.items()}


class MemberOut(BaseModel):
    id: int
    username: str
    role: str
    active: bool
    access: dict[str, bool]


class MemberIn(BaseModel):
    username: str
    password: str = Field(min_length=8, max_length=200)
    access: Optional[dict[str, bool]] = None

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        v = v.strip().lower()
        if not USERNAME.match(v):
            raise ValueError("Use 3-50 letters, numbers, dots, dashes or underscores.")
        return v

    @field_validator("access")
    @classmethod
    def _access(cls, v):
        return _clean_access(v)


class MemberPatch(BaseModel):
    active: Optional[bool] = None
    access: Optional[dict[str, bool]] = None

    @field_validator("access")
    @classmethod
    def _access(cls, v):
        return _clean_access(v)


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=8, max_length=200)


def _employee(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such person.")
    if user.role == Role.OWNER.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Owner accounts can't be changed here.")
    return user


def _store_access(user: User, access: Optional[dict]) -> None:
    merged = {**ACCESS_DEFAULTS, **user.access, **(access or {})}
    user.permissions = json.dumps({k: merged[k] for k in ACCESS_LABELS})


@router.get("", response_model=list[MemberOut])
def list_team(db: Session = Depends(get_db)):
    users = db.scalars(select(User).order_by(User.username)).all()
    return sorted(users, key=lambda u: (u.role != Role.OWNER.value, u.username))


@router.post("", response_model=MemberOut, status_code=201)
def add_employee(body: MemberIn, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That username is already taken.")
    user = auth.create_user(db, body.username, body.password, Role.EMPLOYEE)
    _store_access(user, body.access)
    db.commit()
    db.refresh(user)
    return user


@router.patch("/{user_id}", response_model=MemberOut)
def update_employee(user_id: int, body: MemberPatch, db: Session = Depends(get_db)):
    user = _employee(db, user_id)
    if body.active is not None:
        user.active = body.active
    if body.access is not None:
        _store_access(user, body.access)
    db.commit()
    db.refresh(user)
    return user


@router.post("/{user_id}/password", status_code=204)
def reset_password(user_id: int, body: PasswordReset, db: Session = Depends(get_db)):
    user = _employee(db, user_id)
    user.password_hash = auth.hash_password(body.new_password)
    db.commit()


@router.delete("/{user_id}", status_code=204)
def delete_employee(user_id: int, db: Session = Depends(get_db)):
    user = _employee(db, user_id)
    db.delete(user)
    db.commit()
