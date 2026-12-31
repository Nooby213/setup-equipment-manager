"""설비별 초대, 함께 보는 사람, 접속 표시와 초대 알림"""

import threading
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, aliased

from .accounts import by_username
from .auth import COOKIE, hash_token
from .deps import OWNER, Allowed, CurrentUser, Db, Now, current_user, owner_only
from .models import Equipment, EquipmentMember, User

Role = Literal["editor", "viewer"]

router = APIRouter(dependencies=[Depends(current_user)])


class Presence:
    """누가 어느 설비 화면을 보고 있는지. 서버 프로세스 하나를 기준으로 메모리에 둔다."""

    def __init__(self, window: float = 15):
        self.window = window
        # 로그인(기기)별 마지막 신호: (사용자, 설비, 호기, 시각)
        self._seen: dict[str, tuple[str, str, str, float]] = {}
        self._lock = threading.Lock()

    def mark(self, session: str, user_id: str, eq_id: str, unit_id: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._seen = {k: v for k, v in self._seen.items() if now - v[3] < self.window}
            self._seen[session] = (user_id, eq_id, unit_id, now)

    def leave(self, session: str) -> None:
        with self._lock:
            self._seen.pop(session, None)

    def viewing(self, eq_id: str) -> dict[str, list[str]]:
        """지금 보고 있는 사용자 -> 보고 있는 호기 id"""
        now = time.monotonic()
        result: dict[str, list[str]] = {}
        with self._lock:
            for user_id, eq, unit_id, at in self._seen.values():
                if eq == eq_id and now - at < self.window:
                    result.setdefault(user_id, []).append(unit_id)
        return result


def member_list(db: Session, eq_id: str, viewing: dict[str, list[str]]) -> list[dict]:
    owners = [(u, OWNER) for u in db.scalars(select(User).where(User.role == OWNER))]
    invited = db.execute(
        select(User, EquipmentMember.role)
        .join(EquipmentMember, EquipmentMember.user_id == User.id)
        .where(EquipmentMember.equipment_id == eq_id, User.role.is_distinct_from(OWNER))
    ).all()
    rows = sorted(owners, key=lambda r: r[0].nickname) + sorted(
        invited, key=lambda r: r[0].nickname
    )
    return [
        {
            "id": user.id,
            "username": user.username,
            "nickname": user.nickname,
            "role": role,
            "online": user.id in viewing,
            "unit_ids": viewing.get(user.id, []),
        }
        for user, role in rows
    ]


class Here(BaseModel):
    unit_id: Annotated[str, StringConstraints(max_length=36)]


@router.post("/equipments/{eq_id}/presence")
def presence(eq_id: str, body: Here, request: Request, user: CurrentUser, allowed: Allowed, db: Db):
    """내가 보고 있다고 알리고 함께 보는 사람을 받는다. 보기 권한으로도 쓴다."""
    allowed.equipment(eq_id, edit=False)
    board: Presence = request.app.state.presence
    board.mark(hash_token(request.cookies[COOKIE]), user.id, eq_id, body.unit_id)
    return member_list(db, eq_id, board.viewing(eq_id))


@router.get("/equipments/{eq_id}/members")
def list_members(eq_id: str, request: Request, allowed: Allowed, db: Db):
    allowed.equipment(eq_id)
    return member_list(db, eq_id, request.app.state.presence.viewing(eq_id))


class Invite(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    role: Role = "editor"


@router.post("/equipments/{eq_id}/members", status_code=201, dependencies=[Depends(owner_only)])
def invite(eq_id: str, body: Invite, me: CurrentUser, allowed: Allowed, db: Db, now: Now):
    """아이디나 닉네임이 정확히 같은 사람을 이 설비에 초대한다."""
    allowed.equipment(eq_id)
    name = body.name.lower()
    user = by_username(db, name) or db.scalar(select(User).where(func.lower(User.nickname) == name))
    if user is None:
        raise HTTPException(404, "그 아이디나 이름으로 가입한 사람이 없습니다.")
    if user.role == OWNER or db.get(EquipmentMember, (eq_id, user.id)):
        raise HTTPException(409, "이미 함께 보고 있는 사람입니다.")
    db.add(
        EquipmentMember(
            equipment_id=eq_id, user_id=user.id, role=body.role, invited_by=me.id, created_at=now
        )
    )
    db.commit()
    return {"id": user.id, "nickname": user.nickname, "role": body.role}


def find_member(db: Session, eq_id: str, user_id: str) -> EquipmentMember:
    member = db.get(EquipmentMember, (eq_id, user_id))
    if member is None:
        raise HTTPException(404, "함께 보는 사람이 아닙니다.")
    return member


class RoleBody(BaseModel):
    role: Role


@router.patch(
    "/equipments/{eq_id}/members/{user_id}", status_code=204, dependencies=[Depends(owner_only)]
)
def change_role(eq_id: str, user_id: str, body: RoleBody, db: Db):
    find_member(db, eq_id, user_id).role = body.role
    db.commit()


@router.delete(
    "/equipments/{eq_id}/members/{user_id}", status_code=204, dependencies=[Depends(owner_only)]
)
def remove_member(eq_id: str, user_id: str, db: Db):
    db.delete(find_member(db, eq_id, user_id))
    db.commit()


# ───────── 알림 ─────────
# 지금은 초대만 알린다. 멤버에서 빠지면 그 초대 알림도 같이 사라진다.


@router.get("/notifications")
def list_notifications(user: CurrentUser, db: Db):
    inviter = aliased(User)
    rows = db.execute(
        select(EquipmentMember, Equipment.name, inviter.nickname)
        .join(Equipment, Equipment.id == EquipmentMember.equipment_id)
        .outerjoin(inviter, inviter.id == EquipmentMember.invited_by)
        .where(EquipmentMember.user_id == user.id)
        .order_by(EquipmentMember.created_at.desc())
    )
    return [
        {
            "equipment_id": m.equipment_id,
            "equipment_name": name,
            "invited_by": by,
            "role": m.role,
            "created_at": m.created_at,
            "seen": m.seen,
        }
        for m, name, by in rows
    ]


class Seen(BaseModel):
    """화면에 보여 준 알림만 읽음으로 바꾼다. 그사이 새로 온 알림은 남는다."""

    equipment_ids: list[str]


@router.post("/notifications/seen", status_code=204)
def mark_seen(body: Seen, user: CurrentUser, db: Db):
    db.execute(
        update(EquipmentMember)
        .where(
            EquipmentMember.user_id == user.id,
            EquipmentMember.equipment_id.in_(body.equipment_ids),
        )
        .values(seen=True)
    )
    db.commit()
