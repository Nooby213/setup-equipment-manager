import copy
import json

from test_issues import image

ROBOT, PRINTER, EQ = "11111111-0000-0000-0000-000000000001", "2", "3"
DATA = {
    "Equipments": [
        {
            "Id": EQ,
            "Name": "설비A",
            "Template": [{"Id": "t", "Name": "로봇", "State": "None", "Children": []}],
            "Units": [
                {
                    "Number": 3,
                    "UpdatedAt": "2026-12-28T14:32:01.1234567+09:00",
                    "Items": [
                        {
                            "Id": ROBOT,
                            "Name": "로봇",
                            "State": "Done",
                            "StateAt": "2026-12-28T09:10:11.1234567+09:00",
                            "IsExpanded": True,
                            "Children": [],
                        },
                        {
                            "Id": PRINTER,
                            "Name": "프린터",
                            "State": "None",
                            "Children": [{"Id": "c", "Name": "얼라인", "State": "Doing"}],
                        },
                    ],
                    "Issues": [
                        {
                            "Id": "i",
                            "ItemId": ROBOT,
                            "ItemName": "로봇",
                            "OccurredOn": "2026-12-28T00:00:00+09:00",
                            "Symptom": "알람",
                            "Photos": ["a.jpg", "b.png"],
                            "Resolved": False,
                            "ResolvedOn": None,
                        }
                    ],
                }
            ],
        }
    ],
    "Logs": [
        {
            "Id": "l",
            "Date": "2026-12-28T00:00:00",
            "EquipmentId": EQ,
            "Category": "검토",
            "Units": [3],
            "Text": "도면 확인",
        }
    ],
    "Days": {
        "2026-12-28": {"Start": "08:30", "End": "18:00", "EditedReport": None},
        "2026-12-27": {"Start": "08:00", "End": "18:00", "EditedReport": None},
        "2026-12-26": {"Start": "08:00", "End": "18:00", "EditedReport": "첫 줄\r\n둘째 줄"},
    },
    "LastEquipmentId": EQ,
}


def send(client, data, mode="keep"):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8-sig")
    return client.post(f"/api/import/data?mode={mode}", files={"file": ("data.json", raw)})


def test_import_and_rerun(client, h):
    r = send(client, DATA).json()
    assert r.pop("missing_photos") == ["a.jpg", "b.png"]
    assert r == {
        "equipments": 1, "templates": 1, "units": 1, "issues": 1, "logs": 1, "days": 2,
        "skipped_units": 0, "replaced_templates": [], "skipped_templates": [],
    }  # fmt: skip
    uid = client.get("/api/equipments").json()[0]["units"][0]["id"]
    unit = h.unit(uid)
    assert (unit["done"], unit["total"], unit["status"]) == (1, 2, "Issue")
    assert unit["items"][0]["status"] == "Issue"
    assert unit["updated_at"].startswith("2026-12-28T14:32:01")
    text = h.report()
    assert text.startswith("12/28(월) 08:30~18:00")
    assert "3호기 로봇 완료" in text and "3호기 도면 확인" in text
    assert h.report("2026-12-26") == "첫 줄\n둘째 줄"

    for name in ("a.jpg", "zzz.jpg"):
        r = client.post(f"/api/import/photos?name={name}", files={"file": (name, image((20, 20)))})
        assert r.json() == {"matched": int(name == "a.jpg")}
    assert client.get("/api/import/photos").json() == ["b.png"]
    photo = h.unit(uid)["issues"][0]["photos"][0]
    assert photo["stored"] and client.get(f"/api/photos/{photo['id']}").status_code == 200

    r = send(client, DATA).json()
    assert (r["units"], r["skipped_units"], r["logs"], r["days"]) == (0, 1, 0, 0)
    assert (r["templates"], r["skipped_templates"]) == (0, [])


def test_bad_files_change_nothing(client):
    broken = copy.deepcopy(DATA)
    broken["Equipments"][0]["Units"][0]["Items"][1]["Children"] = "x"
    wrong_day = {**DATA, "Days": {"어제": {}}}
    for data in (b"not json", {"a": 1}, [], broken, wrong_day, {"Equipments": [1]}):
        assert send(client, data).status_code == 400, data
    assert client.get("/api/equipments").json() == []


def names(nodes):
    return [(n["name"], names(n["children"])) for n in nodes]


def test_template_file_round_trip(client, h, eq):
    template = f"/api/equipments/{eq}/template"
    [unit] = h.units(eq, "1")
    before = names(client.get(template).json()["items"])
    saved = client.get(f"{template}/file")
    assert "%EC%84%A4%EB%B9%84A.template.json" in saved.headers["content-disposition"]

    def upload(equipment, data):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8-sig")
        url = f"/api/equipments/{equipment}/template/file"
        return client.post(url, files={"file": ("x.json", raw)})

    # 이름이 같은 설비의 템플릿으로 바꾸고, 체크는 비우고, 호기는 그대로 둔다.
    done = {"Name": "PC", "State": "Done", "StateAt": "2026-12-28T09:00:00"}
    data = {
        "Equipments": [
            {"Name": "다른 설비", "Template": [{"Name": "X"}]},
            {"Name": "설비a", "Template": [{"Name": "IO", "Children": [done]}]},
            {"Name": "빈 설비"},
        ]
    }
    assert upload(eq, data).json() == {"source": "설비a"}
    view = client.get(template).json()
    assert names(view["items"]) == [("IO", [("PC", [])])]
    assert view["items"][0]["state"] == "None"
    assert names(h.unit(unit)["items"]) == before

    # 내보낸 파일은 다른 설비에도 가져올 수 있다.
    other = h.equipment("설비B")
    assert upload(other, saved.content).json() == {"source": "설비A"}
    assert names(client.get(f"/api/equipments/{other}/template").json()["items"]) == before

    # 잘못된 파일이면 지금 템플릿이 남아 있다.
    broken = {"Equipments": [{"Name": "설비B", "Template": [{"Name": "a"}, 1]}]}
    for bad in (b"x", {"Equipments": [{"Name": "설비B"}]}, data, broken):
        assert upload(other, bad).status_code == 400, bad
    assert names(client.get(f"/api/equipments/{other}/template").json()["items"]) == before


def test_import_asks_before_replacing_template(client, h, eq):
    [unit] = h.units(eq, "1")
    template = f"/api/equipments/{eq}/template"
    before = names(client.get(template).json()["items"])

    # 확인만 할 때는 아무것도 저장하지 않는다.
    r = send(client, DATA, "check").json()
    assert (r["skipped_templates"], r["units"]) == (["설비A"], 1)
    assert len(client.get("/api/equipments").json()[0]["units"]) == 1

    r = send(client, DATA, "keep").json()
    assert (r["skipped_templates"], r["replaced_templates"]) == (["설비A"], [])
    assert names(client.get(template).json()["items"]) == before

    r = send(client, DATA, "replace").json()
    assert (r["skipped_templates"], r["replaced_templates"]) == ([], ["설비A"])
    assert names(client.get(template).json()["items"]) == [("로봇", [])]
    assert names(h.unit(unit)["items"]) == before
    assert send(client, DATA, "check").json()["skipped_templates"] == []
