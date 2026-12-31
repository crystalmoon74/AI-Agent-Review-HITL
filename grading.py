"""등급 규칙 엔진. 원본 서비스의 supabase/functions/_shared/rules/grading.ts 를 옮긴 것(rules_version grading.v1).

LLM 은 업무 단위별 점수와 근거만 내고, 등급(A/B/C/D/HOLD)과 신뢰도는 이 코드가 계산한다.
경계값과 키워드는 모두 rules/grading_rules.json 에 있다.
"""
import json
import math
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

RULES = json.loads((Path(__file__).parent / "rules" / "grading_rules.json").read_text(encoding="utf-8"))
CODES = [c["code"] for c in RULES["criteria"]]
EPS = 1e-9
LOG_MAX = 100
_DROP = re.compile(r"[\s\"'“”‘’.,·…()\[\]~!?:;\-]")


def norm_text(s) -> str:
    return _DROP.sub("", unicodedata.normalize("NFKC", str(s or ""))).lower()


def evidence_in_source(evidence: str, source_norm: str) -> bool:
    """인용문이 원문에 실제로 있는지 본다. LLM 이 지어낸 근거를 코드로 걸러 내는 자리다."""
    ev = norm_text(evidence)
    if not ev:
        return False
    if ev in source_norm:
        return True
    pieces = [p for p in map(norm_text, re.split(r"…|\.\.\.|/", evidence or "")) if len(p) >= 4]
    return bool(pieces) and all(p in source_norm for p in pieces)


def _similarity(a: str, b: str) -> float:
    if not a and not b:
        return 1.0
    dp = [0] * (len(b) + 1)
    for ca in a:
        prev = 0
        for j, cb in enumerate(b, 1):
            prev, dp[j] = dp[j], prev + 1 if ca == cb else max(dp[j], dp[j - 1])
    return 2 * dp[-1] / (len(a) + len(b))


def _fix2(x: float) -> str:
    return str(Decimal(x).quantize(Decimal("0.01"), ROUND_HALF_UP))


def _round(x: float, digits: int) -> float:
    k = 10 ** digits
    return math.floor(x * k + 0.5) / k


def _cut(s, n: int) -> str:
    t = re.sub(r"[\r\n]+", " ", str(s or ""))
    return t[:n - 1] + "…" if len(t) > n else t


def hard_stop_sources(unit: dict) -> list[str]:
    """LLM 이 Hard-stop 이 아니라고 해도 판단 유형이나 이름이 걸리면 Hard-stop 으로 본다."""
    name, src = unit.get("name") or "", []
    if unit.get("hard_stop_hint") is True:
        src.append("llm")
    if unit.get("decision_type") in RULES["hard_stop_decision_types"]:
        src.append("decision_type")
    if any(k in name for k in RULES["hard_stop_keywords"]) and not any(k in name for k in RULES["hard_stop_exempt_keywords"]):
        src.append("keyword")
    return src


def unit_grade(scores: list[dict], hard_stop: bool) -> dict:
    f = RULES["formula"]["unit"]
    gate = RULES["formula"]["gate_criteria"]
    known = [s for s in scores if s["status"] != "미확인"]
    vals = [s["score"] for s in known]
    avg = sum(vals) / len(vals) if vals else 0.0
    gate_vals = [s["score"] for s in known if s["code"] in gate]
    capped = False
    if len(known) < f["hold_if_known_below"]:
        grade = "HOLD"
    elif avg < f["d_if_avg_below"] - EPS or \
            sum(v <= f["d_gate_low_max_score"] for v in gate_vals) >= f["d_if_gate_low_count_at_least"]:
        grade = "D"
    elif avg >= f["a_if_avg_at_least"] - EPS and min(vals) >= f["a_if_min_at_least"]:
        capped = hard_stop
        grade = f["hard_stop_cap"] if hard_stop else "A"
    elif avg >= f["b_if_avg_at_least"] - EPS and (not gate_vals or min(gate_vals) >= f["b_if_gate_min_at_least"]):
        grade = "B"
    else:
        grade = "C"
    return {"grade": grade, "avg": avg, "capped": capped}


