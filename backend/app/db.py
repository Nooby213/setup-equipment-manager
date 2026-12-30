from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event


def make_engine(url: str) -> Engine:
    # Neon은 쉬는 동안 연결을 끊으므로 쓰기 전에 확인한다. 준비된 문(prepared statement)은
    # Neon의 연결 풀러(-pooler 주소)에서 문제가 될 수 있어 끈다.
    args = {} if url.startswith("sqlite") else {"prepare_threshold": None}
    engine = create_engine(url, pool_pre_ping=True, connect_args=args)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _pragmas(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")

    return engine


def migrate(engine: Engine) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
