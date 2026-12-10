from helpers import write

from forgeline.gates.tests_gate import integrity_gate, parse_junit, red_check, run_pytest, visible_tests_gate
from forgeline.gitops import Workspace
from forgeline.sandbox import LocalSandbox


def test_red_check_passes_when_new_test_fails(mini):
    write(
        mini / "tests" / "test_mul.py",
        "from app.calc import multiply\n\n\ndef test_ac1_multiply():\n    assert multiply(2, 3) == 6\n",
    )
    g = red_check(LocalSandbox(mini), ["tests/test_mul.py"], 120)
    assert g.gate == "red_check" and g.passed


def test_red_check_rejects_vacuous_and_broken_tests(mini):
    write(
        mini / "tests" / "test_v.py", "from app.calc import add\n\n\ndef test_ac1_add():\n    assert add(1, 1) == 2\n"
    )
    g = red_check(LocalSandbox(mini), ["tests/test_v.py"], 120)
    assert not g.passed and "already pass" in g.feedback
    write(mini / "tests" / "test_s.py", "def test_x(:\n    pass\n")
    assert "syntax error" in red_check(LocalSandbox(mini), ["tests/test_s.py"], 120).feedback.lower()


def test_red_check_rejects_files_with_no_tests(mini):
    write(mini / "tests" / "test_empty.py", "X = 1\n")
    g = red_check(LocalSandbox(mini), ["tests/test_empty.py"], 120)
    assert not g.passed and "No tests were collected from: tests/test_empty.py" in g.feedback


def test_visible_gate_reports_failures_and_coverage(mini):
    write(
        mini / "tests" / "test_calc.py",
        "from app.calc import add\n\n\ndef test_ok():\n    assert add(1, 1) == 2\n\n\n"
        "def test_bad():\n    assert add(1, 1) == 3\n",
    )
    g, cov = visible_tests_gate(LocalSandbox(mini), "tests", "app", 120)
    assert not g.passed and g.summary == "1/2 passed" and "test_bad" in g.feedback and "files" in cov


def test_visible_gate_passes_with_counts(mini):
    write(mini / "tests" / "test_calc.py", "from app.calc import add\n\n\ndef test_ok():\n    assert add(1, 1) == 2\n")
    g, cov = visible_tests_gate(LocalSandbox(mini), "tests", "app", 120)
    assert g.passed and g.summary == "1/1 passed" and g.data["total"] == 1
    files = {k.replace("\\", "/"): v for k, v in cov["files"].items()}  # Windows keys use backslashes
    assert files["app/calc.py"]["executed_lines"] == [1, 2]


def test_stale_junit_is_not_reused(mini):
    write(mini / ".forgeline" / "junit-x.xml", '<testsuite tests="9" failures="0" errors="0" skipped="0"/>')
    run = run_pytest(LocalSandbox(mini), ["tests/missing.py"], ".forgeline/junit-x.xml", 120)
    assert run.total == 0 and run.exit_code != 0


def test_parse_junit_sums_suites():
    xml = (
        '<testsuites><testsuite tests="3" failures="1" errors="0" skipped="1">'
        '<testcase classname="tests.test_a" name="test_x"><failure/></testcase></testsuite></testsuites>'
    )
    assert parse_junit(xml) == (3, 1, 0, 1, ["tests.test_a::test_x"])


def test_integrity_gate_restores_tests(origin_repo, tmp_path):
    ws = Workspace.prepare(str(origin_repo), "main", tmp_path / "ws", "forgeline/r1")
    h, ref = ws.content_hash("tests"), ws.head_sha()
    assert integrity_gate(ws, "tests", h, ref).passed
    write(ws.path / "tests" / "test_calc.py", "def test_add():\n    pass\n")
    g = integrity_gate(ws, "tests", h, ref)
    assert not g.passed and g.data["tampered"] and ws.content_hash("tests") == h