def task_grade(grades: list[str], hard_stops: int, unknown: int, total: int) -> tuple[str, str, list[tuple[str, str]]]:
    """(등급, 규칙 설명, 로그) 를 돌려준다."""
    f = RULES["formula"]["task"]
    if not grades:
        return "HOLD", "업무 단위 없음 → 판정 보류", [("hold_units", "업무 단위 0개")]
    ratio = unknown / total if total else 1.0
    if ratio >= f["hold_if_unknown_ratio_at_least"] - EPS:
        return ("HOLD", f'미확인 비율 {_fix2(ratio)} ≥ {f["hold_if_unknown_ratio_at_least"]} → 판정 보류',
                [("hold_unknown", f"미확인 {unknown}/{total}")])
    hold = grades.count("HOLD") / len(grades)
    if hold >= f["hold_if_hold_unit_share_at_least"] - EPS:
        return ("HOLD", f'판정 보류 단위 비율 {_fix2(hold)} ≥ {f["hold_if_hold_unit_share_at_least"]} → 판정 보류',
                [("hold_units", f'보류 단위 {grades.count("HOLD")}/{len(grades)}')])
    graded = [g for g in grades if g != "HOLD"]
    a, b, d = (graded.count(g) / len(graded) for g in "ABD")
    if d >= f["d_if_d_share_at_least"] - EPS:
        return "D", f'D 단위 비율 {_fix2(d)} ≥ {f["d_if_d_share_at_least"]}', []
    if a >= f["a_if_a_share_at_least"] - EPS and not any(g in f["a_forbidden_unit_grades"] for g in graded):
        if hard_stops:
            cap = f["a_with_hard_stop"]
            return (cap, f'A 단위 비율 {_fix2(a)} ≥ {f["a_if_a_share_at_least"]}이나 Hard-stop 단위 {hard_stops}개 → {cap}',
                    [("a_with_hard_stop", f"A → {cap}")])
        return "A", f'A 단위 비율 {_fix2(a)} ≥ {f["a_if_a_share_at_least"]}, B·D 단위 없음', []
    if a + b >= f["b_if_ab_share_at_least"] - EPS:
        return "B", f'A+B 단위 비율 {_fix2(a + b)} ≥ {f["b_if_ab_share_at_least"]}', []
    return "C", f'A+B 단위 비율 {_fix2(a + b)} < {f["b_if_ab_share_at_least"]} (그 밖)', []


def confidence_of(unknown_ratio: float, estimated_ratio: float) -> str:
    c = RULES["confidence"]
    if unknown_ratio >= c["low_if_unknown_ratio_at_least"] - EPS:
        return "낮음"
    if unknown_ratio >= c["medium_if_unknown_ratio_at_least"] - EPS or \
            estimated_ratio >= c["medium_if_estimated_ratio_at_least"] - EPS:
        return "중간"
    return "높음"


