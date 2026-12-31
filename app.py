"""API 서버. 화면(web/)도 함께 내보낸다.

python app.py          http://localhost:8000 에서 실행

권한은 모두 여기서 확인한다. 화면에서 버튼을 숨기는 것은 편의일 뿐이다.
"""
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import quote
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import evaluate
from agent import MAX_REJUDGE, Agent, Conflict, openai_llm
from auth import Auth, AuthError
from db import database_url, now, open_database
from gate import CRITERIA
from grading import RULES
from mailer import STATUS, Mailer, Rejected, from_env
from outbox import Outbox

log = logging.getLogger("app")
ROOT = Path(__file__).parent

# 하루 한도(LLM 비용 보호). 한 번 실행할 때마다 1을 쓴다
LIMIT_TOTAL = int(os.environ.get("LIMIT_TOTAL") or 100)
LIMIT_USER = int(os.environ.get("LIMIT_USER") or 20)
LIMIT_DEMO = int(os.environ.get("LIMIT_DEMO") or 5)
LIMIT_DEMO_IP = int(os.environ.get("LIMIT_DEMO_IP") or 10)
LIMIT_SIGNUP_IP = 10
DEMO_DAYS = 7
MAX_BODY = 400_000   # 가장 큰 요청(고친 문서 6만 자)보다 조금 크게
# 앞단(Render)을 거쳐 들어오는지. 이때만 앞단이 적어 준 접속 주소를 믿는다
BEHIND_PROXY = bool(os.environ.get("RENDER"))

# 다음에 실행할 노드가 어느 STEP 의 일인지
STEP_OF = {"analyze": 2, "assess": 3, "grade": 3, "regrade": 4, "draft_prd": 4, "draft_report": 4}


class SignupIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    name: str = Field(max_length=50)
    department_id: str = Field(max_length=50)


class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class ConfirmIn(BaseModel):
    token: str = Field(max_length=100)
    password: str = Field(max_length=200)


class CaseIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    problem: str = Field(min_length=1, max_length=3000)
    goal: str = Field(default="", max_length=1000)
    docs: str = Field(default="", max_length=10000)


class AnswerIn(BaseModel):
    checkpoint_id: str = Field(max_length=100)
    action: Literal["approve", "edit", "regrade", "rejudge", "reject"]
    notice: str = Field(default="", max_length=5000)
    document: str = Field(default="", max_length=60000)
    grade: str = Field(default="", max_length=10)
    reason: str = Field(default="", max_length=1000)
    instruction: str = Field(default="", max_length=1000)


class UserChangeIn(BaseModel):
    status: Literal["active", "suspended"] | None = None
    role: Literal["user", "admin"] | None = None
    is_ax: bool | None = None


class DepartmentIn(BaseModel):
    name: str = Field(min_length=1, max_length=50)


def ip_of(request: Request) -> str:
    if BEHIND_PROXY:   # X-Forwarded-For 의 앞쪽은 보낸 사람이 꾸밀 수 있어 쓰지 않는다
        return request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", "").split(",")[-1].strip() or "unknown"
    return request.client.host


