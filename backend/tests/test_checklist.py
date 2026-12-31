from datetime import datetime

from fastapi.testclient import TestClient

from app.main import create_app


def names(nodes):
    return [(n["name"], names(n["children"])) for n in nodes]


def test_units_clone_structure_without_state(h, eq):
    [u2] = h.units(eq, "2")
    h.state(u2, "로봇")
    ids = h.units(eq, "6~8", {"type": "unit", "id": u2})
    assert len(ids) == 3
    unit = h.unit(ids[0])
    assert names(unit["items"]) == [("로봇", []), ("프린터", [("얼라인", []), ("REWIND", [])])]
    assert (unit["done"], unit["total"], unit["status"]) == (0, 3, "None")


def test_duplicate_unit_is_rejected(h, eq, client):
    h.units(eq, "2~3")
    r = client.post(
        f"/api/equipments/{eq}/units",
        json={"numbers": "3~4", "source": {"type": "template", "id": eq}},
    )
    assert r.status_code == 409 and "3호기" in r.json()["detail"]
    assert len(client.get("/api/equipments").json()[0]["units"]) == 2


def test_parent_check_and_partial_state(h, eq):
    [u] = h.units(eq, "1")
    h.state(u, "프린터/얼라인")
    parent = h.item(u, "프린터")
    assert (parent["state"], parent["done"], parent["total"]) == ("Doing", 1, 2)
    assert h.state(u, "프린터")["done"] == 2
    assert h.item(u, "프린터")["state"] == "Done"
    # 상위 항목을 '진행 중'으로 바꿔도 끝난 하위 항목은 그대로다
    assert h.state(u, "프린터", "Doing")["done"] == 2
    assert h.state(u, "프린터", "None")["status"] == "None"


def test_completion_time_is_kept_when_done_again(h, eq, clock):
    [u] = h.units(eq, "1")
    h.state(u, "로봇")
    clock.now = datetime(2026, 12, 29, 9, 0)
    h.state(u, "로봇")
    assert "로봇 완료" in h.report("2026-12-28")
    assert "로봇" not in h.report("2026-12-29")


def test_new_child_makes_done_item_undone(h, eq):
    [u] = h.units(eq, "1")
    h.state(u, "로봇")
    h.add("unit", u, "축 1, 축 (A, B)", h.item(u, "로봇")["id"])
    robot = h.item(u, "로봇")
    assert robot["state"] == "None"
    assert [c["name"] for c in robot["children"]] == ["축 1", "축 (A, B)"]


def test_move_rename_delete(h, eq, client):
    [u] = h.units(eq, "1")
    robot, printer = h.item(u, "로봇")["id"], h.item(u, "프린터")["id"]
    client.post(f"/api/items/{printer}/move", json={"before_id": robot})
    client.patch(f"/api/items/{h.item(u, '로봇')['id']}", json={"name": "로봇2"})
    assert [i["name"] for i in h.unit(u)["items"]] == ["프린터", "로봇2"]
    r = client.delete(f"/api/items/{h.item(u, '프린터')['id']}")
    assert r.json()["total"] == 1


def test_move_item_to_any_position(h, eq, client):
    [u] = h.units(eq, "1")
    h.add("unit", u, "리본, QC")
    h.state(u, "로봇")
    ids = {i["name"]: i["id"] for i in h.unit(u)["items"]}

    def move(name, before):
        return client.post(f"/api/items/{ids[name]}/move", json={"before_id": before})

    def order():
        return [i["name"] for i in h.unit(u)["items"]]

    assert move("QC", ids["로봇"]).status_code == 200
    assert order() == ["QC", "로봇", "프린터", "리본"]
    assert move("QC", ids["리본"]).status_code == 200
    assert order() == ["로봇", "프린터", "QC", "리본"]
    assert move("로봇", None).status_code == 200
    assert order() == ["프린터", "QC", "리본", "로봇"]
    assert h.item(u, "로봇")["state"] == "Done"
    # 다른 상위 항목 안이나 자기 자신의 앞으로는 옮기지 않는다
    assert move("QC", h.item(u, "프린터/얼라인")["id"]).status_code == 409
    assert move("QC", ids["QC"]).status_code == 409
    assert order() == ["프린터", "QC", "리본", "로봇"]


def test_apply_template(h, eq, client):
    a, b, c = h.units(eq, "1~3")
    url = f"/api/equipments/{eq}/template"
    h.state(a, "로봇")
    h.state(a, "프린터/얼라인")
    old = h.add("unit", a, "옛 항목, 기록 있음")
    issue = {"item_id": old["items"][3]["id"], "occurred_on": "2026-12-28", "symptom": "알람"}
    issue_id = "11111111-0000-0000-0000-000000000009"
    assert client.put(f"/api/units/{a}/issues/{issue_id}", json=issue).status_code == 200

    items = client.get(url).json()["items"]
    h.add("template", eq, "리본", items[1]["id"])
    h.add("template", eq, "축", items[0]["id"])
    view = h.add("template", eq, "QC")
    client.post(f"/api/items/{view['items'][2]['id']}/move", json={"before_id": items[1]["id"]})
    # 얼라인은 1호기에서 완료했으므로 남고, REWIND는 기록이 없으므로 지워진다.
    for child in items[1]["children"]:
        client.delete(f"/api/items/{child['id']}")
    assert client.get(url).json()["outdated"] == 3

    first = client.get(f"{url}/changes").json()[0]
    assert (first["id"], first["number"]) == (a, 1)
    assert first["added"] == ["로봇 > 축", "QC", "프린터 > 리본"]
    assert first["removed"] == ["프린터 > REWIND", "옛 항목"]
    assert first["kept"] == ["프린터 > 얼라인", "기록 있음"]
    assert first["reset"] == ["로봇"]

    r = client.post(f"{url}/apply", json={"unit_ids": [a], "remove": True})
    assert r.json() == {"units": 1, "added": 3, "removed": 2}
    unit = h.unit(a)
    assert names(unit["items"]) == [
        ("로봇", [("축", [])]),
        ("QC", []),
        ("프린터", [("리본", []), ("얼라인", [])]),
        ("기록 있음", []),
    ]
    assert unit["done"] == 1
    assert names(h.unit(b)["items"]) == [
        ("로봇", []),
        ("프린터", [("얼라인", []), ("REWIND", [])]),
    ]

    # 삭제를 고르지 않으면 추가만 한다.
    r = client.post(f"{url}/apply", json={"unit_ids": [b], "remove": False})
    assert r.json() == {"units": 1, "added": 3, "removed": 0}
    assert h.item(b, "프린터/REWIND")
    r = client.post(f"{url}/apply", json={"unit_ids": [a], "remove": True})
    assert r.json() == {"units": 0, "added": 0, "removed": 0}
    assert client.get(url).json()["outdated"] == 2
    assert names(h.unit(c)["items"]) == [("로봇", []), ("프린터", [("얼라인", []), ("REWIND", [])])]


