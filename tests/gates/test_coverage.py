import pytest

from forgeline.gates.coverage import diff_coverage


def test_diff_coverage_cases():
    cov = {"files": {"app/calc.py": {"executed_lines": [1, 2, 5], "missing_lines": [6]}}}
    assert diff_coverage({"app/calc.py": {4, 5, 6}, "tests/test_calc.py": {1}}, cov, "app") == pytest.approx(0.5)
    assert diff_coverage({"app/new.py": {1, 2}}, {"files": {}}, "app") == 0.0
    assert diff_coverage({"tests/x.py": {1}}, {"files": {}}, "app") == 1.0
    win = {"files": {"/workspace/app/calc.py": {"executed_lines": [4], "missing_lines": []}}}
    assert diff_coverage({"app/calc.py": {4}}, win, "app") == 1.0


def test_backslash_keys_and_non_python_files():
    cov = {"files": {"app\\calc.py": {"executed_lines": [1], "missing_lines": [2]}}}
    assert diff_coverage({"app/calc.py": {1, 2}, "app/data.json": {1}}, cov, "app") == pytest.approx(0.5)
