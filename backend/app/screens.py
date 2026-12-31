"""화면 공유. 영상은 브라우저끼리 WebRTC로 주고받고, 서버는 연결 정보(SDP)만 전달한다.

보는 쪽이 offer를 올리면 공유하는 쪽이 주기적으로 가져가 answer를 올린다. DB에는 남기지 않는다.
"""

import json
import logging
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, StringConstraints

from .auth import COOKIE, hash_token
from .config import Settings
from .deps import Allowed, CurrentUser, Db, Now, current_user
from .models import EquipmentMember, new_id

log = logging.getLogger("uvicorn.error")
router = APIRouter(dependencies=[Depends(current_user)])

MAX_VIEWERS = 5  # 보는 사람마다 영상을 따로 보내므로 공유하는 PC의 업로드가 늘어난다.
SHARE_WINDOW = 20  # 공유하는 쪽은 2초마다 신호를 보낸다.
VIEWER_WINDOW = 90  # 뒤에 가려진 탭은 1분에 한 번만 신호를 보낼 수 있다.
ENDED = "화면 공유가 끝났습니다."

Sdp = Annotated[str, StringConstraints(min_length=1, max_length=64_000)]


@dataclass
class Viewer:
    user_id: str
    nickname: str
    offer: str
    seen: float
    answer: str | None = None
    id: str = field(default_factory=new_id)


@dataclass
class Share:
    session: str
    user_id: str
    nickname: str
    equipment_id: str
    started_at: datetime
    seen: float
    viewers: dict[str, Viewer] = field(default_factory=dict)
    id: str = field(default_factory=new_id)


class Screens:
    """지금 열려 있는 공유. 서버 프로세스 하나를 기준으로 메모리에 둔다."""

    def __init__(self):
        self._shares: dict[str, Share] = {}
        self.lock = threading.RLock()

    def _prune(self) -> None:
        now = time.monotonic()
        self._shares = {k: s for k, s in self._shares.items() if now - s.seen < SHARE_WINDOW}
        for s in self._shares.values():
            s.viewers = {k: v for k, v in s.viewers.items() if now - v.seen < VIEWER_WINDOW}

    def all(self) -> list[Share]:
        with self.lock:
            self._prune()
            return list(self._shares.values())

    def get(self, share_id: str) -> Share:
        with self.lock:
            self._prune()
            share = self._shares.get(share_id)
        if share is None:
            raise HTTPException(404, ENDED)
        return share

    def start(self, share: Share) -> None:
        with self.lock:
            # 새로고침한 뒤 다시 공유하면 앞의 공유가 목록에 남지 않게 바꾼다.
            self._shares = {k: s for k, s in self._shares.items() if s.session != share.session}
            self._shares[share.id] = share

    def stop(self, share_id: str) -> None:
        with self.lock:
            self._shares.pop(share_id, None)


class IceServers:
    """연결 경로를 찾는 서버 목록. Cloudflare 키가 있으면 직접 연결이 안 될 때 쓸 중계도 넣는다."""

    STUN = [{"urls": ["stun:stun.cloudflare.com:3478"]}]
    TTL = 12 * 3600
    REUSE = 3600

    def __init__(self, settings: Settings):
        self.key, self.token = settings.turn_key_id.strip(), settings.turn_key_api_token.strip()
        self._cached: list[dict] = []
        self._until = 0.0
        self._lock = threading.Lock()

    def _request(self) -> list[dict]:
        request = urllib.request.Request(
            f"https://rtc.live.cloudflare.com/v1/turn/keys/{self.key}/credentials/generate-ice-servers",
            data=json.dumps({"ttl": self.TTL}).encode(),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "checkboard",
            },
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)["iceServers"]

    def get(self) -> dict:
        if not (self.key and self.token):
            return {"ice_servers": self.STUN, "relay": False}
        with self._lock:
            now = time.monotonic()
            if now >= self._until:
                try:
                    self._cached = self._request()
                    self._until = now + self.REUSE
                except (OSError, ValueError, KeyError, TypeError) as e:
                    # 중계 없이도 직접 연결은 될 수 있으므로 계속한다. 1분 뒤 다시 시도한다.
                    log.warning("Cloudflare TURN 인증 정보를 받지 못했습니다: %s", e)
                    self._cached, self._until = [], now + 60
            if not self._cached:
                return {"ice_servers": self.STUN, "relay": False}
            return {"ice_servers": self._cached, "relay": True}


