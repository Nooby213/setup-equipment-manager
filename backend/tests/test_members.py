import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from app import api, members
from app.config import Settings
from app.db import make_engine, migrate
from app.main import create_app

PASSWORD = "teammate-pass"


def join(client, username="mate", nickname="동료"):
    """같은 서버에 붙는 다른 기기로 가입한다."""
    other = TestClient(client.app)
    body = {"username": username, "nickname": nickname, "password": PASSWORD}
    return other, other.post("/api/signup", json=body)


def invite(client, eq, name="동료", role="viewer"):
    return client.post(f"/api/equipments/{eq}/members", json={"name": name, "role": role})


def member(client, eq, role):
    mate, r = join(client)
    assert invite(client, eq, role=role).status_code == 201
    return mate, r.json()["id"]


DAY = "2026-12-28"
PNG = b"not checked"
UUID = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def data(client, h, eq):
    """모든 종류의 데이터가 하나씩 있는 설비"""
    [unit] = h.units(eq, "1")
    issue = "11111111-1111-1111-1111-111111111111"
    body = {"occurred_on": DAY, "symptom": "비밀 증상"}
    assert client.put(f"/api/units/{unit}/issues/{issue}", json=body).status_code == 200
    photo = "22222222-2222-2222-2222-222222222222"
    image = io.BytesIO()
    Image.new("RGB", (4, 4)).save(image, "PNG")
    r = client.put(f"/api/issues/{issue}/photos/{photo}", files={"file": image.getvalue()})
    assert r.status_code == 204
    log = {"date": DAY, "equipment_id": eq, "category": "검토", "text": "비밀 작업"}
    return {
        "eq_id": eq,
        "unit_id": unit,
        "issue_id": issue,
        "photo_id": photo,
        "item_id": h.item(unit, "로봇")["id"],
        "log_id": client.post("/api/logs", json=log).json()["id"],
        "day": DAY,
        "user_id": client.get("/api/me").json()["id"],
    }


# 설비 하나에 딸리지 않은 주소. 아래 테스트에서 따로 확인한다.
SHARED = {"/equipments", "/reports/{day}", "/notifications", "/notifications/seen"}
MINE = {("POST", "/equipments"), ("GET", "/import/photos")} | {
    ("POST", "/import/data"),
    ("POST", "/import/photos"),
}


def bodies(data):
    """형식이 맞는 요청이어야 권한 확인까지 간다."""
    source = {"type": "unit", "id": data["unit_id"]}
    issue = {"occurred_on": DAY, "symptom": "x"}
    log = {"date": DAY, "equipment_id": data["eq_id"], "category": "검토", "text": "x"}
    return {
        ("PATCH", "/equipments/{eq_id}"): {"name": "x"},
        ("POST", "/equipments/{eq_id}/move"): {"direction": 1},
        ("PUT", "/equipments/{eq_id}/template"): source,
        ("POST", "/equipments/{eq_id}/template/apply"): {"unit_ids": [], "remove": False},
        ("POST", "/equipments/{eq_id}/units"): {"numbers": "9", "source": source},
        ("PATCH", "/units/{unit_id}"): {"number": 9},
        ("PATCH", "/units"): {"ids": [data["unit_id"]], "due_on": None},
        ("POST", "/units/delete"): {"ids": [data["unit_id"]]},
        ("POST", "/items"): {"owner": source, "names": "x"},
        ("PATCH", "/items/{item_id}"): {"name": "x"},
        ("POST", "/items/{item_id}/move"): {"before_id": None},
        ("PUT", "/items/{item_id}/state"): {"state": "Done"},
        ("PUT", "/units/{unit_id}/issues/{issue_id}"): issue,
        ("POST", "/logs"): log,
        ("PUT", "/logs/{log_id}"): {**log, "base_version": 1},
        ("POST", "/equipments/{eq_id}/presence"): {"unit_id": ""},
        ("POST", "/equipments/{eq_id}/members"): {"name": "동료"},
        ("PATCH", "/equipments/{eq_id}/members/{user_id}"): {"role": "viewer"},
    }


def requests(data):
    """모든 데이터 주소를 실제로 있는 id로 부른다. 새 주소를 추가해도 자동으로 들어온다."""
    payloads = bodies(data)
    for route in [*api.router.routes, *members.router.routes]:
        if route.path in SHARED:
            continue
        for method in sorted(route.methods):
            if (method, route.path) in MINE:
                continue
            args = {}
            if (method, route.path) in payloads:
                args["json"] = payloads[method, route.path]
            elif method in ("POST", "PUT") and ("file" in route.path or "photo" in route.path):
                args["files"] = {"file": PNG}
            yield method, route.path, "/api" + route.path.format(**data), args


