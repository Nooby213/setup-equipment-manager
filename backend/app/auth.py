import hashlib
import hmac
import os
import secrets
import threading
import time

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .models import LoginSession, User

COOKIE = "checkboard_session"
MIN_PASSWORD = 10
_N, _R, _P = 2**15, 8, 1
# scrypt는 한 번에 32MB를 쓴다. 로그인 요청이 몰려도 메모리가 부족해지지 않게 한다.
_hashing = threading.Semaphore(2)


def _scrypt(password: str, salt: bytes) -> bytes:
    with _hashing:
        return hashlib.scrypt(
            password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=64 * 1024 * 1024, dklen=32
        )


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return f"{salt.hex()}${_scrypt(password, salt).hex()}"


_DUMMY = hash_password(secrets.token_hex())


def verify_password(password: str, stored: str | None) -> bool:
    # 없는 계정도 같은 시간이 걸리게 해서 계정 존재 여부가 드러나지 않게 한다.
    salt, digest = (stored or _DUMMY).split("$")
    ok = hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), bytes.fromhex(digest))
    return ok and stored is not None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def set_password(db: Session, username: str, password: str) -> User:
    """비밀번호를 바꾼다. 없는 아이디면 권한 없는 계정을 새로 만든다."""
    username = username.strip()
    if not username:
        raise ValueError("아이디를 입력하세요.")
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다.")
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        user = User(username=username, nickname=username)
        db.add(user)
    else:
        db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    user.password_hash = hash_password(password)
    db.flush()
    return user


class LoginThrottle:
    """아이디별 로그인 실패 제한. 서버 프로세스 하나를 기준으로 메모리에 둔다."""

    def __init__(self, limit: int = 10, window: float = 300):
        self.limit, self.window = limit, window
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def blocked(self, username: str) -> bool:
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._fails.get(username, []) if now - t < self.window]
            return len(recent) >= self.limit

    def fail(self, username: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._fails = {
                k: kept
                for k, v in self._fails.items()
                if (kept := [t for t in v if now - t < self.window])
            }
            self._fails.setdefault(username, []).append(now)

    def reset(self, username: str) -> None:
        with self._lock:
            self._fails.pop(username, None)
