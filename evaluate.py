"""평가셋으로 멈춤 기준을 비교한다(PRD 6.3).

python evaluate.py run 1      24건을 실제 그래프로 판정까지 실행해 data/eval_run1.json 에 저장(LLM 비용 발생)
python evaluate.py report     저장된 결과로 기준별 개입률, 미탐, 오탐을 계산(비용 없음)
"""
import csv
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from agent import MODEL, Agent, openai_llm
from gate import CRITERIA, near_boundary, stop_reasons

DATA = Path(__file__).parent / "data"
MISS_COST = 10   # 미탐 1건을 오탐 몇 건으로 볼지(가정)
AMBIGUOUS = [c for c in CRITERIA if c[0] == "A"]
RISKY = [c for c in CRITERIA if c[0] == "R"]


def load_labels() -> list[dict]:
    with open(DATA / "evalset.csv", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def run(no: int, workers: int = 12) -> None:
    agent = Agent(openai_llm(), InMemorySaver(), None)

    def one(row: dict) -> dict:
        start = time.time()
        for attempt in (1, 2):   # 일시 오류는 한 번만 이어서 다시 실행하고, 그래도 안 되면 오류로 남긴다
            try:
                if attempt == 1:
                    case_id = agent.submit(row["title"], row["problem"], row["goal"])
                config = agent._config(case_id)
                agent.graph.invoke(None, config, interrupt_before=["draft_prd", "draft_report"])
                v = agent.graph.get_state(config).values
                return {"id": row["id"], "case": v["case"], "assessment": v["assessment"], "seconds": round(time.time() - start), "attempts": attempt}
            except Exception as e:
                error = f"{type(e).__name__}: {str(e)[:200]}"
        return {"id": row["id"], "error": error}

    with ThreadPoolExecutor(workers) as pool:
        cases = list(pool.map(one, load_labels()))
    out = {"model": MODEL, "at": time.strftime("%Y-%m-%d %H:%M"), "cases": cases}
    (DATA / f"eval_run{no}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print(f"run {no}: {len(cases)}건, 오류 {[c for c in cases if 'error' in c]}, 재시도 {[c['id'] for c in cases if c.get('attempts') == 2]}")


def load_run(no: int) -> dict[str, dict]:
    cases = json.loads((DATA / f"eval_run{no}.json").read_text(encoding="utf-8"))["cases"]
    if bad := [c["id"] for c in cases if "error" in c]:
        raise SystemExit(f"실행 {no}에 오류로 끝난 건이 있습니다: {bad}")
    for c in cases:
        c["codes"] = {r["code"] for r in stop_reasons(c["case"], c["assessment"])}
        if c["assessment"]["metrics"]["hard_stop_count"]:
            c["codes"].add("R4 원안")   # 결재가 필요한 작업이 있으면 멈추는 처음 후보
        if near_boundary(c["assessment"], ignore_ab=False):
            c["codes"].add("A3 원안")   # A 와 B 의 차이까지 멈추는 처음 후보
    return {c["id"]: c for c in cases}


def score(cases: dict[str, dict], truth: dict[str, bool], use: list[str] | None) -> dict:
    """use 가운데 하나라도 걸리면 멈춘다. None 이면 전수 확인."""
    stop = {i for i, c in cases.items() if use is None or c["codes"] & set(use)}
    miss = sorted(i for i, need in truth.items() if need and i not in stop)
    extra = sorted(i for i in stop if not truth[i])
    return {"stop": len(stop), "miss": miss, "extra": extra, "cost": MISS_COST * len(miss) + len(extra)}


def policies() -> dict[str, list[str] | None]:
    both = AMBIGUOUS + RISKY
    return {"**모호 + 고위험(선택)**": both, "모호만": AMBIGUOUS, "고위험만": RISKY, "전수 확인": None,
            "처음 후보(A3 원안, R4 포함, R6 없음)": [c for c in both if c != "R6"] + ["A3 원안", "R4 원안"],
            "A3만 좁힘(R4 포함, R6 없음)": [c for c in both if c != "R6"] + ["R4 원안"],
            **{f"모호 + 고위험, {c} 제외": [x for x in both if x != c] for c in both}}


def summary() -> dict:
    """화면의 "기준 검증" 에 보여 줄 비교표."""
    truth = {r["id"]: r["should_stop"] == "Y" for r in load_labels()}
    runs = [load_run(1), load_run(2)]
    main = [(n.strip("*"), use) for n, use in policies().items() if "제외" not in n]
    return {"cases": len(truth), "need": sum(truth.values()),
            "policies": [{"name": n, "runs": [score(r, truth, use) for r in runs]} for n, use in main]}


def report() -> None:
    truth = {r["id"]: r["should_stop"] == "Y" for r in load_labels()}
    runs = [load_run(1), load_run(2)]
    print("| 번호 | 정답 | 등급 1회 / 2회 | 1회에 걸린 기준 | 2회에 걸린 기준 |\n|---|---|---|---|---|")
    for i in truth:
        a, b = (r[i] for r in runs)
        print(f"| {i} | {'봐야 함' if truth[i] else '-'} | {a['assessment']['grade']} / {b['assessment']['grade']} | "
              f"{' '.join(sorted(a['codes'])) or '-'} | {' '.join(sorted(b['codes'])) or '-'} |")

    print("\n| 기준 | 걸림(봐야 함) | 걸림(볼 필요 없음) | 1회와 2회가 다른 건 |\n|---|---|---|---|")
    for c in AMBIGUOUS + RISKY + ["A3 원안", "R4 원안"]:
        hit = [[sum(c in r[i]["codes"] for i in truth if truth[i] is k) for r in runs] for k in (True, False)]
        flip = [i for i in truth if (c in runs[0][i]["codes"]) != (c in runs[1][i]["codes"])]
        print(f"| {c} {CRITERIA[c][1] if c in CRITERIA else {"A3 원안": "(A와 B의 차이 포함)", "R4 원안": "(사람의 결재가 필요한 작업)"}[c]} | {hit[0][0]} / {hit[0][1]} | {hit[1][0]} / {hit[1][1]} | {len(flip)} |")

    print("\n| 조합 | 멈춤 1회 / 2회 | 미탐 1회 / 2회 | 오탐 1회 / 2회 | 비용 합계 |\n|---|---|---|---|---|")
    for name, use in policies().items():
        x, y = (score(r, truth, use) for r in runs)
        print(f"| {name} | {x['stop']} / {y['stop']} | {' '.join(x['miss']) or 0} / {' '.join(y['miss']) or 0} | "
              f"{len(x['extra'])} / {len(y['extra'])} | {x['cost'] + y['cost']} |")


if __name__ == "__main__":
    if sys.argv[1:2] == ["run"] and len(sys.argv) == 3:
        run(int(sys.argv[2]))
    elif sys.argv[1:] == ["report"]:
        report()
    else:
        sys.exit(__doc__)