def create_app(data_dir: str | Path = ROOT / "var", llm=None, start=None, send=None) -> FastAPI:
    """llm, start, send 는 테스트에서 대역을 넣는 자리다. start 를 주지 않으면 뒤에서 실행한다."""
    db, saver = open_database(data_dir)
    outbox = Outbox(db)
    mailer = Mailer(db, outbox, send or from_env(), os.environ.get("SITE_URL") or "http://localhost:8000")

    def notify(case_id: str, info: dict) -> None:
        db.run("update cases set needs_review = 1 where id = ?", case_id)
        mailer.ask_review(case_id, info["title"], info["reasons"])
    agent = Agent(llm or openai_llm(), saver, outbox, notify=notify)
    auth = Auth(db)
    pool = ThreadPoolExecutor(4)

    # ── 실행 ──
    def launcher(case_id: str):
        def safe(work):
            try:
                work()
            except Exception:
                log.exception("건 %s 실행 중 오류", case_id)   # 자세한 내용은 서버 기록에만 남긴다
            if agent.view(case_id)["status"] == "done":
                db.run("update cases set finished = 1 where id = ?", case_id)
                mailer.deliver(case_id)   # 메일이 실패해도 결과는 이미 공개됐다. 실패는 발송함에 남는다
        return start_with(safe)

    def start_with(safe):
        return (lambda work: start(lambda: safe(work))) if start else (lambda work: pool.submit(safe, work))

    def recover() -> None:
        """서버가 꺼지면서 중단된 건을 이어서 실행한다. 사람을 기다리는 건은 그대로 둔다."""
        for row in db.all("select id from cases where finished = 0"):
            if agent.view(row["id"])["status"] == "interrupted":
                agent.run(row["id"], launcher(row["id"]))

    def purge_demo() -> None:
        db.forget_old_usage()
        limit = (datetime.now(timezone.utc) - timedelta(days=DEMO_DAYS)).isoformat(timespec="seconds")
        for user in db.all("select id from users where role = 'demo' and created_at < ?", limit):
            for case in db.all("select id from cases where owner_id = ?", user["id"]):
                saver.delete_thread(case["id"])
                outbox.delete(case["id"])
            for table, column in (("cases", "owner_id"), ("sessions", "user_id"), ("users", "id")):
                db.run(f"delete from {table} where {column} = ?", user["id"])

    def on_start() -> None:
        try:
            purge_demo()
            recover()
            mailer.recover()
        except Exception:
            log.exception("시작 정리 중 오류")

    @asynccontextmanager
    async def lifespan(_):
        # 새 버전을 배포하면 잠깐 두 서버가 함께 돈다. 앞 서버가 하던 일을 끝낼 시간을 준 뒤 이어받는다
        wait = int(os.environ.get("RECOVER_DELAY") or 0)
        timer = threading.Timer(wait, on_start)
        timer.daemon = True
        timer.start() if wait else on_start()
        yield
        timer.cancel()
        pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="AI Agent 전환 검토", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    if origins := [o.strip() for o in (os.environ.get("ALLOWED_ORIGINS") or "").split(",") if o.strip()]:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["Authorization", "Content-Type"])

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if request.method in ("POST", "PATCH", "PUT"):
            size = request.headers.get("content-length", "")
            if "transfer-encoding" in request.headers or (size and (not size.isdigit() or int(size) > MAX_BODY)):
                return JSONResponse({"detail": "보낸 내용이 너무 큽니다"}, 413)
        res = await call_next(request)
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Referrer-Policy"] = "no-referrer"
        res.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api"):
            res.headers["Cache-Control"] = "no-store"
        if BEHIND_PROXY:
            res.headers["Strict-Transport-Security"] = "max-age=31536000"
        return res

    @app.exception_handler(AuthError)
    async def _(_, e: AuthError):
        return JSONResponse({"detail": str(e)}, e.code)

    @app.exception_handler(Conflict)
    async def _(_, e: Conflict):
        return JSONResponse({"detail": str(e)}, 409)

    @app.exception_handler(ValueError)
    async def _(_, e: ValueError):
        return JSONResponse({"detail": str(e)}, 400)

    # ── 권한 ──
    def token_of(authorization: str = Header(default="")) -> str:
        return authorization.removeprefix("Bearer ").strip()

    def me(token: str = Depends(token_of)) -> dict:
        user = auth.user_of(token) if token else None
        if not user:
            raise HTTPException(401, "다시 로그인해 주세요")
        return user

    def admin(user: dict = Depends(me)) -> dict:
        if user["role"] != "admin":
            raise HTTPException(403, "관리자만 할 수 있습니다")
        return user

    def reviewer(user: dict = Depends(me)) -> dict:
        if not (user["is_ax"] or user["role"] == "demo"):
            raise HTTPException(403, "AX 담당자만 할 수 있습니다")
        return user

    def find(case_id: str, user: dict) -> dict:
        """볼 수 있는 건만 돌려준다. 권한이 없으면 없는 건과 같은 응답을 준다."""
        case = db.one("select * from cases where id = ?", case_id)
        if case:
            own = case["owner_id"] == user["id"]
            assigned = user["is_ax"] and case["needs_review"] and not case["demo"]
            if own or assigned:
                return case
        raise HTTPException(404, "없는 건입니다")

    def may_respond(case: dict, user: dict) -> bool:
        if case["demo"]:
            return case["owner_id"] == user["id"]   # 체험은 한 사람이 두 역할을 해 본다
        return bool(user["is_ax"]) and case["owner_id"] != user["id"]

    def spend(user: dict, ip: str) -> None:
        if user["role"] == "demo":
            limits = {f"run:{user['id']}": LIMIT_DEMO, f"run-ip:{ip}": LIMIT_DEMO_IP, "run:total": LIMIT_TOTAL}
        else:
            limits = {f"run:{user['id']}": LIMIT_USER, "run:total": LIMIT_TOTAL}
        if full := db.take(limits):
            raise HTTPException(429, "오늘 서비스 전체의 실행 한도를 다 썼습니다" if full == "run:total" else "오늘 실행할 수 있는 횟수를 다 썼습니다")

    # ── 보여 줄 내용 ──
    def names() -> dict[str, dict]:
        return {u["id"]: u for u in db.all("select u.id, u.name, d.name as department from users u left join departments d on d.id = u.department_id")}

    def brief(case: dict, who: dict[str, dict]) -> dict:
        busy = agent.busy(case["id"])   # 상태보다 먼저 읽는다. 나중에 읽으면 막 끝난 건이 오류로 보일 수 있다
        v = agent.view(case["id"])
        s = v["values"]
        status = "running" if busy else v["status"]
        node = v["next"][0] if v["next"] else None
        current = STEP_OF.get(node, 5) if node else 6
        here = {"waiting": "waiting", "failed": "failed", "interrupted": "failed"}.get(status, "running")
        steps = {n: "done" if n < current else here if n == current else "pending" for n in range(1, 6)}
        owner = who.get(case["owner_id"], {})
        return {
            "id": case["id"], "title": s["case"]["title"], "created_at": case["created_at"], "demo": bool(case["demo"]),
            "requester": owner.get("name", "(알 수 없음)"), "department": owner.get("department"),
            "status": status, "outcome": s.get("outcome"), "steps": steps, "checkpoint_id": v["checkpoint_id"],
            "grade": s["assessment"]["grade"] if steps[3] == "done" else None,
            "grade_label": s["assessment"]["grade_label"] if steps[3] == "done" else None,
            "reasons": s.get("reasons", []) if steps[4] == "done" else [],
            "updated_at": s["history"][-1]["at"], "_s": s}

    def detail(case: dict, user: dict) -> dict:
        who = names()
        out = brief(case, who)
        s = out.pop("_s")
        steps = out["steps"]
        out |= {"own": case["owner_id"] == user["id"], "input": {k: s["case"][k] for k in ("title", "problem", "goal", "docs", "pii")},
                "analysis": s["analysis"] if steps[2] == "done" else None,
                "assessment": s["assessment"] if steps[3] == "done" else None,
                "document": s["document"] if steps[4] == "done" else None,
                "human_grade": s.get("human_grade") if steps[3] == "done" else None,
                "history": [{**h, "by": "시스템" if h["by"] == "system" else who.get(h["by"], {}).get("name", "(알 수 없음)")} for h in s["history"]],
                "published_at": s.get("published_at"), "can_respond": False}
        if out["human_grade"]:
            out["human_grade"] = {k: v for k, v in out["human_grade"].items() if k != "by"}
        if out["status"] == "done":
            out["notice"] = s["notice"] if out["outcome"] != "rejected" else None
            out["reject_reason"] = s.get("answer", {}).get("reason") if out["outcome"] == "rejected" else None
            sent = outbox.get(case["id"])
            out["mail_status"] = STATUS[sent["mail"]] if sent else None
        elif out["status"] == "waiting" and may_respond(case, user):
            out |= {"can_respond": True, "notice": s["notice"], "rejudge_left": max(0, MAX_REJUDGE - s.get("rejudge_count", 0)),
                    "backlog": out["grade"] in ("A", "B", "C"), "mails": will_mail(case),
                    "approval_tasks": [u["name"] for u in s["assessment"]["units"] if u["hard_stop"]]}
        return out

    def will_mail(case: dict) -> bool:
        owner = db.one("select role, status, email_verified from users where id = ?", case["owner_id"])
        return bool(mailer.on and owner and owner["role"] != "demo" and owner["status"] == "active" and owner["email_verified"])

    def rows(cases: list[dict]) -> list[dict]:
        who = names()
        return [{k: v for k, v in brief(c, who).items() if k not in ("_s", "checkpoint_id")} for c in cases]

    # ── 로그인 ──
    @app.get("/api/health")
    def health():
        # 배포 설정이 제대로 들어갔는지 볼 수 있게 한다. 값은 보여 주지 않는다
        return {"ok": True, "store": "postgres" if database_url() else "sqlite", "mail": mailer.on}

    @app.get("/api/departments")
    def departments():
        return db.all("select id, name from departments order by name")

    @app.post("/api/signup")
    def signup(body: SignupIn, request: Request):
        if db.take({f"signup-ip:{ip_of(request)}": LIMIT_SIGNUP_IP}):
            raise HTTPException(429, "오늘은 더 신청할 수 없습니다")
        confirm = auth.signup(body.email, body.password, body.name, body.department_id)
        if not mailer.on:
            return {"message": "가입 신청을 받았습니다. 관리자가 승인하면 로그인할 수 있습니다"}
        # 남의 주소로 계속 신청해 메일을 쏟아붓지 못하게 주소마다 하루 5통까지만 보낸다
        if confirm and not db.take({f"confirm-to:{confirm[0]}": 5}):   # 뒤에서 보낸다. 걸린 시간이나 실패로 이미 가입한 이메일인지 알 수 없게 하기 위해서다
            behind(mailer.confirm, *confirm)
        return {"message": "가입 신청을 받았습니다. 받은 메일을 열어 이메일을 확인해 주세요. 그다음 관리자가 승인하면 로그인할 수 있습니다"}

    def behind(work, *args) -> None:
        def safe():
            try:
                work(*args)
            except Exception as e:
                log.warning("메일 발송 실패: %s %s", type(e).__name__, e if isinstance(e, Rejected) else "")
        start(safe) if start else pool.submit(safe)

    @app.post("/api/confirm")
    def confirm_email(body: ConfirmIn, request: Request):
        auth.confirm(body.token, body.password, ip_of(request))
        return {"message": "이메일을 확인했습니다"}

    @app.post("/api/me/confirm-mail")
    def confirm_again(user: dict = Depends(me)):
        if not mailer.on or not (confirm := auth.confirm_token(user["id"])):
            raise Conflict("확인 메일을 보낼 필요가 없습니다")
        if db.take({f"confirm-mail:{user['id']}": 3}):
            raise HTTPException(429, "확인 메일은 하루에 3번까지 보낼 수 있습니다")
        behind(mailer.confirm, *confirm)
        return {"message": "확인 메일을 보냈습니다"}

    @app.post("/api/login")
    def login(body: LoginIn, request: Request):
        token, user = auth.login(body.email, body.password, ip_of(request))
        return {"token": token, "user": user}

    @app.post("/api/demo")
    def demo(request: Request):
        if db.take({f"demo-ip:{ip_of(request)}": 20}):
            raise HTTPException(429, "오늘은 체험을 더 시작할 수 없습니다")
        purge_demo()
        token, user = auth.demo(DEMO_DAYS)
        return {"token": token, "user": user}

    @app.post("/api/logout")
    def logout(token: str = Depends(token_of)):
        auth.logout(token)
        return {"ok": True}

    @app.get("/api/me")
    def whoami(user: dict = Depends(me)):
        return {**user, "mail_on": mailer.on}

    # ── 요청자 ──
    @app.get("/api/cases")
    def my_cases(user: dict = Depends(me)):
        return rows(db.all("select * from cases where owner_id = ? order by created_at desc limit 50", user["id"]))

    @app.post("/api/cases", status_code=201)
    def create_case(body: CaseIn, request: Request, user: dict = Depends(me)):
        if not (body.title.strip() and body.problem.strip()):
            raise ValueError("업무명과 현재 업무 및 문제점을 입력해 주세요")
        spend(user, ip_of(request))
        case_id = agent.submit(body.title.strip(), body.problem.strip(), body.goal.strip(), body.docs.strip(), user["id"])
        db.run("insert into cases (id, owner_id, demo, created_at) values (?,?,?,?)", case_id, user["id"], int(user["role"] == "demo"), now())
        agent.run(case_id, launcher(case_id))
        return {"id": case_id}

    @app.get("/api/cases/{case_id}")
    def get_case(case_id: str, user: dict = Depends(me)):
        return detail(find(case_id, user), user)

    @app.post("/api/cases/{case_id}/retry")
    def retry(case_id: str, request: Request, user: dict = Depends(me)):
        case = find(case_id, user)
        spend(user, ip_of(request))
        agent.run(case["id"], launcher(case_id))
        return {"ok": True}

    @app.get("/api/cases/{case_id}/download")
    def download(case_id: str, user: dict = Depends(me)):
        """확정된 문서만 내려받을 수 있다."""
        case = find(case_id, user)
        sent = outbox.get(case["id"])
        if not sent:
            raise Conflict("검토가 끝난 문서만 내려받을 수 있습니다")
        return PlainTextResponse(sent["document"], media_type="text/markdown; charset=utf-8",
                                 headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(sent['title'])}.md"})

    # ── AX 담당자 ──
    @app.get("/api/reviews")
    def reviews(user: dict = Depends(reviewer)):
        if user["role"] == "demo":
            cases = db.all("select * from cases where needs_review = 1 and finished = 0 and owner_id = ? order by created_at", user["id"])
        else:
            cases = db.all("select * from cases where needs_review = 1 and finished = 0 and demo = 0 order by created_at")
        mine = {c["id"] for c in cases if not may_respond(c, user)}
        return [{**r, "own": r["id"] in mine} for r in rows(cases) if r["status"] == "waiting"]

    @app.post("/api/cases/{case_id}/respond")
    def respond(case_id: str, body: AnswerIn, request: Request, user: dict = Depends(reviewer)):
        case = find(case_id, user)
        if not may_respond(case, user):
            raise HTTPException(403, "본인이 요청한 건은 승인할 수 없습니다. 다른 AX 담당자가 처리합니다")
        if body.action in ("regrade", "rejudge"):
            spend(user, ip_of(request))
        fields = body.model_dump(exclude={"checkpoint_id", "action"})
        agent.respond(case_id, body.checkpoint_id, body.action, user["id"], start=launcher(case_id), **fields)
        db.audit(user["id"], f"review.{body.action}", case_id)
        return {"ok": True}

    @app.get("/api/outbox")
    def list_outbox(user: dict = Depends(me)):
        if user["role"] == "demo":
            allowed = {c["id"] for c in db.all("select id from cases where owner_id = ?", user["id"])}
        elif user["role"] == "admin" or user["is_ax"]:
            allowed = {c["id"] for c in db.all("select id from cases where demo = 0")}
        else:
            raise HTTPException(403, "AX 담당자와 관리자만 볼 수 있습니다")
        who = names()
        return [{"case_id": r["case_id"], "title": r["title"], "grade": r["grade"], "backlog": bool(r["backlog"]), "mail": r["mail"], "mail_status": STATUS[r["mail"]],
                 "published_at": r["published_at"], "requester": who.get(r["requester_id"], {}).get("name")} for r in outbox.all() if r["case_id"] in allowed]

    @app.post("/api/outbox/{case_id}/mail")
    def resend(case_id: str, user: dict = Depends(me)):
        """실패했거나 나갔는지 알 수 없는 메일을 다시 보낸다."""
        if not (user["role"] == "admin" or user["is_ax"]):
            raise HTTPException(403, "AX 담당자와 관리자만 할 수 있습니다")
        case = db.one("select * from cases where id = ? and demo = 0", case_id)
        sent = case and outbox.get(case_id)
        if not sent:
            raise HTTPException(404, "없는 건입니다")
        if sent["mail"] not in ("failed", "unknown", "off"):
            raise Conflict("다시 보낼 수 없는 상태입니다")
        if not will_mail(case):
            raise Conflict("메일을 보낼 수 없습니다. 메일 설정이 없거나, 요청자가 이메일을 확인하지 않았습니다")
        result = mailer.deliver(case_id, retry=True)
        db.audit(user["id"], "mail.resend", case_id, result)
        return {"mail": result, "mail_status": STATUS[result]}

    # ── 관리자 ──
    @app.get("/api/admin/users")
    def list_users(_: dict = Depends(admin)):
        users = db.all("""select u.id, u.email, u.name, u.department_id, d.name as department, u.role, u.status, u.is_ax, u.email_verified, u.created_at
                          from users u left join departments d on d.id = u.department_id where u.role != 'demo' order by u.created_at desc""")
        ax = {u["id"] for u in users if u["is_ax"] and u["status"] == "active"}
        waiting = db.all("select id, owner_id from cases where needs_review = 1 and finished = 0 and demo = 0")
        stuck = sum(not (ax - {c["owner_id"]}) for c in waiting if agent.view(c["id"])["status"] == "waiting")
        return {"users": users, "ax_count": len(ax), "stuck": stuck, "mail_on": mailer.on}

    @app.patch("/api/admin/users/{user_id}")
    def change_user(user_id: str, body: UserChangeIn, user: dict = Depends(admin)):
        return auth.change(user, user_id, body.status, body.role, body.is_ax, need_verified=mailer.on)

    @app.post("/api/admin/departments", status_code=201)
    def add_department(body: DepartmentIn, user: dict = Depends(admin)):
        name = body.name.strip()
        if not name:
            raise ValueError("부서 이름을 입력해 주세요")
        if not db.run("insert into departments values (?,?) on conflict do nothing", uuid.uuid4().hex, name):
            raise Conflict("이미 있는 부서입니다")
        db.audit(user["id"], "department.add", name)
        return {"ok": True}

    @app.delete("/api/admin/departments/{department_id}")
    def delete_department(department_id: str, user: dict = Depends(admin)):
        if db.one("select 1 from users where department_id = ?", department_id):
            raise Conflict("소속된 사용자가 있어 지울 수 없습니다")
        if not db.run("delete from departments where id = ?", department_id):
            raise HTTPException(404, "없는 부서입니다")
        db.audit(user["id"], "department.delete", department_id)
        return {"ok": True}

    # ── 모두 ──
    @app.get("/api/info")
    def info():
        return {"criteria": {c: {"group": g, "label": label} for c, (g, label) in CRITERIA.items()}, "evaluation": evaluate.summary(),
                "scores": {c["code"]: c["name"] for c in RULES["criteria"]}, "grades": RULES["grade_labels"]}

    if not db.one("select 1 from departments"):   # 첫 가입에 필요한 기본 부서
        for name in ("AX추진팀", "경영지원", "영업", "운영"):
            db.run("insert into departments values (?,?) on conflict do nothing", uuid.uuid4().hex, name)
    if (ROOT / "web").exists():
        app.mount("/", StaticFiles(directory=ROOT / "web", html=True))
    app.state.db, app.state.auth, app.state.agent, app.state.outbox, app.state.saver, app.state.mailer = db, auth, agent, outbox, saver, mailer
    return app


if __name__ == "__main__":
    import uvicorn
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("mailer").setLevel(logging.INFO)
    uvicorn.run(create_app(), host="0.0.0.0" if BEHIND_PROXY else "127.0.0.1", port=int(os.environ.get("PORT") or 8000))
