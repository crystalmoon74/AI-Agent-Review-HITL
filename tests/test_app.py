import threading
import time

import pytest
from fastapi.testclient import TestClient

import app as server
from fakes import SAFE, FakeLLM, stored

RISKY = {**SAFE, "goal": "대금 지급까지 자동으로 하고 싶다"}
PW = "test-password-1"


class Site:
    """서버 하나와, 사람마다 하나씩 만드는 로그인 상태."""

    def __init__(self, folder, llm=None, start=lambda work: work(), send=None):
        self.llm = llm or FakeLLM()
        self.app = server.create_app(folder, self.llm, start, send)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.db = self.app.state.db
        self.dept = self.client.get("/api/departments").json()[0]["id"]

    def call(self, who, method, path, body=None, code=200):
        headers = {"Authorization": f"Bearer {who}"} if who else {}
        r = self.client.request(method, f"/api{path}", json=body, headers=headers)
        assert r.status_code == code, (method, path, r.status_code, r.text)
        return r.json() if "json" in r.headers["content-type"] else r

    def signup(self, name):
        self.call(None, "POST", "/signup", dict(email=f"{name}@example.test", password=PW, name=name, department_id=self.dept))

    def user(self, name, role="user", ax=0):
        self.signup(name)
        self.db.run("update users set status='active', role=?, is_ax=? where name=?", role, ax, name)
        return self.login(name)

    def login(self, name, code=200):
        return self.call(None, "POST", "/login", dict(email=f"{name}@example.test", password=PW), code).get("token")

    def uid(self, name):
        return self.db.one("select id from users where name=?", name)["id"]

    def submit(self, who, case=RISKY):
        return self.call(who, "POST", "/cases", case, 201)["id"]

    def get(self, who, case_id, code=200):
        return self.call(who, "GET", f"/cases/{case_id}", code=code)

    def respond(self, who, case_id, action="approve", code=200, checkpoint=None, **fields):
        cp = checkpoint or self.db and self.app.state.agent.view(case_id)["checkpoint_id"]
        return self.call(who, "POST", f"/cases/{case_id}/respond", dict(checkpoint_id=cp, action=action, **fields), code)

    def close(self):
        self.client.__exit__(None, None, None)
        for part in (self.app.state.db, self.app.state.outbox, self.app.state.saver.conn):
            part.close()


@pytest.fixture
def site(tmp_path):
    s = Site(tmp_path)
    yield s
    s.close()


# ── AC-01, 17, 18: 요청부터 결과까지 ──
def test_safe_case_finishes_and_can_be_downloaded(site):
    me = site.user("req")
    c = site.get(me, site.submit(me, SAFE))
    assert (c["status"], c["outcome"]) == ("done", "auto") and set(c["steps"].values()) == {"done"}
    assert c["analysis"] and c["assessment"] and c["document"] and c["notice"]
    assert site.call(me, "GET", f"/cases/{c['id']}/download").text == c["document"]


def test_waiting_case_shows_drafts_but_no_download_until_approved(site):
    me, ax = site.user("req"), site.user("ax", ax=1)
    cid = site.submit(me)
    c = site.get(me, cid)
    assert c["status"] == "waiting" and list(c["steps"].values()) == ["done"] * 4 + ["waiting"]
    assert c["analysis"] and c["assessment"] and c["document"] and [r["code"] for r in c["reasons"]] == ["R1"]
    assert not c["can_respond"] and "notice" not in c
    site.call(me, "GET", f"/cases/{cid}/download", code=409)
    site.respond(ax, cid)
    c = site.get(me, cid)
    assert (c["status"], c["outcome"]) == ("done", "approved")
    site.call(me, "GET", f"/cases/{cid}/download")


def test_rejected_case_shows_reason_and_never_downloads(site):
    me, ax = site.user("req"), site.user("ax", ax=1)
    cid = site.submit(me)
    site.respond(ax, cid, "reject", reason="중복 요청")
    c = site.get(me, cid)
    assert c["outcome"] == "rejected" and c["reject_reason"] == "중복 요청"
    site.call(me, "GET", f"/cases/{cid}/download", code=409)
    assert site.call(ax, "GET", "/outbox") == []