def screens(request: Request) -> Screens:
    return request.app.state.screens


Board = Annotated[Screens, Depends(screens)]


def session_of(request: Request) -> str:
    return hash_token(request.cookies[COOKIE])


def my_share(share_id: str, request: Request, board: Board, allowed: Allowed) -> Share:
    """공유를 시작한 그 기기만 쓸 수 있다."""
    share = board.get(share_id)
    if share.session != session_of(request):
        raise HTTPException(404, ENDED)
    allowed.equipment(share.equipment_id)
    return share


def visible_share(share_id: str, board: Board, allowed: Allowed) -> Share:
    share = board.get(share_id)
    allowed.equipment(share.equipment_id, edit=False)
    return share


Mine = Annotated[Share, Depends(my_share)]
Visible = Annotated[Share, Depends(visible_share)]


def my_viewer(viewer_id: str, share: Visible, user: CurrentUser) -> Viewer:
    viewer = share.viewers.get(viewer_id)
    if viewer is None or viewer.user_id != user.id:
        raise HTTPException(404, ENDED)
    return viewer


@router.get("/screens")
def list_screens(request: Request, board: Board, allowed: Allowed):
    roles = allowed.roles()
    return [
        {
            "id": s.id,
            "equipment_id": s.equipment_id,
            "nickname": s.nickname,
            "started_at": s.started_at,
            "mine": s.session == session_of(request),
        }
        for s in board.all()
        if s.equipment_id in roles
    ]


@router.get("/screens/ice")
def ice(request: Request):
    return request.app.state.ice.get()


@router.post("/equipments/{eq_id}/screens", status_code=201)
def start(
    eq_id: str, request: Request, user: CurrentUser, allowed: Allowed, board: Board, now: Now
):
    allowed.equipment(eq_id)
    share = Share(session_of(request), user.id, user.nickname, eq_id, now, time.monotonic())
    board.start(share)
    return {"id": share.id}


@router.post("/screens/{share_id}/signal")
def signal(share: Mine, board: Board, allowed: Allowed, db: Db):
    """공유 중이라고 알리고 보는 사람을 받는다. 목록에서 빠진 사람의 연결은 공유하는 쪽이 끊는다."""
    owner_id = allowed.equipment(share.equipment_id).owner_id
    with board.lock:
        share.seen = time.monotonic()
        viewers = list(share.viewers.values())
    # 보는 도중에 초대가 취소된 사람을 뺀다.
    for v in viewers:
        member = db.get(EquipmentMember, (share.equipment_id, v.user_id))
        if v.user_id != owner_id and member is None:
            with board.lock:
                share.viewers.pop(v.id, None)
    return [
        {"id": v.id, "nickname": v.nickname, "offer": None if v.answer else v.offer}
        for v in viewers
        if v.id in share.viewers
    ]


@router.delete("/screens/{share_id}", status_code=204)
def stop(share: Mine, board: Board):
    board.stop(share.id)


class SdpBody(BaseModel):
    sdp: Sdp


@router.post("/screens/{share_id}/viewers", status_code=201)
def watch(body: SdpBody, share: Visible, user: CurrentUser, board: Board):
    viewer = Viewer(user.id, user.nickname, body.sdp, time.monotonic())
    with board.lock:
        if len(share.viewers) >= MAX_VIEWERS:
            raise HTTPException(409, f"한 화면은 {MAX_VIEWERS}명까지 같이 볼 수 있습니다.")
        share.viewers[viewer.id] = viewer
    return {"id": viewer.id}


@router.put("/screens/{share_id}/viewers/{viewer_id}", status_code=204)
def answer(viewer_id: str, body: SdpBody, share: Mine):
    viewer = share.viewers.get(viewer_id)
    if viewer is None:
        raise HTTPException(404, "보는 사람이 나갔습니다.")
    viewer.answer = body.sdp


@router.get("/screens/{share_id}/viewers/{viewer_id}")
def viewer_status(viewer: Annotated[Viewer, Depends(my_viewer)]):
    viewer.seen = time.monotonic()
    return {"answer": viewer.answer}


@router.delete("/screens/{share_id}/viewers/{viewer_id}", status_code=204)
def leave(share: Visible, viewer: Annotated[Viewer, Depends(my_viewer)], board: Board):
    with board.lock:
        share.viewers.pop(viewer.id, None)
