"""여러 API가 같이 쓰는 의존성: DB 세션, 현재 시각, 로그인과 권한 확인"""

from datetime import datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .auth import COOKIE, hash_token
from .models import LoginSession, User

OWNER, EDITOR, VIEWER = "owner", "editor", "viewer"


def get_db(request: Request):
    with Session(request.app.state.engine) as db:
        yield db


Db = Annotated[Session, Depends(get_db)]


def now_local(request: Request) -> datetime:
    return datetime.now(request.app.state.tz).replace(tzinfo=None)


Now = Annotated[datetime, Depends(now_local)]


def current_user(request: Request, db: Db, now: Now) -> User:
    token = request.cookies.get(COOKIE)
    session = db.get(LoginSession, hash_token(token)) if token else None
    if session is None or session.expires_at < now:
        raise HTTPException(401, "로그인이 필요합니다.")
    return db.get(User, session.user_id)


CurrentUser = Annotated[User, Depends(current_user)]


def board_access(request: Request, user: CurrentUser) -> User:
    if user.role is None:
        raise HTTPException(403, "아직 초대받지 않았습니다.")
    if request.method != "GET" and user.role not in (OWNER, EDITOR):
        raise HTTPException(403, "보기 권한만 있어서 바꿀 수 없습니다.")
    return user


def owner_only(user: CurrentUser) -> User:
    if user.role != OWNER:
        raise HTTPException(403, "관리자만 할 수 있습니다.")
    return user