def test_steps_open_one_by_one_while_running(tmp_path):
    """뒤에서 실행되는 동안에도 끝난 단계는 바로 보이고, 끝나지 않은 단계는 보이지 않는다."""
    gate, inside = threading.Event(), threading.Event()

    class Slow(FakeLLM):
        def __call__(self, schema, system, user):
            if schema.__name__ == "Prd":
                inside.set()
                assert gate.wait(10)
            return super().__call__(schema, system, user)
    site = Site(tmp_path, Slow(), start=None)
    me = site.user("req")
    cid = site.submit(me, SAFE)
    assert inside.wait(10)
    for _ in range(100):   # 앞 단계의 저장이 끝날 때까지 기다린다
        c = site.get(me, cid)
        assert c["status"] == "running"
        if c["steps"]["4"] == "running":
            break
        time.sleep(0.02)
    assert c["status"] == "running" and list(c["steps"].values()) == ["done", "done", "done", "running", "pending"]
    assert c["analysis"] and c["assessment"] and c["document"] is None
    site.call(me, "POST", f"/cases/{cid}/retry", code=409)   # 실행 중에는 겹쳐서 실행하지 못한다
    gate.set()
    for _ in range(100):
        if site.get(me, cid)["status"] == "done":
            break
        time.sleep(0.05)
    assert site.get(me, cid)["outcome"] == "auto"
    site.close()


def test_failed_case_can_be_retried_without_leaking_the_error(site):
    me = site.user("req")
    site.llm.fail_on = "Prd"
    cid = site.submit(me, SAFE)
    c = site.get(me, cid)
    assert c["status"] == "failed" and c["steps"]["4"] == "failed" and "일시 오류" not in str(c)
    site.llm.fail_on = None
    site.call(me, "POST", f"/cases/{cid}/retry")
    assert site.get(me, cid)["outcome"] == "auto" and site.llm.calls["Analysis"] == 1


# ── AC-08: 승인 화면에 필요한 내용 ──
def test_reviewer_gets_everything_needed_to_decide(site):
    me, ax = site.user("req"), site.user("ax", ax=1)
    cid = site.submit(me, {**RISKY, "docs": "연락처 010-9876-1234"})
    assert [r["id"] for r in site.call(ax, "GET", "/reviews")] == [cid]
    c = site.get(ax, cid)
    assert c["can_respond"] and c["requester"] == "req" and c["rejudge_left"] == 2 and c["backlog"] is True
    assert "[전화번호]" in c["input"]["docs"] and "9876" not in str(c)
    assert c["grade"] and c["assessment"]["units"][0]["scores"][0]["evidence"] and c["reasons"] and c["notice"] and c["document"]
    assert c["approval_tasks"] == []


def test_stale_screen_is_refused(site):
    me, ax = site.user("req"), site.user("ax", ax=1)
    cid = site.submit(me)
    old = site.get(ax, cid)["checkpoint_id"]
    site.respond(ax, cid, "rejudge", instruction="다시 봐 줘")
    assert site.get(ax, cid)["rejudge_left"] == 1
    site.respond(ax, cid, checkpoint=old, code=409)
    site.respond(ax, cid, "regrade", grade="C", reason="짧음", code=400)
    site.respond(ax, cid)
    site.respond(ax, cid, code=409)
    assert site.app.state.outbox.count() == 1


# ── AC-11, 16: 권한 ──
def test_every_private_api_needs_login(site):
    me = site.user("req")
    cid = site.submit(me)
    paths = [("GET", "/me"), ("GET", "/cases"), ("POST", "/cases"), ("GET", f"/cases/{cid}"), ("POST", f"/cases/{cid}/retry"),
             ("GET", f"/cases/{cid}/download"), ("GET", "/reviews"), ("POST", f"/cases/{cid}/respond"), ("GET", "/outbox"),
             ("GET", "/admin/users"), ("PATCH", "/admin/users/x"), ("POST", "/admin/departments"), ("DELETE", "/admin/departments/x"),
             ("POST", f"/outbox/{cid}/mail"), ("POST", "/me/confirm-mail")]
    routes = {(m, r.path) for r in site.app.routes if getattr(r, "methods", None) and r.path.startswith("/api") for m in r.methods - {"HEAD"}}
    open_to_all = {"/api/health", "/api/departments", "/api/signup", "/api/login", "/api/demo", "/api/logout", "/api/info", "/api/confirm"}
    assert len([1 for _, p in routes if p not in open_to_all]) == len(paths)   # 새 API 를 추가하면 여기도 추가한다
    body = {"title": "a", "problem": "b", "checkpoint_id": "x", "action": "approve", "name": "x"}
    for method, path in paths:
        for token in (None, "wrong"):
            site.call(token, method, path, body if method != "GET" else None, 401)


