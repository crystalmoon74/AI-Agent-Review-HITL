"""AI Agent 전환 검토 에이전트. 구조는 PRD 3절을 따른다.

analyze → assess → grade → draft_prd | draft_report → gate → publish
                                                        └→ request_review → review(멈춤)
review → publish | regrade | assess(다시 판정, 2회까지) | drop
"""
import json
import operator
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel

import documents
import schemas
from gate import reason, stop_reasons
from grading import RULES, grade_assessment
from masking import mask
from outbox import Outbox

MODEL = os.environ.get("OPENAI_MODEL") or "gpt-5.6-luna"
MAX_REJUDGE = 2
ACTIONS = ("approve", "edit", "regrade", "rejudge", "reject")
CLOSING = ("D", "HOLD")
LLM = Callable[[type[BaseModel], str, str], dict]   # (출력 칸, system, user) → 채워진 칸


class State(TypedDict, total=False):
    case: dict            # 개인정보를 가린 입력
    analysis: dict
    raw: dict             # LLM 이 준 점수와 근거
    assessment: dict      # 코드가 등급을 매긴 판정서
    human_grade: dict | None
    document: str         # 내보낼 PRD 또는 리포트
    missing: list[str]    # PRD 에서 빠진 필수 섹션
    notice: str           # 요청자에게 보낼 통보문
    reasons: list[dict]   # 멈춘 이유. 비어 있으면 자동 처리
    answer: dict          # AX 담당자의 응답
    instruction: str      # 다시 판정 지시
    rejudge_count: int
    outcome: str          # auto | approved | rejected
    published_at: str
    history: Annotated[list[dict], operator.add]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _log(step: str, text: str, by: str = "system", at: str | None = None) -> list[dict]:
    return [{"at": at or _now(), "by": by, "step": step, "text": text}]


# ── LLM ──────────────────────────────────────────────
def openai_llm(model: str = MODEL) -> LLM:
    from langchain_openai import ChatOpenAI
    chat = ChatOpenAI(model=model, timeout=120, max_retries=3)

    def call(schema: type[BaseModel], system: str, user: str) -> dict:
        out = chat.with_structured_output(schema).invoke([("system", system), ("user", user)])
        if out is None:
            raise RuntimeError("LLM 이 정해진 칸을 채우지 못했습니다")
        return out.model_dump()
    return call


def _load_prompt(name: str) -> tuple[str, str]:
    text = (Path(__file__).parent / "prompts" / f"{name}.md").read_text(encoding="utf-8")
    system, user = text.split("<<<SYSTEM>>>", 1)[1].split("<<<USER>>>", 1)
    return system.strip(), user.strip()


PROMPTS = {n: _load_prompt(n) for n in ("analyze.v1", "assess.v2", "prd.v2")}


def _fill(template: str, values: dict[str, str]) -> str:
    """꺾쇠를 전각으로 바꿔, 입력이 <request> 같은 블록을 닫고 지시문 자리로 나오지 못하게 한다."""
    def value(m: re.Match) -> str:
        return (values[m.group(1)] or "(없음)").replace("<", "＜").replace(">", "＞")
    return re.sub(r"\{\{(\w+)\}\}", value, template)


def _dump(d: dict) -> str:
    return json.dumps(d, ensure_ascii=False)


def _request(case: dict) -> dict[str, str]:
    return {"task_name": case["title"], "problem": case["problem"], "goal": case["goal"], "answers": "", "documents": case["docs"]}


def _source(case: dict) -> str:
    return "\n".join([case["title"], case["problem"], case["goal"], case["docs"]])


