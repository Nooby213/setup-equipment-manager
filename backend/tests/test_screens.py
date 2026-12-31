import io
import json

import pytest
from test_members import invite, join, member

from app import screens
from app.config import Settings

SDP = {"sdp": "v=0"}


@pytest.fixture
def now(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(screens.time, "monotonic", lambda: now[0])
    return now


def share(client, eq):
    r = client.post(f"/api/equipments/{eq}/screens")
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_offer_and_answer_reach_each_other(client, eq):
    mate, _ = member(client, eq, "viewer")
    sid = share(client, eq)
    [row] = mate.get("/api/screens").json()
    assert (row["id"], row["nickname"], row["mine"]) == (sid, "tester", False)
    assert client.get("/api/screens").json()[0]["mine"]

    vid = mate.post(f"/api/screens/{sid}/viewers", json={"sdp": "offer"}).json()["id"]
    url = f"/api/screens/{sid}/viewers/{vid}"
    assert mate.get(url).json() == {"answer": None}
    signal = f"/api/screens/{sid}/signal"
    assert client.post(signal).json() == [{"id": vid, "nickname": "동료", "offer": "offer"}]
    assert client.put(url, json={"sdp": "answer"}).status_code == 204
    assert mate.get(url).json() == {"answer": "answer"}
    assert client.post(signal).json() == [{"id": vid, "nickname": "동료", "offer": None}]

    assert mate.delete(url).status_code == 204
    assert client.post(signal).json() == []
    assert client.delete(f"/api/screens/{sid}").status_code == 204
    assert mate.get("/api/screens").json() == []
    assert mate.post(f"/api/screens/{sid}/viewers", json=SDP).status_code == 404


def test_outsider_cannot_see_or_join(client, h, eq):
    mate, _ = join(client)
    invite(client, h.equipment("다른 설비"))
    sid = share(client, eq)
    vid = client.post(f"/api/screens/{sid}/viewers", json=SDP).json()["id"]
    assert mate.get("/api/screens").json() == []
    assert mate.post(f"/api/equipments/{eq}/screens").status_code == 404
    for method, path, body in [
        ("POST", "/signal", None),
        ("DELETE", "", None),
        ("POST", "/viewers", SDP),
        ("GET", f"/viewers/{vid}", None),
        ("PUT", f"/viewers/{vid}", SDP),
        ("DELETE", f"/viewers/{vid}", None),
    ]:
        r = mate.request(method, f"/api/screens/{sid}{path}", json=body)
        assert r.status_code == 404, (method, path, r.text)
    assert [v["id"] for v in client.post(f"/api/screens/{sid}/signal").json()] == [vid]


def test_member_cannot_act_for_others(client, eq):
    mate, _ = member(client, eq, "viewer")
    assert mate.post(f"/api/equipments/{eq}/screens").status_code == 403
    sid = share(client, eq)
    vid = client.post(f"/api/screens/{sid}/viewers", json=SDP).json()["id"]
    url = f"/api/screens/{sid}"
    assert mate.post(f"{url}/signal").status_code == 404
    assert mate.delete(url).status_code == 404
    assert mate.put(f"{url}/viewers/{vid}", json=SDP).status_code == 404
    assert mate.get(f"{url}/viewers/{vid}").status_code == 404
    assert mate.delete(f"{url}/viewers/{vid}").status_code == 404


def test_removed_member_is_dropped_while_watching(client, eq):
    mate, uid = member(client, eq, "editor")
    sid = share(client, eq)
    vid = mate.post(f"/api/screens/{sid}/viewers", json=SDP).json()["id"]
    client.delete(f"/api/equipments/{eq}/members/{uid}")
    assert client.post(f"/api/screens/{sid}/signal").json() == []
    assert mate.get(f"/api/screens/{sid}/viewers/{vid}").status_code == 404


def test_silent_shares_and_viewers_expire(client, eq, now):
    sid = share(client, eq)
    vid = client.post(f"/api/screens/{sid}/viewers", json=SDP).json()["id"]
    for _ in range(10):
        now[0] += 10
        r = client.post(f"/api/screens/{sid}/signal")
    assert r.json() == []
    assert client.get(f"/api/screens/{sid}/viewers/{vid}").status_code == 404
    now[0] += 20
    assert client.get("/api/screens").json() == []


def test_sharing_again_replaces_and_viewers_are_limited(client, eq):
    share(client, eq)
    sid = share(client, eq)
    assert [s["id"] for s in client.get("/api/screens").json()] == [sid]
    url = f"/api/screens/{sid}/viewers"
    codes = [client.post(url, json=SDP).status_code for _ in range(6)]
    assert codes == [201] * 5 + [409]


def test_ice_without_key_uses_direct_connection_only(client):
    r = client.get("/api/screens/ice").json()
    assert r["relay"] is False and "stun:" in r["ice_servers"][0]["urls"][0]


def test_ice_with_cloudflare_key(monkeypatch, now):
    calls = []
    servers = [{"urls": ["turn:turn.cloudflare.com:3478"], "username": "u", "credential": "c"}]

    def urlopen(request, timeout):
        calls.append(request)
        if len(calls) == 2:
            raise OSError("down")
        return io.BytesIO(json.dumps({"iceServers": servers}).encode())

    monkeypatch.setattr(screens.urllib.request, "urlopen", urlopen)
    ice = screens.IceServers(Settings(_env_file=None, turn_key_id="k", turn_key_api_token="t"))
    assert ice.get() == ice.get() == {"ice_servers": servers, "relay": True}
    assert len(calls) == 1 and "/keys/k/" in calls[0].full_url
    assert calls[0].get_header("Authorization") == "Bearer t"
    now[0] += 3600  # 새로 받지 못하면 직접 연결만 쓰고 나중에 다시 시도한다
    assert ice.get()["relay"] is False
    now[0] += 60
    assert ice.get()["relay"] is True
