def test_everything_needs_login(anon):
    urls = ["/api/me", "/api/equipments", "/api/reports/2026-12-28", "/api/photos/x"]
    assert all(anon.get(url).status_code == 401 for url in urls)
    assert anon.post("/api/equipments", json={"name": "x"}).status_code == 401


def test_every_private_route_is_guarded(anon):
    """새 API를 추가할 때 로그인 확인을 빠뜨리지 않았는지 전체 경로로 확인한다."""
    from app import accounts, api

    dummy = "00000000-0000-0000-0000-000000000000"
    checked = 0
    for route in [*api.router.routes, *accounts.account.routes]:
        path = "/api" + route.path
        for part in route.path.split("/"):
            if part.startswith("{"):
                path = path.replace(part, "2026-01-01" if part == "{day}" else dummy)
        for method in route.methods:
            assert anon.request(method, path).status_code == 401, (method, path)
            checked += 1
    assert checked > 25


def test_wrong_password_and_throttle(anon):
    bad = {"username": "tester", "password": "nope"}
    assert [anon.post("/api/login", json=bad).status_code for _ in range(11)] == [403] * 10 + [429]


def test_logout(client):
    cookie = client.cookies["checkboard_session"]
    assert client.post("/api/logout").status_code == 204
    client.cookies.set("checkboard_session", cookie)
    assert client.get("/api/me").status_code == 401


def test_change_password(client):
    body = {"current": "correct-horse", "new": "short"}
    assert client.put("/api/password", json=body).status_code == 400
    body["new"] = "battery-staple"
    assert client.put("/api/password", json=body).status_code == 204
    assert client.get("/api/me").json()["username"] == "tester"
    client.cookies.clear()
    for password, code in (("correct-horse", 403), ("battery-staple", 200)):
        r = client.post("/api/login", json={"username": "tester", "password": password})
        assert r.status_code == code


def test_body_size_limit(anon):
    r = anon.post("/api/login", content=b"x", headers={"content-length": str(50 * 1024 * 1024)})
    assert r.status_code == 413


def test_frontend_does_not_leak_files(anon, tmp_path):
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "index.html").write_text("app")
    (tmp_path / "secret").write_text("secret")
    assert anon.get("/units/abc").text == "app"
    assert "secret" not in anon.get("/%2e%2e/secret").text
    assert anon.get("/api/nope").status_code == 404
