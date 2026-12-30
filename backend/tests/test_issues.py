import io
import uuid

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.models import PhotoFile


def image(size=(3000, 1500), fmt="JPEG", **kw):
    buf = io.BytesIO()
    Image.new("RGB", size, "red").save(buf, fmt, **kw)
    return buf.getvalue()


@pytest.fixture
def unit(h, eq):
    return h.units(eq, "1")[0]


def save(client, unit, issue_id=None, **body):
    """issue_id가 있으면 지금 내용을 연 상태에서 고쳐 저장한다."""
    if issue_id and "base_version" not in body:
        issues = client.get(f"/api/units/{unit}").json()["issues"]
        body["base_version"] = next(i["version"] for i in issues if i["id"] == issue_id)
    issue_id = issue_id or str(uuid.uuid4())
    body = {"occurred_on": "2026-12-28", "symptom": "이상", **body}
    return issue_id, client.put(f"/api/units/{unit}/issues/{issue_id}", json=body)


def file_count(client):
    with client.app.state.engine.connect() as conn:
        return conn.scalar(select(func.count()).select_from(PhotoFile))


def upload(client, issue_id, data, photo_id=None):
    photo_id = photo_id or str(uuid.uuid4())
    r = client.put(f"/api/issues/{issue_id}/photos/{photo_id}", files={"file": ("a.jpg", data)})
    return photo_id, r


def test_open_issue_wins_over_done(h, client, unit):
    h.state(unit, "프린터")
    item = h.item(unit, "프린터/얼라인")["id"]
    iid, r = save(client, unit, item_id=item)
    assert r.json()["status"] == "Issue"
    assert r.json()["issues"][0]["item_name"] == "프린터 > 얼라인"
    assert h.item(unit, "프린터")["status"] == "Issue"
    assert h.item(unit, "프린터")["state"] == "Done"
    _, r = save(client, unit, iid, item_id=item, resolved=True)
    assert r.json()["issues"][0]["resolved_on"] == "2026-12-28"
    assert h.item(unit, "프린터")["status"] == "Done"


def test_name_survives_item_deletion(h, client, unit):
    item = h.item(unit, "로봇")["id"]
    iid, _ = save(client, unit, item_id=item)
    client.delete(f"/api/items/{item}")
    _, r = save(client, unit, iid, item_id=item, cause="케이블")
    assert r.json()["issues"][0]["item_name"] == "로봇"


def test_saving_twice_does_not_duplicate(client, unit):
    iid, _ = save(client, unit)
    _, r = save(client, unit, iid, base_version=None)
    assert len(r.json()["issues"]) == 1


def test_symptom_is_required(client, unit):
    assert save(client, unit, symptom="  ")[1].status_code == 422


def test_order(client, unit):
    save(client, unit, symptom="해결", occurred_on="2026-12-30", resolved=True)
    save(client, unit, symptom="옛날", occurred_on="2026-12-01")
    _, r = save(client, unit, symptom="최근", occurred_on="2026-12-20")
    assert [i["symptom"] for i in r.json()["issues"]] == ["최근", "옛날", "해결"]


def test_photo_is_shrunk_and_stripped(client, unit, anon):
    iid, _ = save(client, unit)
    exif = Image.Exif()
    exif[0x010E] = "secret-location"
    pid, r = upload(client, iid, image(exif=exif))
    assert r.status_code == 204
    assert upload(client, iid, image(), pid)[1].status_code == 204  # 재전송
    data = client.get(f"/api/photos/{pid}").content
    assert Image.open(io.BytesIO(data)).size == (2000, 1000)
    assert b"secret-location" not in data
    assert max(Image.open(io.BytesIO(client.get(f"/api/photos/{pid}?thumb=1").content)).size) == 400

    assert file_count(client) == 2
    save(client, unit, iid, removed_photo_ids=[pid])
    assert client.get(f"/api/photos/{pid}").status_code == 404
    assert file_count(client) == 0


def test_bad_photo_is_rejected(client, unit):
    iid, _ = save(client, unit)
    assert upload(client, iid, b"<html></html>")[1].status_code == 400
    assert upload(client, iid, image()[:500])[1].status_code == 400


def test_deleting_unit_removes_photo_files(client, unit):
    iid, _ = save(client, unit)
    upload(client, iid, image((10, 10), "PNG"))
    client.delete(f"/api/units/{unit}")
    assert file_count(client) == 0


def test_rotated_photo_is_straightened(client, unit):
    iid, _ = save(client, unit)
    exif = Image.Exif()
    exif[0x0112] = 6  # 세로로 찍은 사진
    pid, _ = upload(client, iid, image((300, 100), exif=exif))
    assert Image.open(io.BytesIO(client.get(f"/api/photos/{pid}").content)).size == (100, 300)


def test_two_people_editing_the_same_issue(client, unit):
    iid, r = save(client, unit)
    opened = r.json()["issues"][0]["version"]
    assert save(client, unit, iid, base_version=opened, cause="먼저")[1].status_code == 200
    # 나중에 저장한 사람은 먼저 저장된 내용을 모르는 상태이므로 덮어쓰지 못한다
    _, r = save(client, unit, iid, base_version=opened, action="나중")
    assert r.status_code == 412
    issue = client.get(f"/api/units/{unit}").json()["issues"][0]
    assert (issue["cause"], issue["action"]) == ("먼저", "")
    # 응답을 못 받아 같은 내용을 다시 보낸 것은 충돌이 아니다
    assert save(client, unit, iid, base_version=opened, cause="먼저")[1].status_code == 200


def test_photo_added_by_someone_else_is_kept(client, unit):
    iid, r = save(client, unit)
    opened = r.json()["issues"][0]["version"]
    upload(client, iid, image((10, 10)))
    _, r = save(client, unit, iid, base_version=opened, cause="케이블")
    assert r.status_code == 200 and len(r.json()["issues"][0]["photos"]) == 1


def test_editing_an_issue_deleted_by_someone_else(client, unit):
    iid, _ = save(client, unit)
    client.delete(f"/api/issues/{iid}")
    assert save(client, unit, iid, base_version=1)[1].status_code == 412
    assert save(client, unit, iid, base_version=None)[1].status_code == 200
