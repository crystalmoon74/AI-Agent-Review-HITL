import re

import httpx
import pytest

import mailer
from fakes import SAFE
from test_app import PW, RISKY, Site


class Post:
    """메일 서비스 대역."""

    def __init__(self):
        self.sent, self.error = [], None

    def __call__(self, to, subject, text, once):
        if self.error:
            raise self.error
        self.sent.append((to, subject, text, once))

    def to(self, name):
        return [m for m in self.sent if m[0] == f"{name}@example.test"]


@pytest.fixture
def site(tmp_path):
    post = Post()
    s = Site(tmp_path, send=post)
    s.post = post
    yield s
    s.close()


def verified(site, name, **kw):
    token = site.user(name, **kw)
    site.db.run("update users set email_verified = 1 where name = ?", name)
    site.post.sent.clear()
    return token


def token_in(mail):
    return re.search(r"/#/verify/(\S+)", mail[2]).group(1)


# ── AC-19: 결과 메일 ──
def test_result_mail_goes_once_to_the_requester_after_approval(site):
    me, ax = verified(site, "req"), verified(site, "ax", ax=1)
    cid = site.submit(me)
    assert site.post.to("req") == []   # 검토 전에는 보내지 않는다
    assert site.get(ax, cid)["mails"] is True
    site.respond(ax, cid)
    site.respond(ax, cid, code=409)
    site.app.state.mailer.deliver(cid)
    site.app.state.mailer.recover()
    assert len(site.post.to("req")) == 1 and site.get(me, cid)["mail_status"] == "보냄"
    assert RISKY["problem"][:15] not in site.post.to("req")[0][2]   # 업무 설명은 메일에 넣지 않는다


def test_rejected_and_demo_cases_send_nothing(site):
    me, ax = verified(site, "req"), verified(site, "ax", ax=1)
    demo = site.call(None, "POST", "/demo")["token"]
    cid = site.submit(me)
    site.respond(ax, cid, "reject", reason="중복 요청")
    assert site.post.to("req") == []
    before = len(site.post.sent)
    c = site.get(demo, site.submit(demo, SAFE))
    site.submit(demo)   # 체험 건은 진짜 담당자에게도 알리지 않는다
    assert c["mail_status"] == "보내지 않음" and len(site.post.sent) == before


def test_unverified_address_gets_no_result(site):
    me = site.user("req")
    site.post.sent.clear()
    c = site.get(me, site.submit(me, SAFE))
    assert c["outcome"] == "auto" and c["mail_status"] == "보내지 않음" and site.post.sent == []


@pytest.mark.parametrize("error, status", [
    (mailer.Rejected("400"), "실패"), (httpx.ConnectError("x"), "실패"), (httpx.ReadTimeout("x"), "확인 필요"), (RuntimeError("500"), "확인 필요")])
def test_failed_mail_does_not_undo_the_result_and_can_be_resent(site, error, status):
    me, ax, other = verified(site, "req"), verified(site, "ax", ax=1), verified(site, "other")
    site.post.error = error
    cid = site.submit(me, SAFE)
    c = site.get(me, cid)
    assert c["outcome"] == "auto" and c["document"] and c["mail_status"] == status
    site.app.state.mailer.recover()   # 자동으로는 다시 보내지 않는다
    site.post.error = None
    site.call(me, "POST", f"/outbox/{cid}/mail", code=403)
    site.call(other, "POST", f"/outbox/{cid}/mail", code=403)
    assert site.call(ax, "POST", f"/outbox/{cid}/mail")["mail"] == "sent"
    site.call(ax, "POST", f"/outbox/{cid}/mail", code=409)
    assert len(site.post.to("req")) == 1


def test_mail_interrupted_by_shutdown_is_not_sent_twice(site):
    me = verified(site, "req")
    cid = site.submit(me, SAFE)
    for left, expect, count in (("queued", "sent", 2), ("sending", "unknown", 2)):
        site.db.run("update outbox set mail = ? where case_id = ?", left, cid)
        site.app.state.mailer.recover()
        assert site.app.state.outbox.get(cid)["mail"] == expect and len(site.post.to("req")) == count


def test_daily_mail_limit(site, monkeypatch):
    me = verified(site, "req")
    monkeypatch.setattr(mailer, "LIMIT_MAIL", 0)
    assert site.get(me, site.submit(me, SAFE))["mail_status"] == "실패" and site.post.sent == []


