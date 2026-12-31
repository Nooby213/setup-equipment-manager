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
    with engine.connect() as conn:
        # SQLite는 테이블을 새로 만들어 바꾸는데, 외래 키가 켜져 있으면 옛 테이블을 지울 때
        # 딸린 데이터까지 지워진다. 트랜잭션 안에서는 바뀌지 않으므로 시작하기 전에 끈다.
        sqlite = engine.dialect.name == "sqlite"
        if sqlite:
            conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
            conn.commit()
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
        conn.commit()
        if sqlite:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            conn.commit()