@pytest.mark.parametrize("invited_elsewhere", [False, True])
def test_outsider_cannot_reach_any_equipment_data(client, h, data, invited_elsewhere):
    mate, _ = join(client)
    if invited_elsewhere:
        invite(client, h.equipment("다른 설비"), role="editor")
    before = client.get("/api/equipments").json()
    for method, path, url, args in requests(data):
        r = mate.request(method, url, params={"name": "x"}, **args)
        assert r.status_code in (403, 404), (method, path, r.status_code, r.text)
    assert client.get("/api/equipments").json() == before
    assert [e["name"] for e in mate.get("/api/equipments").json()] == (
        ["다른 설비"] if invited_elsewhere else []
    )
    report = mate.get(f"/api/reports/{DAY}")
    assert report.json()["logs"] == [] and "비밀" not in report.text


def test_viewer_reads_but_cannot_change(client, data):
    mate, _ = member(client, data["eq_id"], "viewer")
    for method, path, url, args in requests(data):
        r = mate.request(method, url, params={"name": "x"}, **args)
        ok = method == "GET" or path.endswith("/presence")
        assert r.status_code == (200 if ok else 403), (method, path, r.status_code, r.text)
    assert "비밀 증상" in mate.get(f"/api/reports/{DAY}").json()["text"]


def test_editor_edits_only_invited_equipment(client, h, data):
    other = h.equipment("다른 설비")
    h.add("template", other, "비공개")
    mate, uid = member(client, data["eq_id"], "editor")
    eq, unit = data["eq_id"], data["unit_id"]
    assert [(e["name"], e["role"]) for e in mate.get("/api/equipments").json()] == [
        ("설비A", "editor")
    ]
    state = mate.put(f"/api/items/{data['item_id']}/state", json={"state": "Done"})
    assert state.status_code == 200
    # 볼 수 없는 설비의 구조를 복제하거나, 볼 수 없는 설비로 작업을 옮길 수 없다.
    source = {"type": "template", "id": other}
    assert mate.put(f"/api/equipments/{eq}/template", json=source).status_code == 404
    add = {"numbers": "9", "source": source}
    assert mate.post(f"/api/equipments/{eq}/units", json=add).status_code == 404
    log = {"date": DAY, "equipment_id": other, "category": "검토", "text": "x", "base_version": 1}
    assert mate.put(f"/api/logs/{data['log_id']}", json=log).status_code == 404
    # 일부만 권한이 있는 일괄 변경은 아무것도 바꾸지 않는다.
    [hidden] = h.units(other, "1")
    assert mate.post("/api/units/delete", json={"ids": [unit, hidden]}).status_code == 404
    assert client.get(f"/api/units/{unit}").status_code == 200
    # 설비 이름을 바꾸고 지우는 일과 초대는 설비를 만든 사람만 한다.
    assert mate.patch(f"/api/equipments/{eq}", json={"name": "x"}).status_code == 403
    assert mate.delete(f"/api/equipments/{eq}").status_code == 403
    assert invite(mate, eq, "tester").status_code == 403
    role = {"role": "viewer"}
    assert mate.patch(f"/api/equipments/{eq}/members/{uid}", json=role).status_code == 403


def test_everyone_manages_their_own_equipment(client, h, eq):
    mate, _ = join(client)
    r = mate.post("/api/equipments", json={"name": "설비A"})  # 남의 설비와 이름이 같아도 된다
    mine = r.json()["id"]
    assert r.status_code == 201
    assert mate.post("/api/equipments", json={"name": "설비a"}).status_code == 409
    second = mate.post("/api/equipments", json={"name": "설비B"}).json()["id"]
    assert mate.post(f"/api/equipments/{second}/move", json={"direction": -1}).is_success
    # 관리자도 초대받지 않은 설비는 볼 수 없다.
    assert client.get(f"/api/equipments/{mine}/template").status_code == 404
    assert [e["id"] for e in client.get("/api/equipments").json()] == [eq]
    assert invite(client, mine, "tester").status_code == 404
    assert invite(client, eq).status_code == 201
    # 내 설비가 먼저, 초대받은 설비가 뒤에 온다.
    rows = [(e["name"], e["role"], e["owner"]) for e in mate.get("/api/equipments").json()]
    assert rows == [
        ("설비B", "owner", "동료"),
        ("설비A", "owner", "동료"),
        ("설비A", "viewer", "tester"),
    ]
    assert invite(mate, mine, "tester", "viewer").status_code == 201
    assert len(client.get("/api/equipments").json()) == 2