# ── AX 담당자 알림 ──
def test_reviewers_are_told_except_the_requester(site):
    ax, _, _ = verified(site, "ax", ax=1), verified(site, "ax2", ax=1), verified(site, "other")
    cid = site.submit(ax, {**RISKY, "title": "제목\r\nBcc: x@example.test"})
    assert [m[0] for m in site.post.sent] == ["ax2@example.test"]
    assert "\n" not in site.post.sent[0][1] and cid in site.post.sent[0][2]


def test_review_waits_even_if_the_notice_fails(site):
    me, _ = verified(site, "req"), verified(site, "ax", ax=1)
    site.post.error = RuntimeError("x")
    assert site.get(me, site.submit(me))["status"] == "waiting"


# ── 이메일 확인 ──
def test_signup_needs_confirmed_email_before_approval(site):
    boss = site.user("boss", role="admin")
    site.signup("new")
    path = f"/admin/users/{site.uid('new')}"
    site.call(boss, "PATCH", path, {"status": "active"}, 400)
    token = token_in(site.post.to("new")[-1])
    site.call(None, "POST", "/confirm", dict(token=token, password="wrong-password"), 400)
    site.call(None, "POST", "/confirm", dict(token="nope", password=PW), 400)
    site.call(None, "POST", "/confirm", dict(token=token, password=PW))
    site.call(None, "POST", "/confirm", dict(token=token, password=PW), 400)   # 한 번만 쓸 수 있다
    site.login("new", 403)   # 확인만으로는 로그인할 수 없다
    assert site.call(boss, "PATCH", path, {"status": "active"})["email_verified"] == 1
    assert site.login("new")


def test_someone_elses_signup_cannot_take_over_my_address(site):
    """남이 내 주소로 먼저 신청해도, 나는 그 계정을 확인해 줄 수 없고 새로 신청할 수 있다."""
    evil = dict(email="me@example.test", password="attacker-password", name="evil", department_id=site.dept)
    site.call(None, "POST", "/signup", evil)
    first = token_in(site.post.to("me")[-1])
    site.call(None, "POST", "/confirm", dict(token=first, password=PW), 400)
    site.signup("me")
    site.call(None, "POST", "/confirm", dict(token=first, password="attacker-password"), 400)
    site.call(None, "POST", "/confirm", dict(token=token_in(site.post.to("me")[-1]), password=PW))
    count = len(site.post.sent)
    site.call(None, "POST", "/signup", evil)   # 확인된 뒤에는 덮어쓸 수 없고 메일도 가지 않는다
    assert site.uid("me") and len(site.post.sent) == count


def test_signup_cannot_flood_one_address(site):
    for _ in range(7):
        site.signup("new")
    assert len(site.post.to("new")) == 5


def test_expired_link_and_stored_tokens(site):
    site.signup("new")
    token = token_in(site.post.to("new")[-1])
    assert token not in str(site.db.all("select * from email_tokens"))
    site.db.run("update email_tokens set expires_at = '2020-01-01T00:00:00+00:00'")
    site.call(None, "POST", "/confirm", dict(token=token, password=PW), 400)


def test_existing_user_can_confirm_later(site):
    me = site.user("req")
    for _ in range(3):
        site.call(me, "POST", "/me/confirm-mail")
    site.call(me, "POST", "/me/confirm-mail", code=429)
    demo = site.call(None, "POST", "/demo")["token"]
    site.call(demo, "POST", "/me/confirm-mail", code=409)


def test_brevo_request(monkeypatch):
    seen = {}

    def post(url, **kw):
        seen.update(kw, url=url)
        return httpx.Response(seen.pop("code", 201), json=seen.pop("body", {}))
    monkeypatch.setattr(httpx, "post", post)
    send = mailer.brevo("key", "from@example.test")
    send("a@example.test", "제목", "본문", "result:1")
    first = seen["json"]
    assert seen["headers"] == {"api-key": "key"} and first["to"] == [{"email": "a@example.test"}]
    send("a@example.test", "제목", "본문", "result:1")
    assert seen["json"]["headers"] == first["headers"]   # 같은 건은 같은 중복 방지 키를 쓴다
    seen.update(code=400, body={"code": "duplicate_parameter"})
    send("a@example.test", "제목", "본문", "result:1")
    seen.update(code=401, body={"code": "unauthorized", "message": "unrecognised IP"})
    with pytest.raises(mailer.Rejected, match="401 unauthorized unrecognised IP"):
        send("a@example.test", "제목", "본문", "result:1")
    seen.update(code=503)
    with pytest.raises(RuntimeError):
        send("a@example.test", "제목", "본문", "result:1")
