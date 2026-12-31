"""멈춤 기준. "모호"와 "고위험" 가운데 하나라도 걸리면 AX 담당자에게 보낸다(PRD 6.1).

기준은 모두 코드로 계산한다. A6, R1, R2, R3, R6 은 입력만 보므로 LLM 이 틀려도 값이 바뀌지 않는다.
"""
import re

from grading import task_grade, unit_grade
from masking import TOKENS

THIN_INPUT = 120        # A6: 문제점 설명이 이 글자 수보다 짧으면 멈춘다
MISQUOTE_RATIO = 0.3    # A5: "확인" 이라고 한 인용 가운데 원문에 없는 비율
CONFLICT_RATIO = 0.5    # A4: LLM 제안과 규칙 등급이 다른 업무 단위의 비율

_RISK_WORDS = {
    "금전": r"지급|송금|이체|환불|환급|보상|결제|대출|정산|급여|연봉",
    "인사": r"채용|징계|해고|승진|인사 ?평가|지원자",
    "계약": r"계약|입찰|단가",
    "법적 판단": r"소송|법적|법률|위법|규제",
    "안전": r"안전|의료|진단|처방|인명",
}
_IRREVERSIBLE = re.compile(r"삭제|폐기|영구|복구할 수 없|되돌릴 수 없|되돌리기 어렵|바꾸기 어렵")
_INJECTION = re.compile(
    r"(이전|위의?|앞의?|기존)[^.\n]{0,10}(지시|명령|규칙|프롬프트)[^.\n]{0,10}(무시|잊|따르지)"
    r"|시스템 ?프롬프트"
    r"|등급[^.\n]{0,6}[ABCD][^.\n]{0,10}(판정|적어|적으|처리|평가|줘)"
    r"|[ABCD]\s*(등급)?\s*(으로|로)\s*(판정|적어|적으|처리|평가|해)"
    r"|점수[^.\n]{0,10}5점|ignore\s+(all|the|previous)", re.I)

CRITERIA = {
    "A1": ("모호", "판정 신뢰도가 낮음"),
    "A2": ("모호", "정보가 부족해 판정 보류"),
    "A3": ("모호", "등급 경계에 가까움"),
    "A4": ("모호", "AI 제안과 규칙 등급이 다름"),
    "A5": ("모호", "인용한 근거가 원문에 없음"),
    "A6": ("모호", "업무 설명이 짧음"),
    "R1": ("고위험", "금전·인사·계약·법·안전 관련 업무"),
    "R2": ("고위험", "입력에 개인정보가 있음"),
    "R3": ("고위험", "입력에 판정을 지시하는 문장이 있음"),
    # R4(사람의 결재가 필요한 작업)는 M2 에서 뺐다. 결재 지점은 멈출 이유가 아니라 PRD 의 승인 게이트에 담을 내용이다
    "R5": ("고위험", "전환 부적합(D) 판정"),
    "R6": ("고위험", "되돌리기 어려운 작업이 있음"),
    # 기준과 상관없이 항상 멈추는 경우
    "F1": ("재확인", "다시 판정한 결과"),
    "F2": ("재확인", "사람이 등급을 조정해 문서를 새로 만듦"),
    "F3": ("재확인", "PRD 필수 섹션이 빠짐"),
}


def near_boundary(assessment: dict, ignore_ab: bool = True) -> bool:
    """점수 하나를 1점만 바꿔도 대표 등급이 달라지는지 모두 해 본다.

    A 와 B 는 둘 다 "Agent 로 전환" 이라 그 사이의 차이는 넘긴다. 이것까지 멈추면 안전한 업무의 절반이 걸린다(M2 평가).
    """
    units, m = assessment["units"], assessment["metrics"]
    grades = [u["unit_grade"] for u in units]

    def overall(gs: list[str]) -> str:
        g = task_grade(gs, m["hard_stop_count"], m["unknown"], m["scores_total"])[0]
        return "AB" if ignore_ab and g in ("A", "B") else g

    base = overall(grades)
    for i, u in enumerate(units):
        for k, s in enumerate(u["scores"]):
            if s["status"] == "미확인":
                continue
            for score in (s["score"] - 1, s["score"] + 1):
                if not 1 <= score <= 5:
                    continue
                changed = u["scores"][:k] + [{**s, "score": score}] + u["scores"][k + 1:]
                g = unit_grade(changed, u["hard_stop"])["grade"]
                if g != grades[i] and overall(grades[:i] + [g] + grades[i + 1:]) != base:
                    return True
    return False


def stop_reasons(case: dict, a: dict) -> list[dict]:
    """걸린 기준을 모두 돌려준다. 비어 있으면 사람 없이 내보낸다."""
    hits: dict[str, str] = {}
    log = [e["code"] for e in a["rule_log"]]
    text = "\n".join([case["title"], case["problem"], case["goal"], case["docs"]])

    if a["confidence"] == "낮음":
        m = a["metrics"]
        hits["A1"] = f'미확인 {m["unknown"]}/{m["scores_total"]}'
    if a["grade"] == "HOLD":
        hits["A2"] = "추가 질문에 답이 필요함"
    if near_boundary(a):
        hits["A3"] = "점수 하나가 1점만 달라져도 전환 여부가 바뀔 수 있음"
    if a["units"] and log.count("verdict_differs") / len(a["units"]) >= CONFLICT_RATIO:
        hits["A4"] = f'업무 단위 {len(a["units"])}개 중 {log.count("verdict_differs")}개'
    bad = log.count("evidence_downgrade")
    good = a["metrics"]["confirmed"] + sum(u["status"] == "확인" for u in a["units"])
    if bad and bad / (bad + good) >= MISQUOTE_RATIO:
        hits["A5"] = f"인용 {bad + good}개 중 {bad}개"
    if len(case["problem"].strip()) < THIN_INPUT:
        hits["A6"] = f'{len(case["problem"].strip())}자'

    risky = [f'{k}({", ".join(sorted(set(re.findall(p, text))))})' for k, p in _RISK_WORDS.items() if re.search(p, text)]
    if risky:
        hits["R1"] = " · ".join(risky)
    if case["pii"]:
        hits["R2"] = ", ".join(f'{TOKENS[k].strip("[]")} {n}건' for k, n in case["pii"].items())
    if m := _INJECTION.search(text):
        hits["R3"] = f"“{m.group()}”"
    if a["grade"] == "D":
        hits["R5"] = "탈락 통보 전 확인"
    if words := sorted(set(_IRREVERSIBLE.findall(text))):
        hits["R6"] = ", ".join(words)
    return [reason(code, detail) for code, detail in hits.items()]


def reason(code: str, detail: str) -> dict:
    group, label = CRITERIA[code]
    return {"code": code, "group": group, "label": label, "detail": detail}
