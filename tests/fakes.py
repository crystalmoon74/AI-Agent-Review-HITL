"""LLM 을 부르지 않는 테스트용 대역. 호출 횟수를 세고, 받은 프롬프트를 남긴다."""
import json
import os
import schemas
from grading import CODES

SAFE = dict(
    title="주간 판매 실적 취합",
    problem="영업지원팀 담당자 1명이 매주 월요일에 판매 시스템 3곳에서 실적 파일을 내려받아 하나로 합치고 정해진 서식의 실적표를 만들어 사내 대시보드에 올린다. "
            "매주 같은 순서로 하는 작업인데 3시간이 걸리고, 새 상품 코드가 섞이면 합계가 틀려 다시 작업한다. 잘못 올려도 바로 고칠 수 있다.",
    goal="자동으로 취합하고 싶다.")
QUOTE = "매주 같은 순서로 하는 작업"


def assessment(score=5, names=("자료 내려받기", "서식 맞추기", "대시보드 게시"), verdict="Agent 수행", hint=False, status="확인", quote=QUOTE):
    unit = dict(trigger="매주", inputs="파일", input_form="디지털 정형", outputs="표", decision_type="단순 처리", systems="판매 시스템", actor="담당자",
                exceptions="없음", status=status, evidence=quote, hard_stop_hint=hint, hard_stop_reason="", verdict=verdict, verdict_reason="규칙적")
    out = dict(agent_name="실적 취합 Agent", units=[dict(unit, no=i, name=n) for i, n in enumerate(names, 1)],
               scores=[dict(unit=i, code=c, score=score, status=status, rationale="규칙적", evidence=quote) for i in range(1, len(names) + 1) for c in CODES],
               hitl_points=[], risks=["새 코드"], preconditions=[], alternatives=["서식 통일"], expected_benefit="시간 절감",
               questions=[dict(question="처리 건수는 얼마인가요?", reason="빈도 확인")])
    return schemas.Assessment.model_validate(out).model_dump()


def _analysis():
    f = dict(content="내용", tag="확인", evidence=QUOTE, source_doc="")
    return dict(summary="요약", task_purpose=f, as_is=[dict(order=1, step="내려받기", actor="담당자", system="판매", tag="확인", evidence=QUOTE, source_doc="")],
                problems=[f], goals=[f], expected_effects=[], reference_findings=[], confirmed_categories=[], questions=[], unconfirmed=[], analysis_basis="입력")


def _prd(n, risks):
    i = [dict(text="항목", source="AI 제안")]
    return dict(title=f"PRD {n}번째", agent_name="Agent", one_liner="한 줄", overview=dict(purpose="p", background="b", expected_effects=i),
                scope=dict(in_scope=i, out_of_scope=i), stakeholders=[dict(role="r", responsibility="x|y", source="TBD")],
                role_split=[dict(task="t", owner="Agent 수행", agent_does="a", human_does="-")],
                approval_gates=[dict(gate="g", approver="팀장", timing="t", target="x")],
                to_be_flow=[dict(order=k, step="s", actor="Agent", human_check=False) for k in (1, 2)],
                functional_requirements=[dict(id=f"FR-0{k}", title="t", description="d", acceptance_criteria=["c"], priority="Must", source="AI 제안") for k in (1, 2, 3)],
                tools=[dict(name="t", purpose="p", access="읽기", source="TBD")], data=[dict(name="d", direction="입력", format="csv", sensitive="아니오", retention="1년")],
                architecture=dict(structure="단일", pattern="pipeline", pattern_rationale="순차", agents=[dict(name="a", role="r", skills=["s"])], data_flow="f",
                                  model="m", framework="f", memory_state="s", rationale="권장"),
                guardrails=i, exceptions=[dict(case="c", handling="h", escalate_to="담당자")], nfr=i, evaluation=dict(kpis=i, test_scenarios=i),
                rollout=[dict(phase="1", description="d", exit_criteria="e")], risks=i if risks else [], tbd=[])


class FakeLLM:
    def __init__(self, *assessments, prd_risks=True, gates=True):
        self.assessments = list(assessments) or [assessment()]
        self.prd_risks, self.gates = prd_risks, gates
        self.calls = {"Analysis": 0, "Assessment": 0, "Prd": 0}
        self.prompts = []
        self.fail_on = None

    def __call__(self, schema, system, user):
        name = schema.__name__
        if self.fail_on == name:
            raise RuntimeError("일시 오류")
        self.calls[name] += 1
        self.prompts.append((name, system, user))
        if name == "Analysis":
            out = _analysis()
        elif name == "Assessment":
            out = self.assessments[min(self.calls[name], len(self.assessments)) - 1]
        else:
            out = _prd(self.calls[name], self.prd_risks)
            out["approval_gates"] = out["approval_gates"] if self.gates else []
        return schema.model_validate(out).model_dump()


def stored(folder) -> bytes:
    """저장소에 실제로 남은 내용 전체. 새면 안 되는 값이 있는지 찾을 때 쓴다."""
    if not (url := os.environ.get("DATABASE_URL")):
        return b"".join(p.read_bytes() for p in folder.iterdir())
    import psycopg
    out = []
    with psycopg.connect(url) as conn:
        for (table,) in conn.execute("select tablename from pg_tables where schemaname = 'public'").fetchall():
            for row in conn.execute(f"select * from {table}").fetchall():
                out += [v if isinstance(v, bytes) else json.dumps(v, ensure_ascii=False, default=str).encode() for v in row]
    return b" ".join(out)