# ── 그래프 ────────────────────────────────────────────
def build_graph(llm: LLM, checkpointer, outbox: Outbox, notify: Callable[[str, dict], None] = lambda case_id, info: None):
    def ask(schema: type[BaseModel], prompt: str, values: dict[str, str]) -> dict:
        system, user = PROMPTS[prompt]
        return llm(schema, _fill(system, values), _fill(user, values))

    def analyze(s: State) -> dict:
        out = ask(schemas.Analysis, "analyze.v1", _request(s["case"]))
        return {"analysis": out, "history": _log("analyze", "업무 분석 완료")}

    def assess(s: State) -> dict:
        out = ask(schemas.Assessment, "assess.v2", {
            **_request(s["case"]), "analysis": _dump(s["analysis"]), "instruction": s.get("instruction", "")})
        return {"raw": out, "history": _log("assess", "업무 단위별 점수와 근거 작성")}

    def grade(s: State) -> dict:
        a = grade_assessment(s["raw"], _source(s["case"]))
        return {"assessment": a, "human_grade": None, "history": _log("grade", f'규칙으로 등급 계산: {a["grade_label"]}')}

    def draft_prd(s: State) -> dict:
        case, a = s["case"], s["assessment"]
        info = RULES["grades"][a["grade"]]
        judged = {k: a[k] for k in ("grade_label", "confidence", "units", "hitl_points", "risks", "preconditions", "expected_benefit", "questions")}
        prd = ask(schemas.Prd, "prd.v2", {
            **_request(case), "output_scope": "15개 섹션 전체를 작성한다.", "grade": a["grade"], "grade_label": a["grade_label"],
            "prd_type": info["prd"], "prd_focus": info["prd_focus"], "doc_names": "참고 텍스트" if case["docs"] else "(제출 문서 없음)",
            "pattern_hint": "", "analysis": _dump(s["analysis"]), "assessment": _dump(judged), "instruction": s.get("instruction", "")})
        return {"document": documents.render_prd(prd, a), "missing": documents.missing_sections(prd, a["grade"]),
                "notice": documents.render_notice(case, a, s.get("human_grade")), "history": _log("draft_prd", "PRD 작성")}

    def draft_report(s: State) -> dict:
        case, a = s["case"], s["assessment"]
        return {"document": documents.render_report(case, a), "missing": [],
                "notice": documents.render_notice(case, a, s.get("human_grade")), "history": _log("draft_report", "사유 리포트 작성")}

    def gate(s: State) -> dict:
        found = stop_reasons(s["case"], s["assessment"])
        if n := s.get("rejudge_count", 0):
            found.append(reason("F1", f"{n}번째"))
        if h := s.get("human_grade"):
            found.append(reason("F2", f'{h["from"]} → {h["to"]}'))
        if s["missing"]:
            found.append(reason("F3", ", ".join(s["missing"])))
        text = "멈춤: " + ", ".join(r["label"] for r in found) if found else "걸린 기준 없음. 자동으로 내보냄"
        return {"reasons": found, "history": _log("gate", text)}

    def request_review(s: State) -> dict:
        """알림은 review 밖에 둔다. review 는 이어 갈 때 처음부터 다시 실행되기 때문이다."""
        try:
            notify(s["case"]["id"], {"title": s["case"]["title"], "reasons": s["reasons"]})
            text = "AX 담당자에게 검토 요청"
        except Exception as e:   # 알림이 실패해도 건은 대기함에 보이므로 멈추지 않는다
            text = f"검토 요청 알림 실패({type(e).__name__}). 대기함에는 표시됨"
        return {"history": _log("request_review", text)}

    def review(s: State) -> dict:
        """사람 확인. LLM 호출도 발송도 하지 않는다."""
        answer = interrupt({"case_id": s["case"]["id"], "reasons": s["reasons"]})
        action, count = answer["action"], s.get("rejudge_count", 0)
        update: dict = {"answer": answer}
        text = {"approve": "승인", "edit": "수정 후 승인", "regrade": f'등급 조정: {answer.get("grade")} ({answer.get("reason")})',
                "rejudge": f'다시 판정: {answer.get("instruction")}', "reject": f'반려: {answer.get("reason")}'}[action]
        if action == "edit":
            update |= {k: answer[k] for k in ("notice", "document") if answer.get(k)}
        elif action == "rejudge":
            update["rejudge_count"] = count + 1
            if count < MAX_REJUDGE:
                update["instruction"] = answer["instruction"]
            else:
                text = f"다시 판정 {MAX_REJUDGE}회를 넘어 반려"
        return {**update, "history": _log("review", text, answer["by"], answer["at"])}

    def after_review(s: State) -> str:
        action = s["answer"]["action"]
        if action in ("approve", "edit"):
            return "publish"
        if action == "regrade":
            return "regrade"
        if action == "rejudge" and s["rejudge_count"] <= MAX_REJUDGE:
            return "assess"
        return "drop"

    def regrade(s: State) -> dict:
        a, to = s["assessment"], s["answer"]["grade"]
        first = (s.get("human_grade") or {}).get("from", a["grade"])
        return {"assessment": {**a, "grade": to, "grade_label": RULES["grade_labels"][to]},
                "human_grade": {"from": first, "to": to, "reason": s["answer"]["reason"], "by": s["answer"]["by"]},
                "history": _log("regrade", "조정한 등급으로 문서를 다시 만듦")}

    def publish(s: State) -> dict:
        """되돌릴 수 없는 단계. 결과가 요청자와 백로그로 나간다."""
        case = s["case"]
        sent = outbox.publish(case["id"], case["requester_id"], case["title"], s["assessment"]["grade"], s["notice"], s["document"])
        auto = not s["reasons"]
        return {"outcome": "auto" if auto else "approved", "published_at": sent["published_at"],
                "history": _log("publish", "자동으로 내보냄" if auto else "승인을 받아 내보냄")}

    def drop(s: State) -> dict:
        return {"outcome": "rejected", "history": _log("drop", "내보내지 않고 끝냄")}

    def by_grade(s: State) -> str:
        return "draft_report" if s["assessment"]["grade"] in CLOSING else "draft_prd"

    g = StateGraph(State)
    for node in (analyze, assess, grade, draft_prd, draft_report, gate, request_review, review, regrade, publish, drop):
        g.add_node(node.__name__, node)
    g.add_edge(START, "analyze")
    g.add_edge("analyze", "assess")
    g.add_edge("assess", "grade")
    g.add_conditional_edges("grade", by_grade, ["draft_prd", "draft_report"])
    g.add_conditional_edges("regrade", by_grade, ["draft_prd", "draft_report"])
    g.add_edge("draft_prd", "gate")
    g.add_edge("draft_report", "gate")
    g.add_conditional_edges("gate", lambda s: "request_review" if s["reasons"] else "publish", ["request_review", "publish"])
    g.add_edge("request_review", "review")
    g.add_conditional_edges("review", after_review, ["publish", "regrade", "assess", "drop"])
    g.add_edge("publish", END)
    g.add_edge("drop", END)
    return g.compile(checkpointer=checkpointer)


