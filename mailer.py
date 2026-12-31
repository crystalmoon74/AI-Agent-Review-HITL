"""이메일 발송(Brevo HTTPS API). 확인을 마친 주소로만 보낸다.

BREVO_API_KEY 와 MAIL_FROM 이 없으면 아무것도 보내지 않고, 결과는 화면과 발송함에만 보인다.
본문에는 업무 설명이나 PRD 를 넣지 않는다. 자세한 내용은 로그인해서 본다.
"""
import logging
import os
import re
import uuid
from typing import Callable

import httpx

from grading import RULES
from outbox import Outbox

log = logging.getLogger("mailer")
LIMIT_MAIL = int(os.environ.get("LIMIT_MAIL") or 200)   # 하루 전체. Brevo 무료 한도 300통보다 낮게 둔다
APP = "AI Agent 전환 검토"
STATUS = {"off": "보내지 않음", "queued": "보낼 예정", "sending": "보내는 중", "sent": "보냄", "failed": "실패", "unknown": "확인 필요"}
Send = Callable[[str, str, str, str], None]   # (받는 사람, 제목, 본문, 중복 방지 키)


class Rejected(Exception):
    """메일 서비스가 받지 않았다. 나가지 않은 것이 확실하므로 다시 보내도 된다."""


def brevo(key: str, sender: str) -> Send:
    def send(to: str, subject: str, text: str, once: str) -> None:
        res = httpx.post("https://api.brevo.com/v3/smtp/email", timeout=15, headers={"api-key": key}, json={
            "sender": {"name": APP, "email": sender}, "to": [{"email": to}], "subject": subject, "textContent": text,
            "headers": {"idempotencyKey": str(uuid.uuid5(uuid.NAMESPACE_URL, once))}})
        if res.status_code >= 500:
            raise RuntimeError(f"메일 서비스 오류 {res.status_code}")
        if res.status_code >= 400:
            body = res.json() if "json" in res.headers.get("content-type", "") else {}
            code = body.get("code", "")
            if code not in ("duplicate_parameter", "duplicate_request"):   # 이미 받은 요청이면 나간 것이다
                raise Rejected(f"{res.status_code} {code} {str(body.get('message', ''))[:300]}")   # 서버 기록에만 남는다
    return send


def from_env() -> Send | None:
    key, sender = os.environ.get("BREVO_API_KEY"), os.environ.get("MAIL_FROM")
    return brevo(key, sender) if key and sender else None


def _line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:100]


class Mailer:
    def __init__(self, db, outbox: Outbox, send: Send | None, site: str):
        self.db, self.outbox, self._send, self.site = db, outbox, send, site.rstrip("/")

    @property
    def on(self) -> bool:
        return self._send is not None

    def _post(self, to: str, subject: str, text: str, once: str) -> None:
        if self.db.take({"mail:total": LIMIT_MAIL}):
            raise Rejected("하루 발송 한도")
        self._send(to, f"[{APP}] {_line(subject)}", text, once)
        log.info("메일 서비스가 받음: %s", once.split(":")[0])   # 받는 사람과 토큰은 남기지 않는다

    # ── 이메일 확인 ──
    def confirm(self, to: str, token: str) -> None:
        self._post(to, "이메일 확인", f"아래 주소를 열고 가입할 때 정한 비밀번호를 넣으면 이메일 확인이 끝납니다. 24시간 동안 쓸 수 있습니다.\n\n"
                   f"{self.site}/#/verify/{token}\n\n가입한 적이 없다면 이 메일을 무시해 주세요.", f"confirm:{token}")

    # ── 결과 ──
    def deliver(self, case_id: str, retry: bool = False) -> str:
        """발송함에 있는 결과를 요청자에게 한 번 보낸다. 먼저 '보내는 중'으로 바꾼 쪽만 보낸다."""
        row = self.outbox.get(case_id)
        user = row and self.db.one("select email, role, status, email_verified from users where id = ?", row["requester_id"])
        if not row:
            return "off"
        before = ("failed", "unknown", "off") if retry else ("queued",)
        if not (self.on and user and user["role"] != "demo" and user["status"] == "active" and user["email_verified"]):
            self.outbox.move(case_id, ("queued",), "off")
            return self.outbox.get(case_id)["mail"]
        if not self.outbox.move(case_id, before, "sending"):
            return self.outbox.get(case_id)["mail"]
        after = "sent"
        try:
            self._post(user["email"], f'검토 결과: {row["title"]}',
                       f'요청하신 업무의 검토가 끝났습니다.\n\n업무: {_line(row["title"])}\n판정: {RULES["grade_labels"][row["grade"]]}\n\n'
                       f'이유와 문서는 로그인해서 볼 수 있습니다.\n{self.site}/#/case/{case_id}/5', f"result:{case_id}")
        except (Rejected, httpx.ConnectError) as e:
            log.warning("건 %s 메일 실패: %s", case_id, e)
            after = "failed"
        except Exception as e:   # 시간 초과 등. 나갔는지 알 수 없으므로 자동으로 다시 보내지 않는다
            log.warning("건 %s 메일 결과를 알 수 없음: %s", case_id, type(e).__name__)
            after = "unknown"
        self.outbox.move(case_id, ("sending",), after)
        return after

    def recover(self) -> None:
        """서버가 꺼지기 전에 못 보낸 것은 보내고, 보내던 중에 꺼진 것은 사람이 확인하게 남긴다."""
        for row in self.db.all("select case_id, mail from outbox where mail in ('queued', 'sending')"):
            if row["mail"] == "sending":
                self.outbox.move(row["case_id"], ("sending",), "unknown")
            else:
                self.deliver(row["case_id"])

    # ── AX 담당자 알림 ──
    def ask_review(self, case_id: str, title: str, reasons: list[dict]) -> int:
        """처리할 수 있는 AX 담당자에게 알린다. 보낸 수를 돌려준다."""
        case = self.db.one("select owner_id, demo from cases where id = ?", case_id)
        if not self.on or not case or case["demo"]:
            return 0
        sent = 0
        for u in self.db.all("select id, email from users where is_ax = 1 and status = 'active' and email_verified = 1 and id != ?", case["owner_id"]):
            try:
                self._post(u["email"], f"검토 요청: {title}", f"사람의 확인이 필요한 건이 있습니다.\n\n업무: {_line(title)}\n멈춘 이유: "
                           f'{", ".join(r["label"] for r in reasons)}\n\n{self.site}/#/review/{case_id}', f"review:{case_id}:{u['id']}:{uuid.uuid4()}")
                sent += 1
            except Exception as e:   # 한 사람에게 실패해도 나머지에게는 보낸다. 대기함에는 그대로 보인다
                log.warning("건 %s 검토 알림 실패: %s %s", case_id, type(e).__name__, e if isinstance(e, Rejected) else "")
        return sent