def test_import_goes_to_my_equipment(client, h, eq):
    mate, _ = member(client, eq, "editor")
    photo = {"Symptom": "알람", "Photos": ["a.jpg"], "OccurredOn": "2026-12-28T00:00:00"}
    units = [{"Number": 1, "Items": [], "Issues": [photo]}]
    data = {"Equipments": [{"Id": "1", "Name": "설비A", "Units": units}]}
    r = mate.post("/api/import/data", files={"file": json.dumps(data).encode()})
    assert r.status_code == 200 and r.json()["equipments"] == 1
    assert client.get("/api/equipments").json()[0]["units"] == []
    assert mate.get("/api/import/photos").json() == ["a.jpg"]
    assert client.get("/api/import/photos").json() == []
    r = client.post("/api/import/photos", params={"name": "a.jpg"}, files={"file": PNG})
    assert r.json() == {"matched": 0}


def test_member_can_leave(client, eq):
    mate, uid = member(client, eq, "viewer")
    assert mate.delete(f"/api/equipments/{eq}/members/{uid}").status_code == 204
    assert mate.get("/api/equipments").json() == []


def test_admin_manages_accounts_only(client, eq):
    mate, uid = member(client, eq, "viewer")
    mine = mate.post("/api/equipments", json={"name": "동료 설비"}).json()["id"]
    invite(mate, mine, "tester")
    rows = client.get("/api/users").json()
    assert [(u["nickname"], u["role"], u["equipments"]) for u in rows] == [
        ("tester", "admin", 1),
        ("동료", None, 1),
    ]
    admin_id = rows[0]["id"]
    url = f"/api/users/{uid}"
    new = {"password": "temporary-pass"}
    assert mate.get("/api/users").status_code == 403
    assert mate.put(f"/api/users/{admin_id}/password", json=new).status_code == 403
    assert mate.delete(f"/api/users/{admin_id}").status_code == 403
    assert client.delete(f"/api/users/{admin_id}").status_code == 400
    assert client.put(f"/api/users/{admin_id}/password", json=new).status_code == 400
    assert client.put(f"{url}/password", json={"password": "short"}).status_code == 400
    assert client.put(f"{url}/password", json=new).status_code == 204
    assert mate.get("/api/me").status_code == 401
    assert mate.post("/api/login", json={"username": "mate", **new}).status_code == 200
    assert client.delete(url).status_code == 204
    assert mate.get("/api/me").status_code == 401
    assert [e["id"] for e in client.get("/api/equipments").json()] == [
        eq
    ]  # 초대받았던 설비도 사라진다


def test_invite_defaults_to_editor_and_accepts_id(client, eq):
    join(client)
    r = client.post(f"/api/equipments/{eq}/members", json={"name": "MATE"})
    assert r.status_code == 201 and r.json()["role"] == "editor"


def test_change_role_and_remove(client, eq):
    mate, uid = member(client, eq, "viewer")
    url = f"/api/equipments/{eq}/members"
    assert [m["role"] for m in mate.get(url).json()] == ["owner", "viewer"]
    assert client.patch(f"{url}/{uid}", json={"role": "editor"}).status_code == 204
    assert mate.get("/api/equipments").json()[0]["role"] == "editor"
    assert client.delete(f"{url}/{uid}").status_code == 204
    assert mate.get("/api/equipments").json() == []
    assert mate.get("/api/notifications").json() == []
    assert client.delete(f"{url}/{uid}").status_code == 404


def test_invite_errors(client, eq):
    assert invite(client, eq, "없는사람").status_code == 404
    join(client)
    assert invite(client, eq, role="owner").status_code == 422
    assert invite(client, eq).status_code == 201
    assert invite(client, eq, "mate").status_code == 409
    assert invite(client, eq, "tester").status_code == 409  # 내 설비에 나를 초대


def test_notification_until_seen(client, h, eq):
    mate, _ = member(client, eq, "editor")
    [n] = mate.get("/api/notifications").json()
    assert (n["equipment_name"], n["invited_by"], n["seen"]) == ("설비A", "tester", False)
    invite(client, h.equipment("설비B"))
    seen = {"equipment_ids": [eq]}
    assert mate.post("/api/notifications/seen", json=seen).status_code == 204
    left = {n["equipment_name"]: n["seen"] for n in mate.get("/api/notifications").json()}
    assert left == {"설비A": True, "설비B": False}
    assert client.get("/api/notifications").json() == []


def test_admin_can_appoint_and_dismiss_admins(client):
    mate, r = join(client)
    uid, my_id = r.json()["id"], client.get("/api/me").json()["id"]
    url = f"/api/users/{uid}/admin"
    assert mate.put(url, json={"admin": True}).status_code == 403
    assert client.put(url, json={"admin": True}).status_code == 204
    assert mate.get("/api/me").json()["role"] == "admin"
    assert mate.get("/api/users").status_code == 200
    # 자기 권한은 바꿀 수 없으므로 관리자가 항상 한 명은 남는다.
    assert mate.put(url, json={"admin": False}).status_code == 400
    assert client.put(f"/api/users/{my_id}/admin", json={"admin": False}).status_code == 400
    assert client.put(url, json={"admin": False}).status_code == 204
    assert mate.get("/api/users").status_code == 403


