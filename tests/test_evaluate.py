"""AC-09: 저장해 둔 2회 실행 결과에 현재 멈춤 기준을 적용한다. LLM 을 부르지 않는다."""
import pytest

from evaluate import AMBIGUOUS, RISKY, load_labels, load_run, score


@pytest.mark.parametrize("no", [1, 2])
def test_selected_criteria_miss_nothing_on_saved_runs(no):
    truth = {r["id"]: r["should_stop"] == "Y" for r in load_labels()}
    result = score(load_run(no), truth, AMBIGUOUS + RISKY)
    assert len(truth) == 24 and result["miss"] == []
    assert result["stop"] <= 17   # 기준을 바꾸다가 다시 거의 다 멈추게 되는 것을 막는다