def test_other_people_cannot_see_or_answer_a_case(site):
    me, other, boss = site.user("req"), site.user("other"), site.user("boss", role="admin")
    cid = site.submit(me)
    for who in (other, boss):   # 관리자도 AX 담당자가 아니면 볼 수 없다
        site.get(who, cid, 404)
        site.call(who, "GET", f"/cases/{cid}/download", code=404)
        site.call(who, "GET", "/reviews", code=403)
        site.respond(who, cid, code=403)
    site.respond(me, cid, code=403)   # 요청자 본인도 AX 담당자가 아니면 응답할 수 없다
    site.call(other, "GET", "/outbox", code=403)
    assert site.app.state.outbox.count() == 0


def test_reviewer_cannot_see_cases_that_never_stopped(site):
    me, ax = site.user("req"), site.user("ax", ax=1)
    site.get(ax, site.submit(me, SAFE), 404)


def test_reviewer_cannot_approve_own_case(site):
    ax, ax2 = site.user("ax", ax=1), site.user("ax2", ax=1)
    cid = site.submit(ax)
    assert not site.get(ax, cid)["can_respond"] and site.call(ax, "GET", "/reviews")[0]["own"]
    site.respond(ax, cid, code=403)
    site.respond(ax2, cid)
    assert site.get(ax, cid)["outcome"] == "approved"


def test_demo_visitors_are_isolated(site):
    a, b = (site.call(None, "POST", "/demo")["token"] for _ in range(2))
    ax, boss = site.user("ax", ax=1), site.user("boss", role="admin")
    cid = site.submit(a)
    for who in (b, ax, boss):
        site.get(who, cid, 404)
    site.respond(b, cid, code=404)
    site.respond(ax, cid, code=404)
    assert site.call(b, "GET", "/reviews") == site.call(ax, "GET", "/reviews") == []
    assert site.get(a, cid)["can_respond"]   # 체험은 한 사람이 두 역할을 한다
    site.respond(a, cid)
    assert len(site.call(a, "GET", "/outbox")) == 1
    assert site.call(b, "GET", "/outbox") == site.call(boss, "GET", "/outbox") == []
    site.call(a, "GET", "/admin/users", code=403)


# ── AC-15: AX 담당자 지정 ──
def test_admin_assigns_and_removes_reviewer_immediately(site):
    boss, me, kim = site.user("boss", role="admin"), site.user("req"), site.user("kim")
    cid = site.submit(me)
    info = site.call(boss, "GET", "/admin/users")
    assert (info["ax_count"], info["stuck"]) == (0, 1)   # 처리할 사람이 없다는 경고
    site.call(kim, "GET", "/reviews", code=403)
    site.call(boss, "PATCH", f"/admin/users/{site.uid('kim')}", {"is_ax": True})
    assert len(site.call(kim, "GET", "/reviews")) == 1   # 다시 로그인하지 않아도 바로 적용
    assert site.call(boss, "GET", "/admin/users")["stuck"] == 0
    site.call(boss, "PATCH", f"/admin/users/{site.uid('kim')}", {"is_ax": False})
    site.respond(kim, cid, code=403)
    assert [r["action"] for r in site.db.all("select * from audit")] == ["user.change"] * 2