def test_presence(client, h, eq, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(members.time, "monotonic", lambda: now[0])
    mate, _ = member(client, eq, "viewer")
    [unit] = h.units(eq, "1")
    url = f"/api/equipments/{eq}/presence"

    def online():
        rows = client.post(url, json={"unit_id": ""}).json()
        return {m["nickname"]: m["unit_ids"] for m in rows if m["online"]}

    assert online() == {"tester": [""]}
    mate.post(url, json={"unit_id": unit})
    assert online() == {"tester": [""], "동료": [unit]}
    now[0] += 10
    client.post(url, json={"unit_id": ""})
    now[0] += 6  # 신호가 끊긴 지 15초가 지난 사람만 빠진다
    assert online() == {"tester": [""]}
    mate.post(url, json={"unit_id": unit})
    mate.post("/api/logout")
    assert online() == {"tester": [""]}


def test_report_edits_are_personal(client, data):
    mate, _ = member(client, data["eq_id"], "viewer")
    url = f"/api/reports/{DAY}"
    assert client.patch(url, json={"edited_report": "내 보고서", "start": "07:00"}).is_success
    r = mate.get(url).json()
    assert r["start"] == "08:00" and not r["edited"] and "비밀 작업" in r["text"]
    assert mate.patch(url, json={"end": "20:00"}).json()["end"] == "20:00"
    assert client.get(url).json()["end"] == "17:00"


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


def test_nickname_change(client, eq):
    mate, _ = join(client)
    assert mate.patch("/api/me", json={"nickname": "TESTER"}).status_code == 409
    assert mate.patch("/api/me", json={"nickname": "새이름"}).json()["nickname"] == "새이름"
    assert invite(client, eq, "동료").status_code == 404
    assert invite(client, eq, "새이름").status_code == 201


def test_signup_limits(client):
    codes = [join(client, f"user{i}", f"닉{i}")[1].status_code for i in range(21)]
    assert codes == [201] * 20 + [429]


def test_signup_can_be_closed(client):
    client.app.state.settings.allow_signup = False
    assert join(client)[1].status_code == 403


def test_existing_account_becomes_admin(tmp_path, database_url):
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
    assert rows == [("old", "admin")]


def test_admin_is_created_even_if_someone_signed_up_first(tmp_path, database_url):
    base = {"_env_file": None, "data_dir": tmp_path, "database_url": database_url}
    with TestClient(create_app(Settings(**base, admin_username="", cookie_secure=False))) as c:
        assert join(c)[1].status_code == 201
    admin = {"admin_username": "boss", "admin_password": "correct-horse"}
    with TestClient(create_app(Settings(**base, **admin, cookie_secure=False))) as c:
        r = c.post("/api/login", json={"username": "boss", "password": "correct-horse"})
        assert r.json()["role"] == "admin"


def test_board_members_move_to_every_equipment(tmp_path, database_url):
    """전체를 함께 보던 멤버는 지금 있는 설비에서 같은 권한을 유지한다."""
    from alembic import command
    from alembic.config import Config

    engine = make_engine(
        Settings(_env_file=None, data_dir=tmp_path, database_url=database_url).db_url
    )
    cfg = Config()
    cfg.set_main_option("script_location", "migrations")
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0003")
        for uid, role in (("1", "'owner'"), ("2", "'viewer'"), ("3", "NULL")):
            conn.execute(
                text(
                    "INSERT INTO users (id, username, nickname, password_hash, role) "
                    f"VALUES ('{uid}', 'u{uid}', 'n{uid}', 'x', {role})"
                )
            )
        conn.execute(text("INSERT INTO equipments (id, name, position) VALUES ('e', 'M2', 0)"))
        conn.execute(
            text(
                "INSERT INTO units (id, equipment_id, number, updated_at) "
                "VALUES ('u', 'e', 3, '2026-12-28 10:00:00')"
            )
        )
        conn.execute(text("INSERT INTO day_infos VALUES ('2026-12-28', '07:00', '19:00', '수정')"))
    migrate(engine)
    with engine.begin() as conn:
        found = conn.execute(text("SELECT user_id, role, seen FROM equipment_members"))
        assert [tuple(r) for r in found] == [("2", "viewer", True)]
        roles = conn.execute(text("SELECT role FROM users ORDER BY id")).scalars().all()
        assert roles == ["admin", None, None]
        # 설비는 관리자의 것이 되고, 딸린 호기는 그대로 남는다.
        assert conn.execute(text("SELECT owner_id FROM equipments")).scalars().all() == ["1"]
        assert conn.execute(text("SELECT number FROM units")).scalars().all() == [3]
        days = conn.execute(text("SELECT user_id, start, edited_report FROM day_infos"))
        assert [tuple(r) for r in days] == [("1", "07:00", "수정")]
    engine.dispose()