def test_replace_template_from_unit(h, eq, client):
    [u] = h.units(eq, "1")
    other = h.equipment("설비B")
    h.add("template", other, "옛 항목")
    r = client.put(f"/api/equipments/{other}/template", json={"type": "unit", "id": u})
    assert [i["name"] for i in r.json()["items"]] == ["로봇", "프린터"]


def test_renumber_and_delete(h, eq, client):
    a, b = h.units(eq, "1~2")
    assert client.patch(f"/api/units/{a}", json={"number": 2}).status_code == 409
    assert client.patch(f"/api/units/{a}", json={"number": 5}).status_code == 204
    assert client.delete(f"/api/units/{b}").status_code == 204
    assert client.delete(f"/api/equipments/{eq}").status_code == 204
    assert client.get("/api/equipments").json() == []
    assert client.get(f"/api/units/{a}").status_code == 404


def test_equipment_name_is_unique(h, client):
    h.equipment("Line")
    assert client.post("/api/equipments", json={"name": "LINE"}).status_code == 409


def test_data_survives_restart(h, eq, client):
    """서버가 다시 시작돼도(재배포, 쉬었다 깨어남) 설비, 템플릿, 체크가 그대로여야 한다."""
    [u] = h.units(eq, "1")
    h.state(u, "로봇")
    before = client.get("/api/equipments").json(), h.unit(u)
    template = client.get(f"/api/equipments/{eq}/template").json()
    app = create_app(client.app.state.settings)
    with TestClient(app, cookies=dict(client.cookies)) as again:
        assert (again.get("/api/equipments").json(), again.get(f"/api/units/{u}").json()) == before
        assert again.get(f"/api/equipments/{eq}/template").json() == template


def test_unit_due_date(h, eq):
    [first] = h.units(eq, "1")
    assert h.unit(first)["due_on"] is None
    before = h.report()

    assert h.c.patch(f"/api/units/{first}", json={"due_on": "2027-01-15"}).status_code == 204
    assert h.c.patch(f"/api/units/{first}", json={"number": 3}).status_code == 204
    assert (h.unit(first)["number"], h.unit(first)["due_on"]) == (3, "2027-01-15")
    assert h.c.get("/api/equipments").json()[0]["units"][0]["due_on"] == "2027-01-15"
    assert h.report() == before

    assert h.c.patch(f"/api/units/{first}", json={"due_on": None}).status_code == 204
    assert (h.unit(first)["number"], h.unit(first)["due_on"]) == (3, None)
    assert h.c.patch(f"/api/units/{first}", json={"due_on": "내일"}).status_code == 422

    r = h.c.post(
        f"/api/equipments/{eq}/units",
        json={"numbers": "5~6", "source": {"type": "unit", "id": first}, "due_on": "2027-02-01"},
    )
    assert [h.unit(i)["due_on"] for i in r.json()["ids"]] == ["2027-02-01"] * 2


def test_change_and_delete_many_units(h, eq, client):
    a, b, c = h.units(eq, "1~3")
    h.state(a, "로봇")
    issue = {"occurred_on": "2026-12-28", "symptom": "알람"}
    issue_id = "00000000-0000-4000-8000-000000000001"
    assert client.put(f"/api/units/{a}/issues/{issue_id}", json=issue).status_code < 300

    r = client.patch("/api/units", json={"ids": [a, b], "due_on": "2027-01-15"})
    assert r.json() == {"count": 2}
    assert [h.unit(i)["due_on"] for i in (a, b, c)] == ["2027-01-15", "2027-01-15", None]
    # 마감일을 빠뜨린 요청이 마감일을 지우면 안 된다
    assert client.patch("/api/units", json={"ids": [a]}).status_code == 422
    client.patch("/api/units", json={"ids": [a], "due_on": None})
    assert [h.unit(i)["due_on"] for i in (a, b)] == [None, "2027-01-15"]

    assert client.post("/api/units/delete", json={"ids": []}).status_code == 422
    assert client.delete(f"/api/units/{b}").status_code == 204
    # 다른 사람이 먼저 지운 호기가 섞여 있어도 나머지는 지운다
    assert client.post("/api/units/delete", json={"ids": [a, b]}).json() == {"count": 1}
    assert [u["id"] for u in client.get("/api/equipments").json()[0]["units"]] == [c]
    assert h.unit(c)["total"] == 3
    assert client.get(f"/api/units/{a}").status_code == 404
