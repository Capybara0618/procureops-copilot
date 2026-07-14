from collections import Counter

from scripts.evaluate_portfolio import SCENARIO_ORDER, select_stratified_cases


def test_portfolio_case_selection_is_stratified_and_deterministic():
    first = select_stratified_cases(20)
    second = select_stratified_cases(20)

    assert [case.case_id for case in first] == [case.case_id for case in second]
    assert len(first) == 20
    assert Counter(case.scenario_type for case in first) == {scenario: 4 for scenario in SCENARIO_ORDER}
    assert len({case.case_id for case in first}) == 20
