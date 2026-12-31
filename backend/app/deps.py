"""여러 API가 같이 쓰는 의존성: DB 세션, 현재 시각, 로그인과 권한 확인"""

from datetime import datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import COOKIE, hash_token
from .models import (
    Equipment,
    EquipmentMember,
    Issue,
    Item,
    LoginSession,
    Photo,
    Unit,
    User,
    WorkLog,
)

OWNER, EDITOR = "owner", "editor"
NOT_FOUND = "삭제되었거나 볼 수 없는 항목입니다. 화면을 새로 고치세요."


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


def owner_only(user: CurrentUser) -> User:
    if user.role != OWNER:
        raise HTTPException(403, "관리자만 할 수 있습니다.")
    return user


class Access:
    """로그인한 사람이 볼 수 있는 설비. 설비와 그 안의 데이터는 모두 여기를 거쳐 찾는다.

    볼 수 없는 것은 없는 것과 똑같이 404로 답한다. edit을 주지 않으면 GET이 아닌 요청은
    편집 권한이 필요하다.
    """

    def __init__(self, request: Request, user: CurrentUser, db: Db):
        self.db, self.user = db, user
        self.edit = request.method != "GET"

    def roles(self) -> dict[str, str]:
        """볼 수 있는 설비 id -> 권한"""
        if self.user.role == OWNER:
            return dict.fromkeys(self.db.scalars(select(Equipment.id)), OWNER)
        mine = select(EquipmentMember.equipment_id, EquipmentMember.role).where(
            EquipmentMember.user_id == self.user.id
        )
        return {eq_id: role for eq_id, role in self.db.execute(mine)}

    def check(self, eq_id: str, edit: bool | None = None) -> None:
        if self.user.role == OWNER:
            return
        member = self.db.get(EquipmentMember, (eq_id, self.user.id))
        if member is None:
            raise HTTPException(404, NOT_FOUND)
        if (self.edit if edit is None else edit) and member.role != EDITOR:
            raise HTTPException(403, "보기 권한만 있어서 바꿀 수 없습니다.")

    def _find(self, model, key: str):
        row = self.db.get(model, key)
        if row is None:
            raise HTTPException(404, NOT_FOUND)
        return row

    def equipment(self, key: str, edit: bool | None = None) -> Equipment:
        row = self._find(Equipment, key)
        self.check(row.id, edit)
        return row

    def unit(self, key: str, edit: bool | None = None) -> Unit:
        row = self._find(Unit, key)
        self.check(row.equipment_id, edit)
        return row

    def item(self, key: str) -> Item:
        row = self._find(Item, key)
        self.check(row.equipment_id or self._find(Unit, row.unit_id).equipment_id)
        return row

    def issue(self, key: str) -> Issue:
        row = self._find(Issue, key)
        self.check(row.unit.equipment_id)
        return row

    def photo(self, key: str) -> Photo:
        row = self._find(Photo, key)
        self.issue(row.issue_id)
        return row

    def log(self, key: str) -> WorkLog:
        row = self._find(WorkLog, key)
        self.check(row.equipment_id)
        return row

    def units(self, keys: list[str]) -> None:
        """여러 호기를 한 번에 바꿀 수 있는지. 이미 삭제된 호기는 무시한다."""
        eq_ids = select(Unit.equipment_id).where(Unit.id.in_(keys)).distinct()
        for eq_id in self.db.scalars(eq_ids).all():
            self.check(eq_id)


Allowed = Annotated[Access, Depends(Access)]