def grade_assessment(output: dict, source: str) -> dict:
    """LLM 출력(units, scores, …)과 원문을 받아 등급이 매겨진 판정서를 만든다."""
    src = norm_text(source)
    log: list[dict] = []

    def add(code: str, where: str, content: str) -> None:
        if len(log) < LOG_MAX:
            log.append({"code": code, "type": _cut(RULES["rule_log_types"].get(code, code), 80),
                        "where": _cut(where, 120), "content": _cut(content, 300)})

    by_no: dict[int, dict] = {}
    for u in output.get("units") or []:
        by_no.setdefault(u["no"], u)
    score_map: dict[int, dict[str, dict]] = {}
    for s in output.get("scores") or []:
        if s["unit"] not in by_no:
            add("orphan_score", f'점수 unit {s["unit"]} · {s["code"]}', f'단위 {s["unit"]}이(가) 없어 버림')
            continue
        score_map.setdefault(s["unit"], {}).setdefault(s["code"], s)

    units, grades, hs_names = [], [], []
    for no, u in by_no.items():
        name = u.get("name") or ""
        where = f"단위 {no}. {name}"
        status, evidence = u.get("status") or "미확인", u.get("evidence") or ""
        if status == "확인" and not evidence_in_source(evidence, src):
            add("evidence_downgrade", where, f'단위 근거: {evidence or "(빈 인용)"}')
            status, evidence = "추정", f"(원문에서 인용 확인 불가) {evidence}".strip()
        scores = []
        for code in CODES:
            s = score_map.get(no, {}).get(code)
            if not s:
                scores.append({"code": code, "score": 0, "status": "미확인", "rationale": "평가 누락 (자동 보완)", "evidence": ""})
                add("missing_criterion", where, code)
                continue
            st, score, ev = s.get("status") or "미확인", int(s.get("score") or 0), s.get("evidence") or ""
            if st == "미확인":
                score = 0
            elif not 1 <= score <= 5:
                add("score_range", f"{where} · {code}", str(s.get("score")))
                score = min(5, max(1, score))
            if st == "확인" and not evidence_in_source(ev, src):
                add("evidence_downgrade", f"{where} · {code}", f'{s.get("rationale") or ""} / 인용: {ev or "(빈 인용)"}')
                st, ev = "추정", ""
            scores.append({"code": code, "score": score, "status": st, "rationale": s.get("rationale") or "", "evidence": ev})

        sources = hard_stop_sources(u)
        hs_reason, verdict = u.get("hard_stop_reason") or "", u.get("verdict") or ""
        if sources:
            hs_names.append(name)
            if "llm" not in sources:
                add("hard_stop_detected", where, "코드 판별: " + "+".join(sources))
            if not hs_reason.strip():
                hs_reason = "승인·결정 성격의 작업 (자동 판별: 사람 확인 필요)"
            allowed = RULES["hard_stop_allowed_verdicts"]
            if verdict not in allowed:
                add("hard_stop_verdict", where, f'{verdict or "(없음)"} → {allowed[0]}')
                verdict = allowed[0]
        ug = unit_grade(scores, bool(sources))
        if ug["capped"]:
            add("unit_hard_stop_cap", where, f'A → {ug["grade"]}')
        suggested = RULES["unit_grade_verdict"].get(ug["grade"], "")
        if suggested and suggested != verdict:
            add("verdict_differs", where, f'판정 제안 {verdict} / 단위 등급 {ug["grade"]}({suggested})')
        grades.append(ug["grade"])
        units.append({**{k: u.get(k) or "" for k in ("trigger", "inputs", "outputs", "decision_type", "systems", "actor", "exceptions", "verdict_reason")},
                      "input_form": u.get("input_form") or "미확인",
                      "no": no, "name": name, "status": status, "evidence": evidence, "scores": scores,
                      "hard_stop": bool(sources), "hard_stop_source": sources, "hard_stop_reason": hs_reason,
                      "verdict": verdict, "unit_grade": ug["grade"], "avg": _round(ug["avg"], 2),
                      "unknown_count": sum(s["status"] == "미확인" for s in scores)})

    statuses = [s["status"] for u in units for s in u["scores"]]
    total, unknown, estimated = len(statuses), statuses.count("미확인"), statuses.count("추정")
    grade, rule, extra = task_grade(grades, len(hs_names), unknown, total)
    for code, content in extra:
        add(code, "종합 판정", content)
    unknown_ratio, estimated_ratio = (unknown / total, estimated / total) if total else (1.0, 0.0)
    confidence = confidence_of(unknown_ratio, estimated_ratio)
    if confidence == "낮음":
        add("confidence_low", "판정 신뢰도", f"미확인 {unknown}/{total}")

    questions: list[dict] = []
    for q in output.get("questions") or []:
        if any(_similarity(norm_text(k["question"]), norm_text(q["question"])) > RULES["questions"]["dedupe_similarity_above"] for k in questions):
            add("question_duplicate", "확인 질문", q["question"])
        else:
            questions.append({"question": q["question"], "reason": q.get("reason") or ""})
    for q in questions[RULES["questions"]["max"]:]:
        add("question_overflow", "확인 질문", q["question"])
    questions = [{"id": f"q{i}", **q} for i, q in enumerate(questions[:RULES["questions"]["max"]], 1)]

    counts = {g: grades.count(g) for g in ("A", "B", "C", "D", "HOLD")}
    label = RULES["grade_labels"][grade]
    values = {"units": len(units), **counts, "rules_version": RULES["rules_version"],
              "hard_stop_count": len(hs_names), "hard_stop_names": f' ({", ".join(hs_names)})' if hs_names else "",
              "grade": label, "rule": rule, "unknown": unknown, "estimated": estimated, "total": total,
              "unknown_pct": int(_round(unknown / total * 100, 0)) if total else 100, "confidence": confidence}
    return {
        "grade": grade, "grade_label": label, "confidence": confidence,
        "agent_name": _cut(output.get("agent_name"), 60), "units": units,
        "metrics": {"units": len(units), "scores_total": total, "unknown": unknown, "estimated": estimated,
                    "confirmed": statuses.count("확인"), "unknown_ratio": _round(unknown_ratio, 4),
                    "estimated_ratio": _round(estimated_ratio, 4), "grade_counts": counts, "hard_stop_count": len(hs_names)},
        "rule_log": log,
        "grade_rationale": [_cut(t.format(**values), 300) for t in RULES["rationale_templates"]],
        **{k: output.get(k) or [] for k in ("hitl_points", "risks", "preconditions", "alternatives")},
        "expected_benefit": output.get("expected_benefit") or "", "questions": questions,
        "rules_version": RULES["rules_version"],
    }