def test_admin_rules(site):
    boss, kim = site.user("boss", role="admin"), site.user("kim", ax=1)
    path = f"/admin/users/{site.uid('kim')}"
    site.call(kim, "PATCH", path, {"role": "admin"}, 403)
    site.call(boss, "PATCH", f"/admin/users/{site.uid('boss')}", {"is_ax": True}, 403)   # 본인 권한은 못 바꾼다
    assert site.call(boss, "PATCH", path, {"status": "suspended"})["is_ax"] == 0
    site.call(kim, "GET", "/me", code=401)   # 정지하면 로그인 상태도 바로 끊긴다
    site.login("kim", 403)
    site.call(boss, "PATCH", path, {"is_ax": True}, 400)


def test_signup_needs_approval_and_does_not_reveal_accounts(site):
    boss = site.user("boss", role="admin")
    site.signup("new")
    site.login("new", 403)
    site.call(boss, "PATCH", f"/admin/users/{site.uid('new')}", {"status": "active"})
    assert site.login("new")
    site.signup("new")   # 이미 있는 이메일도 같은 응답이고, 기존 계정은 바뀌지 않는다
    assert site.login("new")
    wrong = [site.client.post("/api/login", json=dict(email=e, password="wrong-password")).json() for e in ("new@example.test", "none@example.test")]
    assert wrong[0] == wrong[1]


def test_passwords_and_tokens_are_not_stored_as_is(site, tmp_path):
    token = site.user("req")
    disk = stored(tmp_path)
    assert b"req@example.test" in disk and PW.encode() not in disk and token.encode() not in disk


# ── 한도와 정리 ──
def test_limits(site, monkeypatch):
    demo = site.call(None, "POST", "/demo")["token"]
    for _ in range(server.LIMIT_DEMO):
        site.submit(demo, SAFE)
    before = dict(site.llm.calls)
    site.call(demo, "POST", "/cases", SAFE, 429)
    site.call(demo, "POST", "/cases", {**SAFE, "problem": "가" * 3001}, 422)
    assert site.llm.calls == before
    site.user("kim")
    for _ in range(10):
        site.client.post("/api/login", json=dict(email="kim@example.test", password="wrong-password"))
    site.login("kim", 429)


def test_someone_else_cannot_lock_my_account(site, monkeypatch):
    monkeypatch.setattr(server, "BEHIND_PROXY", True)
    site.user("kim")

    def login(ip, password):   # X-Forwarded-For 앞쪽은 보낸 사람이 꾸민 값이다
        return site.client.post("/api/login", json=dict(email="kim@example.test", password=password),
                                headers={"X-Forwarded-For": f"1.2.3.4, {ip}"}).status_code
    assert [login("9.9.9.9", "wrong-password") for _ in range(11)][-2:] == [401, 429]
    assert login("9.9.9.9", PW) == 429 and login("8.8.8.8", PW) == 200


def test_deployed_server_refuses_to_start_without_a_database(tmp_path, monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        server.create_app(tmp_path, FakeLLM())


def test_big_requests_and_headers(site):
    me = site.user("req")
    r = site.client.post("/api/cases", content=b"{" + b" " * 500_000, headers={"Authorization": f"Bearer {me}"})
    assert r.status_code == 413
    r = site.client.get("/api/health")
    assert r.headers["x-frame-options"] == "DENY" and r.headers["cache-control"] == "no-store"


def test_restart_resumes_running_cases_keeps_waiting_and_purges_old_demo(tmp_path):
    a = Site(tmp_path, start=lambda work: None)   # 접수만 되고 실행되기 전에 꺼진 서버
    me = a.user("req")
    cid = a.submit(me, SAFE)
    demo = a.call(None, "POST", "/demo")["token"]
    old = a.submit(demo, SAFE)
    a.db.run("update users set created_at = '2020-01-01T00:00:00+00:00' where role = 'demo'")
    a.close()

    b = Site(tmp_path)
    assert b.get(me, cid)["outcome"] == "auto"
    b.call(demo, "GET", "/me", code=401)
    with pytest.raises(KeyError):
        b.app.state.agent.view(old)
    ax = b.user("ax", ax=1)
    waiting = b.submit(me)
    b.close()

    c = Site(tmp_path)
    assert c.get(me, waiting)["status"] == "waiting"
    c.respond(ax, waiting)
    assert c.get(me, waiting)["outcome"] == "approved" and sum(c.llm.calls.values()) == 0
    c.close()
