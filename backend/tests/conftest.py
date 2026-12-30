import os
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import deps
from app.config import Settings
from app.db import make_engine
from app.main import create_app


class Clock:
    now = datetime(2026, 12, 28, 10, 0)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def database_url():
    """TEST_DATABASE_URL을 주면 PostgreSQL로도 같은 테스트를 돌린다. 그 DB의 내용은 지워진다."""
    url = os.environ.get("TEST_DATABASE_URL", "")
    if url:
        engine = make_engine(Settings(_env_file=None, database_url=url).db_url)
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
        engine.dispose()
    return url


@pytest.fixture
def anon(tmp_path, clock, database_url):
    app = create_app(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "data",
            database_url=database_url,
            frontend_dist=tmp_path / "dist",
            admin_username="tester",
            admin_password="correct-horse",
            cookie_secure=False,
        )
    )
    app.dependency_overrides[deps.now_local] = lambda: clock.now
    with TestClient(app) as client:
        yield client


@pytest.fixture
def client(anon):
    r = anon.post("/api/login", json={"username": "tester", "password": "correct-horse"})
    assert r.status_code == 200
    return anon


class Helper:
    def __init__(self, client):
        self.c = client

    def equipment(self, name="설비A"):
        return self.c.post("/api/equipments", json={"name": name}).json()["id"]

    def add(self, type_, id_, names, parent=None):
        r = self.c.post(
            "/api/items",
            json={"owner": {"type": type_, "id": id_}, "parent_id": parent, "names": names},
        )
        assert r.status_code == 201, r.text
        return r.json()

    def units(self, eq, numbers, source=None):
        source = source or {"type": "template", "id": eq}
        r = self.c.post(f"/api/equipments/{eq}/units", json={"numbers": numbers, "source": source})
        assert r.status_code == 201, r.text
        return r.json()["ids"]

    def unit(self, id_):
        return self.c.get(f"/api/units/{id_}").json()

    def item(self, unit_id, path):
        nodes = self.unit(unit_id)["items"]
        for name in path.split("/"):
            node = next(n for n in nodes if n["name"] == name)
            nodes = node["children"]
        return node

    def state(self, unit_id, path, state="Done"):
        r = self.c.put(f"/api/items/{self.item(unit_id, path)['id']}/state", json={"state": state})
        assert r.status_code == 200, r.text
        return r.json()

    def report(self, day="2026-12-28"):
        return self.c.get(f"/api/reports/{day}").json()["text"]


@pytest.fixture
def h(client):
    return Helper(client)


@pytest.fixture
def eq(h):
    """로봇, 프린터(얼라인, REWIND) 템플릿이 있는 설비."""
    eq = h.equipment()
    t = h.add("template", eq, "로봇, 프린터")
    h.add("template", eq, "얼라인, REWIND", t["items"][1]["id"])
    return eq
