from datetime import datetime

from test_issues import save


def log(client, eq, text, units="", category="설비 셋업", date="2026-12-28"):
    body = {"date": date, "equipment_id": eq, "category": category, "units": units, "text": text}
    r = client.post("/api/logs", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_full_format(h, client, clock):
    """인수인계 문서 6번의 형식과 같은 모양이어야 한다."""
    line = h.equipment("LINE")
    eq = h.equipment("설비A")
    t = h.add("template", eq, "로봇, 프린터")
    h.add("template", eq, "얼라인, REWIND", t["items"][1]["id"])
    ids = h.units(eq, "3~8")
    log(client, line, "문자열 비교 옵션 추가", category="프로그램 수정")
    log(client, eq, "축 티칭 (IN, OUT)", "3")
    h.state(ids[0], "프린터")
    for u in ids[2:]:
        h.state(u, "로봇")
    save(client, ids[5], symptom="모니터 이상", action="케이블 교체하였으나\n똑같은 현상 발생")
    assert h.report() == "\n".join(
        [
            "12/28(월) 08:00~17:00",
            "1. LINE",
            "  > 프로그램 수정",
            "   : 문자열 비교 옵션 추가",
            "2. 설비A",
            "  > 설비 셋업",
            "   : 3호기 축 티칭 (IN, OUT)",
            "   : 3호기 프린터 완료 (얼라인, REWIND)",
            "   : 5~8호기 로봇 완료",
            "   : 8호기 모니터 이상 (케이블 교체하였으나 똑같은 현상 발생)",
        ]
    )


def test_empty_day(h, client):
    assert h.report("2027-01-05") == "01/05(화) 08:00~17:00\n(기록된 작업이 없습니다)"


def test_partial_children_use_path(h, eq, clock):
    a, b = h.units(eq, "3, 5")
    for u in (a, b):
        h.state(u, "프린터/얼라인")
    h.state(a, "로봇", "Doing")
    text = h.report()
    assert "   : 3, 5호기 프린터 얼라인 완료" in text
    assert "   : 3호기 로봇 진행 중" in text
    # 나머지를 다음 날 끝내면 '전부 그날 완료'가 아니므로 묶지 않는다
    clock.now = datetime(2026, 12, 29, 9, 0)
    h.state(a, "프린터/REWIND")
    assert "   : 3호기 프린터 REWIND 완료" in h.report("2026-12-29")


def test_issue_resolved_later(h, eq, client):
    [u] = h.units(eq, "1")
    save(client, u, symptom="알람", cause="센서", resolved=True, resolved_on="2026-12-30")
    assert "   : 1호기 알람 (센서)" in h.report("2026-12-28")
    assert "   : 1호기 알람 조치 완료 (센서)" in h.report("2026-12-30")
    assert "알람" not in h.report("2026-12-29")


def test_logs_without_unit_come_first(h, eq, client):
    log(client, eq, "공통 점검", "2")
    log(client, eq, "공통 점검")
    lines = h.report().splitlines()
    assert lines[3:] == ["   : 공통 점검", "   : 2호기 공통 점검"]


def test_edited_report_is_kept_until_reset(h, eq, client):
    url = "/api/reports/2026-12-28"
    client.patch(url, json={"start": "09:00"})
    assert h.report().startswith("12/28(월) 09:00~17:00")
    client.patch(url, json={"edited_report": "직접 수정"})
    log(client, eq, "추가 작업")
    client.patch(url, json={"end": "20:00"})
    r = client.get(url).json()
    assert (r["text"], r["edited"]) == ("직접 수정", True)
    # 직접 수정본이 있는 줄 모르고 저장하면 덮어쓰지 못한다
    assert client.patch(url, json={"edited_report": "다른 사람"}).status_code == 412
    reset = {"edited_report": None, "base_edited_report": "직접 수정"}
    r = client.patch(url, json=reset).json()
    assert "추가 작업" in r["text"] and r["text"].startswith("12/28(월) 09:00~20:00")
    assert client.patch(url, json={"start": "25:00"}).status_code == 422


def test_edit_and_delete_log(h, eq, client):
    lid = log(client, eq, "작업", "1")
    body = {"date": "2026-12-28", "equipment_id": eq, "category": "검토", "text": "변경"}
    body["base_version"] = 1
    assert client.put(f"/api/logs/{lid}", json={**body, "units": "x"}).status_code == 400
    assert client.put(f"/api/logs/{lid}", json=body).status_code == 204
    assert "  > 검토\n   : 변경" in h.report()
    assert client.put(f"/api/logs/{lid}", json={**body, "text": "또 변경"}).status_code == 412
    client.delete(f"/api/logs/{lid}")
    assert "변경" not in h.report()
