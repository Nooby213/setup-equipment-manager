"""로그인, 가입, 내 계정과 관리자의 계정 관리"""

import secrets
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, StringConstraints
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import COOKIE, hash_token, set_password, verify_password
from .deps import ADMIN, CurrentUser, Db, Now, admin_only, current_user
from .models import Equipment, LoginSession, User

Username = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_.\-]{3,30}$")
]
Nickname = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]

public = APIRouter()
account = APIRouter(dependencies=[Depends(current_user)])
admin = APIRouter(prefix="/users", dependencies=[Depends(admin_only)])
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
    """가입하면 자기 설비를 만들 수 있다. 다른 사람의 설비는 초대받아야 보인다."""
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
    request.app.state.presence.leave(hash_token(request.cookies[COOKIE]))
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


# ───────── 계정 관리 (관리자) ─────────
# 관리자도 남의 설비 내용은 볼 수 없다. 여기서는 설비 개수만 알려 준다.


@admin.get("")
def list_users(db: Db):
    owned = select(Equipment.owner_id, func.count().label("n")).group_by(Equipment.owner_id)
    counts = {user_id: n for user_id, n in db.execute(owned)}
    users = sorted(db.scalars(select(User)), key=lambda u: (u.role != ADMIN, u.nickname))
    return [{**user_view(u), "equipments": counts.get(u.id, 0)} for u in users]


def find_user(db: Session, user_id: str) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "없는 계정입니다.")
    if user.role == ADMIN:
        raise HTTPException(400, "관리자 계정입니다. 관리자를 먼저 해제하세요.")
    return user


class NewPassword(BaseModel):
    password: str


@admin.put("/{user_id}/password", status_code=204)
def reset_password(user_id: str, body: NewPassword, db: Db):
    """비밀번호를 잊은 사람에게 임시 비밀번호를 정해 준다. 모든 기기에서 로그아웃된다."""
    try:
        set_password(db, find_user(db, user_id).username, body.password)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    db.commit()


class AdminBody(BaseModel):
    admin: bool


@admin.put("/{user_id}/admin", status_code=204)
def set_admin(user_id: str, body: AdminBody, me: CurrentUser, db: Db):
    """관리자로 지정하거나 해제한다. 관리자가 한 명도 남지 않는 일이 없게 자신은 해제할 수 없다."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "없는 계정입니다.")
    if user.id == me.id:
        raise HTTPException(400, "내 관리자 권한은 다른 관리자만 바꿀 수 있습니다.")
    user.role = ADMIN if body.admin else None
    db.commit()


@admin.delete("/{user_id}", status_code=204)
def delete_user(user_id: str, db: Db):
    # 이 사람이 만든 설비와 그 기록도 외래 키로 함께 삭제된다. 화면에서 먼저 알려 준다.
    db.execute(delete(User).where(User.id == find_user(db, user_id).id))
    db.commit()
