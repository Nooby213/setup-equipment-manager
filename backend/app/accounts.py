"""로그인, 가입, 초대와 권한"""

import secrets
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, StringConstraints
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import COOKIE, hash_token, set_password, verify_password
from .deps import OWNER, CurrentUser, Db, Now, board_access, current_user, owner_only
from .models import LoginSession, User

Username = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_.\-]{3,30}$")
]
Nickname = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
Role = Literal["editor", "viewer"]

public = APIRouter()
account = APIRouter(dependencies=[Depends(current_user)])
# 가입 시도 전체를 하나로 세기 위한 이름. 아이디 규칙에 맞지 않아 실제 아이디와 겹치지 않는다.
SIGNUP = "*signup*"


def by_username(db: Session, username: str) -> User | None:
    return db.scalar(select(User).where(func.lower(User.username) == username.strip().lower()))


def check_free(db: Session, name: str, message: str, self_id: str | None = None) -> None:
    """아이디나 닉네임으로 초대하므로, 둘을 통틀어 같은 이름이 두 사람을 가리키면 안 된다."""
    same = or_(func.lower(User.username) == name.lower(), func.lower(User.nickname) == name.lower())
    if any(u.id != self_id for u in db.scalars(select(User).where(same))):
        raise HTTPException(409, message)


def user_view(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "nickname": user.nickname,
        "role": user.role,
    }


def start_session(
    request: Request, response: Response, db: Session, user: User, now: datetime
) -> dict:
    settings = request.app.state.settings
    token = secrets.token_urlsafe(32)
    life = timedelta(days=settings.session_days)
    db.execute(delete(LoginSession).where(LoginSession.expires_at < now))
    db.add(LoginSession(token_hash=hash_token(token), user_id=user.id, expires_at=now + life))
    db.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(life.total_seconds()),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    return user_view(user)


class Login(BaseModel):
    username: str
    password: str


@public.post("/login")
def login(body: Login, request: Request, response: Response, db: Db, now: Now):
    username = body.username.strip()[:50].lower()
    throttle = request.app.state.throttle
    if throttle.blocked(username):
        raise HTTPException(429, "여러 번 틀려서 잠시 막혔습니다. 5분 뒤에 다시 시도하세요.")
    user = by_username(db, username)
    if not verify_password(body.password, user.password_hash if user else None):
        throttle.fail(username)
        raise HTTPException(403, "아이디나 비밀번호가 맞지 않습니다.")
    throttle.reset(username)
    return start_session(request, response, db, user, now)


class Signup(BaseModel):
    username: Username
    nickname: Nickname
    password: str


@public.post("/signup", status_code=201)
def signup(body: Signup, request: Request, response: Response, db: Db, now: Now):
    """가입만으로는 아무 데이터도 볼 수 없다. 관리자가 초대해야 권한이 생긴다."""
    if not request.app.state.settings.allow_signup:
        raise HTTPException(403, "지금은 새로 가입할 수 없습니다. 관리자에게 문의하세요.")
    throttle = request.app.state.signup_throttle
    if throttle.blocked(SIGNUP):
        raise HTTPException(429, "가입 요청이 너무 많습니다. 잠시 뒤 다시 시도하세요.")
    throttle.fail(SIGNUP)
    check_free(db, body.username, "이미 쓰고 있는 아이디입니다.")
    check_free(db, body.nickname, "이미 쓰고 있는 이름입니다. 다르게 적어 주세요.")
    try:
        user = set_password(db, body.username, body.password)
        user.nickname = body.nickname
        return start_session(request, response, db, user, now)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except IntegrityError as e:
        raise HTTPException(409, "이미 쓰고 있는 아이디나 이름입니다.") from e


@account.get("/me")
def me(user: CurrentUser):
    return user_view(user)


class Profile(BaseModel):
    nickname: Nickname


@account.patch("/me")
def change_nickname(body: Profile, user: CurrentUser, db: Db):
    check_free(db, body.nickname, "이미 쓰고 있는 이름입니다. 다르게 적어 주세요.", user.id)
    user.nickname = body.nickname
    db.commit()
    return user_view(user)


@account.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Db):
    db.execute(
        delete(LoginSession).where(LoginSession.token_hash == hash_token(request.cookies[COOKIE]))
    )
    db.commit()
    response.delete_cookie(COOKIE)


class PasswordChange(BaseModel):
    current: str
    new: str


@account.put("/password", status_code=204)
def change_password(body: PasswordChange, request: Request, user: CurrentUser, db: Db, now: Now):
    if not verify_password(body.current, user.password_hash):
        raise HTTPException(403, "현재 비밀번호가 맞지 않습니다.")
    try:
        set_password(db, user.username, body.new)  # 모든 기기에서 로그아웃된다
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    life = timedelta(days=request.app.state.settings.session_days)
    token_hash = hash_token(request.cookies[COOKIE])
    db.expire_all()
    db.add(LoginSession(token_hash=token_hash, user_id=user.id, expires_at=now + life))
    db.commit()


# ───────── 초대 ─────────


@account.get("/members", dependencies=[Depends(board_access)])
def list_members(db: Db):
    users = db.scalars(select(User).where(User.role.is_not(None)).order_by(User.nickname))
    return [user_view(u) for u in sorted(users, key=lambda u: u.role != OWNER)]


class Invite(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    role: Role = "editor"


@account.post("/members", status_code=201, dependencies=[Depends(owner_only)])
def invite(body: Invite, db: Db):
    """아이디나 닉네임이 정확히 같은 사람을 초대한다."""
    name = body.name.lower()
    user = by_username(db, name) or db.scalar(select(User).where(func.lower(User.nickname) == name))
    if user is None:
        raise HTTPException(404, "그 아이디나 이름으로 가입한 사람이 없습니다.")
    if user.role is not None:
        raise HTTPException(409, "이미 함께 보고 있는 사람입니다.")
    user.role = body.role
    db.commit()
    return user_view(user)


def find_member(db: Session, user_id: str) -> User:
    user = db.get(User, user_id)
    if user is None or user.role is None:
        raise HTTPException(404, "함께 보는 사람이 아닙니다.")
    if user.role == OWNER:
        raise HTTPException(400, "관리자의 권한은 바꿀 수 없습니다.")
    return user


class RoleBody(BaseModel):
    role: Role


@account.patch("/members/{user_id}", dependencies=[Depends(owner_only)])
def change_role(user_id: str, body: RoleBody, db: Db):
    user = find_member(db, user_id)
    user.role = body.role
    db.commit()
    return user_view(user)


@account.delete("/members/{user_id}", status_code=204, dependencies=[Depends(owner_only)])
def remove_member(user_id: str, db: Db):
    find_member(db, user_id).role = None
    db.commit()
