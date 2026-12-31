"""AC-12: Python 으로 옮긴 규칙 엔진과 마스킹이 원본 TypeScript 와 같은 결과를 내는지.
기대값(golden/original.json)은 원본 코드를 Node 로 실행해 만들었다."""
import json
from pathlib import Path

from grading import grade_assessment
from masking import mask

GOLD = json.loads((Path(__file__).parent / "golden" / "original.json").read_text(encoding="utf-8"))


def test_grading_matches_original():
    for case in GOLD["grading"]:
        got, want = grade_assessment(case["input"], GOLD["source"]), case["expected"]
        for key, value in got.items():
            expected = {k: want[key][k] for k in value} if key == "metrics" else want[key]
            assert value == expected, key


def test_masking_matches_original():
    for case in GOLD["mask"]:
        assert mask(case["input"]) == (case["text"], case["findings"])
