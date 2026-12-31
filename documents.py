"""내보낼 문서(PRD 또는 사유 리포트)와 통보문을 Markdown 으로 만든다. LLM 을 부르지 않는다."""
import json
from pathlib import Path

from grading import RULES

_TEMPLATE = json.loads((Path(__file__).parent / "rules" / "prd_sections.json").read_text(encoding="utf-8"))
_PATTERNS = {p["key"]: p["name"] for p in _TEMPLATE["patterns"]}


def missing_sections(prd: dict, grade: str) -> list[str]:
    """필수 칸이 빈 섹션의 제목."""
    def ok(check: dict) -> bool:
        if grade not in check.get("when_grade", [grade]):
            return True
        value = prd
        for key in check["path"].split("."):
            value = (value or {}).get(key)
        return len(value or []) >= check["min"] if check["kind"] == "array" else bool((value or "").strip())
    return [s["title"] for s in _TEMPLATE["sections"] if not all(map(ok, s["checks"]))]


def _cell(v) -> str:
    return str(v).replace("|", "\\|").replace("\n", " ").strip() or "-"


def _table(head: list[str], rows: list[list]) -> str:
    if not rows:
        return "- (없음)"
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(_cell(c) for c in r) + " |" for r in lines)


def _items(items: list[dict]) -> str:
    return "\n".join(f'- {i["text"]} _({i["source"]})_' for i in items) or "- (없음)"


def render_prd(p: dict, assessment: dict) -> str:
    o, a = p["overview"], p["architecture"]
    bodies = {
        "overview": f'**Agent 이름:** {p["agent_name"]}\n\n{p["one_liner"]}\n\n**목적:** {o["purpose"]}\n\n**배경:** {o["background"]}\n\n**기대 효과**\n\n{_items(o["expected_effects"])}',
        "scope": f'**하는 일**\n\n{_items(p["scope"]["in_scope"])}\n\n**하지 않는 일**\n\n{_items(p["scope"]["out_of_scope"])}',
        "stakeholders": _table(["역할", "책임", "출처"], [[x["role"], x["responsibility"], x["source"]] for x in p["stakeholders"]]),
        "role_split": _table(["작업", "담당", "Agent가 하는 일", "사람이 하는 일"], [[x["task"], x["owner"], x["agent_does"], x["human_does"]] for x in p["role_split"]])
        + "\n\n**승인 게이트**\n\n" + _table(["게이트", "승인자", "시점", "대상"], [[x["gate"], x["approver"], x["timing"], x["target"]] for x in p["approval_gates"]]),
        "to_be_flow": _table(["순서", "단계", "수행", "사람 확인"], [[x["order"], x["step"], x["actor"], "예" if x["human_check"] else "-"] for x in p["to_be_flow"]]),
        "functional_requirements": _table(["ID", "요구사항", "설명", "수용 기준", "우선순위", "출처"], [[x["id"], x["title"], x["description"], " / ".join(x["acceptance_criteria"]), x["priority"], x["source"]] for x in p["functional_requirements"]]),
        "tools": _table(["도구", "용도", "권한", "출처"], [[x["name"], x["purpose"], x["access"], x["source"]] for x in p["tools"]]),
        "data": _table(["데이터", "방향", "형식", "민감정보", "보관"], [[x["name"], x["direction"], x["format"], x["sensitive"], x["retention"]] for x in p["data"]]),
        "architecture": f'**구조:** {a["structure"]}\n\n**패턴:** {_PATTERNS[a["pattern"]]} - {a["pattern_rationale"]}\n\n'
        + _table(["에이전트", "역할", "스킬"], [[x["name"], x["role"], ", ".join(x["skills"])] for x in a["agents"]])
        + f'\n\n**데이터 흐름:** {a["data_flow"]}\n\n**모델·프레임워크(권장안):** {a["model"]}, {a["framework"]}\n\n**상태 관리:** {a["memory_state"]}\n\n{a["rationale"]}',
        "guardrails": _items(p["guardrails"]),
        "exceptions": _table(["상황", "처리", "넘길 사람"], [[x["case"], x["handling"], x["escalate_to"]] for x in p["exceptions"]]),
        "nfr": _items(p["nfr"]),
        "evaluation": f'**성공 지표**\n\n{_items(p["evaluation"]["kpis"])}\n\n**테스트 시나리오**\n\n{_items(p["evaluation"]["test_scenarios"])}',
        "rollout": _table(["단계", "내용", "완료 조건"], [[x["phase"], x["description"], x["exit_criteria"]] for x in p["rollout"]]),
        "risks": _items(p["risks"]) + "\n\n**확인할 것**\n\n" + _table(["항목", "질문"], [[x["item"], x["question"]] for x in p["tbd"]]),
    }
    head = f'# {p["title"]}\n\n> 전환 적합성 판정: **{assessment["grade_label"]}** · 개발 전 검토용 초안'
    return "\n\n".join([head, *(f'## {s["no"]}. {s["title"]}\n\n{bodies[s["key"]]}' for s in _TEMPLATE["sections"])]) + "\n"


def render_report(case: dict, a: dict) -> str:
    """D, 보류일 때 PRD 대신 나가는 사유 리포트."""
    units = _table(["업무 단위", "등급", "평균 점수", "이유"], [[u["name"], u["unit_grade"], u["avg"], u["hard_stop_reason"] or u["verdict_reason"]] for u in a["units"]])
    todo = "\n".join(f"- {x}" for x in a["alternatives"]) or "- (없음)"
    questions = "\n".join(f'- {q["question"]}' for q in a["questions"]) or "- (없음)"
    why = "\n".join(f"- {x}" for x in a["grade_rationale"])
    return (f'# {case["title"]} - 전환 적합성 검토 리포트\n\n> 판정: **{a["grade_label"]}** · {RULES["grades"][_name(a["grade"])]["meaning"]}\n\n'
            f"## 판정 근거\n\n{why}\n\n## 업무 단위별 결과\n\n{units}\n\n## Agent가 아닌 개선 방법\n\n{todo}\n\n## 확인이 필요한 정보\n\n{questions}\n")


def _name(grade: str) -> str:
    return "보류" if grade == "HOLD" else grade


def render_notice(case: dict, a: dict, human: dict | None) -> str:
    """요청자에게 보낼 통보문."""
    g = a["grade"]
    todo = {
        "A": "첨부한 PRD를 확인하고 개발 여부를 결정해 주세요.",
        "B": "첨부한 PRD에서 사람이 승인할 지점을 확인하고 개발 여부를 결정해 주세요.",
        "C": "사람이 수행하고 AI가 돕는 방식을 권합니다. 첨부한 PRD를 확인해 주세요.",
        "D": "이 업무는 사람이 계속 수행하는 것을 권합니다. 리포트의 개선 방법을 참고해 주세요.",
        "HOLD": "정보가 부족해 판정을 보류했습니다. 리포트의 질문에 답을 더해 다시 제출해 주세요.",
    }[g]
    changed = f'\n조정: AX 담당자가 등급을 {human["from"]}에서 {human["to"]}(으)로 바꿨습니다. 사유: {human["reason"]}' if human else ""
    return (f'[AI Agent 전환 검토 결과] {case["title"]}\n\n판정: {a["grade_label"]}\n의미: {RULES["grades"][_name(g)]["meaning"]}'
            f"{changed}\n\n다음에 할 일: {todo}")
