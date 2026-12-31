from contextlib import asynccontextmanager
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from . import accounts, api, members, screens
from .auth import LoginThrottle, set_password
from .config import Settings
from .db import make_engine, migrate
from .deps import ADMIN
from .models import User

MAX_BODY = 30 * 1024 * 1024
CSP = (
    "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not settings.database_url:
            settings.data_dir.mkdir(parents=True, exist_ok=True)
        engine = make_engine(settings.db_url)
        migrate(engine)
        with Session(engine) as db, db.begin():
            has_admin = db.scalar(select(func.count(User.id)).where(User.role == ADMIN))
            if settings.admin_username and not has_admin:
                set_password(db, settings.admin_username, settings.admin_password).role = ADMIN
        app.state.engine = engine
        yield
        engine.dispose()

    app = FastAPI(title="CheckBoard", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.openapi_url = None
    app.state.settings = settings
    app.state.tz = ZoneInfo(settings.timezone)
    app.state.throttle = LoginThrottle()
    app.state.presence = members.Presence()
    app.state.screens = screens.Screens()
    app.state.ice = screens.IceServers(settings)
    app.state.signup_throttle = LoginThrottle(limit=20, window=3600)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # 업로드 본문은 로그인 확인보다 먼저 읽히므로 크기를 여기서 제한한다.
        length = request.headers.get("content-length")
        if "transfer-encoding" in request.headers and length is None:
            return JSONResponse({"detail": "Content-Length가 필요합니다."}, 411)
        if length and (not length.isdigit() or int(length) > MAX_BODY):
            return JSONResponse({"detail": "파일이 너무 큽니다."}, 413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = CSP
        if settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(StaleDataError)
    def stale(request: Request, exc: StaleDataError):
        return JSONResponse({"detail": api.CONFLICT}, 412)

    @app.exception_handler(IntegrityError)
    def collided(request: Request, exc: IntegrityError):
        # 예: 하위 항목을 추가하는 순간 다른 사람이 상위 항목을 삭제한 경우
        message = "다른 사람의 변경과 겹쳤습니다. 화면을 새로 고친 뒤 다시 시도하세요."
        return JSONResponse({"detail": message}, 409)

    app.include_router(accounts.public, prefix="/api")
    app.include_router(accounts.account, prefix="/api")
    app.include_router(accounts.admin, prefix="/api")
    app.include_router(members.router, prefix="/api")
    app.include_router(screens.router, prefix="/api")
    app.include_router(api.router, prefix="/api")

    @app.get("/healthz")
    def health():
        # DB를 건드리지 않는다. 상태 확인 때문에 Neon이 계속 깨어 있으면 무료 사용량이 줄어든다.
        return {"ok": True}

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unknown_api(path: str):
        return JSONResponse({"detail": "없는 주소입니다."}, 404)

    dist = settings.frontend_dist.resolve()

    @app.get("/{path:path}")
    def frontend(path: str):
        file = (dist / path).resolve()
        if path and file.is_relative_to(dist) and file.is_file():
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else None
            return FileResponse(file, headers={"Cache-Control": cache or "no-cache"})
        if not (dist / "index.html").is_file():
            return JSONResponse({"detail": "프런트엔드를 먼저 빌드하세요."}, 404)
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app