# ── 바깥에서 쓰는 함수 ─────────────────────────────────
class Conflict(Exception):
    """이미 처리됐거나, 담당자가 본 뒤 내용이 바뀐 건."""


class Agent:
    def __init__(self, llm: LLM, checkpointer, outbox: Outbox, notify=lambda case_id, info: None):
        self.graph = build_graph(llm, checkpointer, outbox, notify)
        self._busy: set[str] = set()
        self._lock = threading.Lock()

    @staticmethod
    def _config(case_id: str) -> dict:
        return {"configurable": {"thread_id": case_id}}

    def submit(self, title: str, problem: str, goal: str = "", docs: str = "", requester_id: str = "local") -> str:
        """개인정보를 가린 뒤 접수만 한다. 실행은 run() 이 한다. 접수 직후 프로그램이 꺼져도 건은 남는다."""
        found: dict[str, int] = {}
        clean = {}
        for key, text in {"title": title, "problem": problem, "goal": goal, "docs": docs}.items():
            clean[key], counts = mask(text)
            for k, n in counts.items():
                found[k] = found.get(k, 0) + n
        case_id = uuid.uuid4().hex
        case = {"id": case_id, "requester_id": requester_id, "submitted_at": _now(), "pii": found, **clean}
        self.graph.update_state(self._config(case_id), {"case": case, "history": _log("submit", "접수")}, as_node=START)
        return case_id

    def run(self, case_id: str, start: Callable[[Callable], None] | None = None) -> dict:
        """접수된 건을 실행하거나, 오류나 종료로 중단된 건을 마지막으로 끝난 노드 다음부터 이어 간다."""
        def check(now: dict):
            if now["status"] not in ("interrupted", "failed"):
                raise Conflict("이어서 실행할 단계가 없습니다")
        return self._go(case_id, check, None, start)

    def respond(self, case_id: str, checkpoint_id: str, action: str, by: str,
                start: Callable[[Callable], None] | None = None, **fields: str) -> dict:
        """AX 담당자의 응답으로 멈춘 자리부터 이어 간다. checkpoint_id 는 담당자가 본 화면의 번호다."""
        answer = _check_answer(action, fields)

        def check(now: dict):
            if now["status"] != "waiting" or now["checkpoint_id"] != checkpoint_id:
                raise Conflict("이미 처리됐거나 내용이 바뀐 건입니다. 새로고침해 주세요")
            if action == "regrade" and answer["grade"] == now["values"]["assessment"]["grade"]:
                raise ValueError("지금과 다른 등급을 골라 주세요. 그대로 두려면 승인하면 됩니다")
        return self._go(case_id, check, Command(resume={**answer, "by": by, "at": _now()}), start)

    def _go(self, case_id: str, check: Callable[[dict], None], value, start) -> dict:
        """한 건을 동시에 두 번 실행하지 못하게 잡아 두고, 확인한 뒤 실행한다. start 를 주면 뒤에서 실행한다."""
        with self._lock:
            if case_id in self._busy:
                raise Conflict("처리 중인 건입니다")
            self._busy.add(case_id)

        def work():
            try:
                self.graph.invoke(value, self._config(case_id))
            finally:
                self._release(case_id)
        try:
            check(self.view(case_id))
            if start:
                start(work)
        except BaseException:
            self._release(case_id)
            raise
        if not start:
            work()
        return self.view(case_id)

    def _release(self, case_id: str) -> None:
        with self._lock:
            self._busy.discard(case_id)

    def busy(self, case_id: str) -> bool:
        with self._lock:
            return case_id in self._busy

    def view(self, case_id: str) -> dict:
        snap = self.graph.get_state(self._config(case_id))
        if not snap.values:
            raise KeyError(case_id)
        error = next((str(t.error) for t in snap.tasks if t.error), None)
        # 노드는 끝났지만 다음 체크포인트를 쓰기 전이면 next 는 비고 tasks 에만 남는다. 끝난 것이 아니다
        pending = list(snap.next) or [t.name for t in snap.tasks]
        if not pending:
            status = "done"
        elif any(t.interrupts for t in snap.tasks):
            status = "waiting"
        else:
            status = "failed" if error else "interrupted"
        return {"case_id": case_id, "checkpoint_id": snap.config["configurable"]["checkpoint_id"], "status": status,
                "next": pending, "error": error, "values": snap.values}


def _check_answer(action: str, fields: dict[str, str]) -> dict:
    """그래프에 넣기 전에 응답을 확인한다. 담당자가 쓴 글도 저장되고 나가므로 개인정보를 가린다."""
    if action not in ACTIONS:
        raise ValueError("알 수 없는 응답입니다")
    f = {k: mask(v)[0].strip() for k, v in fields.items() if v}
    if action == "edit" and not (f.get("notice") or f.get("document")):
        raise ValueError("고친 통보문이나 문서를 넣어 주세요")
    if action == "regrade":
        if f.get("grade") not in RULES["grade_labels"]:
            raise ValueError("바꿀 등급을 골라 주세요")
        if len(f.get("reason", "")) < 10:
            raise ValueError("조정 사유를 10자 이상 적어 주세요")
    if action == "rejudge" and not f.get("instruction"):
        raise ValueError("다시 판정할 때 AI에게 줄 지시를 적어 주세요")
    if action == "reject" and not f.get("reason"):
        raise ValueError("반려 사유를 적어 주세요")
    return {"action": action, **f}
