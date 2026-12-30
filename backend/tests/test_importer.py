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


def send(client, data):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8-sig")
    return client.post("/api/import/data", files={"file": ("data.json", raw)})


def test_import_and_rerun(client, h):
    r = send(client, DATA).json()
    assert r.pop("missing_photos") == ["a.jpg", "b.png"]
    assert r == {
        "equipments": 1, "units": 1, "issues": 1, "logs": 1, "days": 2, "skipped_units": 0,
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


def test_bad_files_change_nothing(client):
    broken = copy.deepcopy(DATA)
    broken["Equipments"][0]["Units"][0]["Items"][1]["Children"] = "x"
    wrong_day = {**DATA, "Days": {"어제": {}}}
    for data in (b"not json", {"a": 1}, [], broken, wrong_day, {"Equipments": [1]}):
        assert send(client, data).status_code == 400, data
    assert client.get("/api/equipments").json() == []
