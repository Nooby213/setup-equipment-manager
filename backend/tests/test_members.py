import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import api
from app.config import Settings
from app.db import make_engine, migrate
from app.main import create_app

PASSWORD = "teammate-pass"


def join(client, username="mate", nickname="동료"):
    """같은 서버에 붙는 다른 기기로 가입한다."""
    other = TestClient(client.app)
    body = {"username": username, "nickname": nickname, "password": PASSWORD}
    return other, other.post("/api/signup", json=body)


def invite(client, name, role="viewer"):
    return client.post("/api/members", json={"name": name, "role": role})


def test_invite_defaults_to_editor(client):
    join(client)
    assert client.post("/api/members", json={"name": "동료"}).json()["role"] == "editor"


def test_signup_sees_nothing_until_invited(client, h):
    h.equipment()
    mate, r = join(client)
    assert r.status_code == 201 and r.json()["role"] is None
    for url in ("/api/equipments", "/api/reports/2026-12-28", "/api/members"):
        assert mate.get(url).status_code == 403
    assert invite(client, "MATE").json()["role"] == "viewer"
    assert len(mate.get("/api/equipments").json()) == 1


def test_uninvited_user_is_blocked_from_every_board_route(client):
    mate, _ = join(client)
    dummy = "00000000-0000-0000-0000-000000000000"
    for route in api.router.routes:
        path = "/api" + route.path
        for part in route.path.split("/"):
            if part.startswith("{"):
                path = path.replace(part, "2026-01-01" if part == "{day}" else dummy)
        for method in route.methods:
            assert mate.request(method, path).status_code == 403, (method, path)


def test_viewer_cannot_change_anything(client, h):
    mate, _ = join(client)
    invite(client, "동료")
    dummy = "00000000-0000-0000-0000-000000000000"
    for route in api.router.routes:
        path = "/api" + route.path
        for part in route.path.split("/"):
            if part.startswith("{"):
                path = path.replace(part, "2026-01-01" if part == "{day}" else dummy)
        for method in route.methods - {"GET"}:
            assert mate.request(method, path).status_code == 403, (method, path)


def test_editor_can_edit_but_not_invite(client):
    mate, _ = join(client)
    join(client, "third", "셋째")
    uid = invite(client, "동료", "editor").json()["id"]
    assert mate.post("/api/equipments", json={"name": "설비"}).status_code == 201
    assert invite(mate, "셋째").status_code == 403
    assert mate.patch(f"/api/members/{uid}", json={"role": "viewer"}).status_code == 403
    assert mate.delete(f"/api/members/{uid}").status_code == 403


def test_change_role_and_remove(client):
    mate, _ = join(client)
    uid = invite(client, "동료").json()["id"]
    assert [m["role"] for m in mate.get("/api/members").json()] == ["owner", "viewer"]
    client.patch(f"/api/members/{uid}", json={"role": "editor"})
    assert mate.post("/api/equipments", json={"name": "설비"}).status_code == 201
    assert client.delete(f"/api/members/{uid}").status_code == 204
    assert mate.get("/api/equipments").status_code == 403
    assert mate.get("/api/me").json()["role"] is None
    assert client.delete(f"/api/members/{uid}").status_code == 404


def test_owner_cannot_be_changed(client):
    uid = client.get("/api/me").json()["id"]
    assert client.patch(f"/api/members/{uid}", json={"role": "viewer"}).status_code == 400
    assert client.delete(f"/api/members/{uid}").status_code == 400


def test_invite_errors(client):
    assert invite(client, "없는사람").status_code == 404
    join(client)
    assert invite(client, "동료", "owner").status_code == 422
    assert invite(client, "동료").status_code == 201
    assert invite(client, "mate").status_code == 409


@pytest.mark.parametrize(
    "username,nickname,code",
    [
        ("Tester", "새사람", 409),  # 대소문자만 다른 아이디
        ("other", "tester", 409),  # 다른 사람의 아이디를 닉네임으로
        ("한글", "새사람", 422),
        ("ab", "새사람", 422),
        ("other", " ", 422),
    ],
)
def test_signup_names(client, username, nickname, code):
    assert join(client, username, nickname)[1].status_code == code


def test_nickname_change(client):
    mate, _ = join(client)
    assert mate.patch("/api/me", json={"nickname": "TESTER"}).status_code == 409
    assert mate.patch("/api/me", json={"nickname": "새이름"}).json()["nickname"] == "새이름"
    assert invite(client, "동료").status_code == 404
    assert invite(client, "새이름").status_code == 201


def test_signup_limits(client):
    codes = [join(client, f"user{i}", f"닉{i}")[1].status_code for i in range(21)]
    assert codes == [201] * 20 + [429]


def test_signup_can_be_closed(client):
    client.app.state.settings.allow_signup = False
    assert join(client)[1].status_code == 403


def test_existing_account_becomes_owner(tmp_path, database_url):
    """초대 기능이 없던 버전에서 만든 계정은 그대로 전체 권한을 갖는다."""
    from alembic import command
    from alembic.config import Config

    settings = Settings(_env_file=None, data_dir=tmp_path, database_url=database_url)
    engine = make_engine(settings.db_url)
    cfg = Config()
    cfg.set_main_option("script_location", "migrations")
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0001")
        conn.execute(text("INSERT INTO users VALUES ('1', 'old', 'x')"))
    migrate(engine)
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT nickname, role FROM users")).all()
    engine.dispose()
    assert rows == [("old", "owner")]


def test_admin_is_created_even_if_someone_signed_up_first(tmp_path, database_url):
    base = {"_env_file": None, "data_dir": tmp_path, "database_url": database_url}
    with TestClient(create_app(Settings(**base, admin_username="", cookie_secure=False))) as c:
        assert join(c)[1].status_code == 201
    admin = {"admin_username": "boss", "admin_password": "correct-horse"}
    with TestClient(create_app(Settings(**base, **admin, cookie_secure=False))) as c:
        r = c.post("/api/login", json={"username": "boss", "password": "correct-horse"})
        assert r.json()["role"] == "owner"
