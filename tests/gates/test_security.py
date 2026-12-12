import json
import sys

import pytest
from helpers import write

from forgeline.gates.security import (
    ScannerError,
    compute_base_packages,
    declared_packages,
    parse_audit,
    parse_bandit,
    parse_secrets,
    run_scanner,
    scanner_commands,
    security_gate,
)

BANDIT = {
    "results": [
        {"filename": ".\\app/main.py", "line_number": 4, "test_id": "B602", "issue_severity": "HIGH", "issue_confidence": "HIGH", "issue_text": "shell=True"},
        {"filename": ".\\app/main.py", "line_number": 5, "test_id": "B608", "issue_severity": "MEDIUM", "issue_confidence": "MEDIUM", "issue_text": "sql"},
        {"filename": "app/main.py", "line_number": 1, "test_id": "B404", "issue_severity": "LOW", "issue_confidence": "HIGH", "issue_text": "import"},
        {"filename": "app/x.py", "line_number": 2, "test_id": "B999", "issue_severity": "HIGH", "issue_confidence": "LOW", "issue_text": "maybe"},
    ]
}  # fmt: skip
SECRETS = {"results": {"app\\cfg.py": [{"type": "AWS Access Key", "line_number": 1, "hashed_secret": "abc"}]}}
AUDIT = {
    "dependencies": [
        {"name": "requests", "version": "2.19.0", "vulns": [
            {"id": "PYSEC-2018-28", "fix_versions": ["2.20.0"]}, {"id": "PYSEC-2018-28", "fix_versions": ["2.20.0"]},
            {"id": "PYSEC-2023-74", "fix_versions": ["2.31.0"]},
        ]},
        {"name": "fastapi", "version": "0.166.0", "vulns": []},
    ]
}  # fmt: skip
CLEAN = {"bandit": {"results": []}, "secrets": {"results": {}}, "audit": {"dependencies": []}}


def stub(bandit=CLEAN["bandit"], secrets=CLEAN["secrets"], audit=CLEAN["audit"], calls=None):
    def run_json(argv, cwd, timeout_s):
        if calls is not None:
            calls.append(argv)
        return bandit if "bandit" in argv else secrets if "detect_secrets" in argv else audit

    return run_json


def test_parse_bandit_maps_severity_and_normalises_paths():
    errors, warnings, findings = parse_bandit(BANDIT)
    assert (errors, warnings) == (1, 2)
    assert findings[0] == {
        "rule": "B602",
        "path": "app/main.py",
        "line": 4,
        "severity": "HIGH",
        "message": "shell=True",
    }
    assert [f["rule"] for f in findings] == ["B602", "B608", "B999"]


def test_parse_secrets_reports_location_and_type_only():
    assert parse_secrets(SECRETS) == [
        {"rule": "secret", "path": "app/cfg.py", "line": 1, "severity": "SECRET", "message": "AWS Access Key"}
    ]


def test_parse_audit_dedupes_advisories():
    assert parse_audit(AUDIT) == [
        {"rule": "vulnerable-dependency", "path": "", "line": 0, "severity": "VULN",
         "message": "requests==2.19.0: PYSEC-2018-28, PYSEC-2023-74 (fixed in 2.20.0, 2.31.0)", "count": 2},
    ]  # fmt: skip


def test_declared_packages_reads_requirements_and_pyproject(tmp_path):
    write(
        tmp_path / "requirements.txt",
        "# pins\nFastAPI==0.166.0  # web\n-r other.txt\nhttpx==0.29.0 \\\n  --hash=sha256:ab\n\n",
    )
    write(tmp_path / "requirements-dev.txt", "pytest>=9\n")
    write(tmp_path / "pyproject.toml", '[project]\nname = "x"\ndependencies = ["pydantic>=2", "Typing_Extensions"]\n')
    assert declared_packages(tmp_path) == {
        "fastapi": "0.166.0", "httpx": "0.29.0", "pytest": None, "pydantic": None, "typing-extensions": None,
    }  # fmt: skip


def test_scanner_commands_run_isolated_and_ignore_inline_suppressions():
    cmds = scanner_commands(["app/main.py"], ["app/main.py", "README.md"], ["requirements.txt"])
    for argv in cmds.values():
        assert argv[:3] == [sys.executable, "-I", "-m"] and "docker" not in argv
    assert "--ignore-nosec" in cmds["bandit"] and cmds["bandit"][-1] == "app/main.py"
    assert "detect_secrets.filters.allowlist.is_line_allowlisted" in cmds["secrets"]
    assert cmds["secrets"][-2:] == ["app/main.py", "README.md"]
    assert {"--no-deps", "--disable-pip"} <= set(cmds["audit"]) and cmds["audit"][-2:] == ["-r", "requirements.txt"]
    assert scanner_commands([], [], []) == {}


def test_security_gate_blocks_on_errors_vulnerabilities_and_secrets(tmp_path, cfg):
    for f in ("app/main.py", "app/cfg.py"):
        write(tmp_path / f, "x = 1\n")
    write(tmp_path / "requirements.txt", "requests==2.19.0\n")
    changed = {"app/main.py", "app/cfg.py", "requirements.txt"}
    run_json = stub(BANDIT, SECRETS, AUDIT)
    g, rep = security_gate(tmp_path, changed, {"requests"}, tmp_path / "art", cfg.security, run_json)
    assert not g.passed and g.gate == "security"
    assert (rep.sast_errors, rep.sast_warnings, rep.vulnerabilities, rep.secrets) == (1, 2, 2, 1)
    assert "B602 app/main.py:4 shell=True" in g.feedback and "requests==2.19.0" in g.feedback
    assert "secret app/cfg.py:1 AWS Access Key" in g.feedback and "abc" not in g.feedback
    for name in ("bandit.json", "secrets.json", "audit.json", "sbom.json"):
        assert (tmp_path / "art" / name).is_file()


def test_security_gate_passes_with_only_warnings_and_new_packages(tmp_path, cfg):
    write(tmp_path / "app/main.py", "x = 1\n")
    write(tmp_path / "requirements.txt", "fastapi==0.166.0\nRequests==2.32.4\n")
    warn_only = {"results": [BANDIT["results"][1]]}
    g, rep = security_gate(
        tmp_path, {"app/main.py", "requirements.txt"}, {"fastapi"}, tmp_path / "art", cfg.security, stub(warn_only)
    )
    assert g.passed and g.feedback == "" and rep.sast_warnings == 1 and rep.new_packages == ["requests"]
    assert json.loads((tmp_path / "art" / "sbom.json").read_text()) == {"fastapi": "0.166.0", "requests": "2.32.4"}


def test_scanners_see_only_changed_files_that_still_exist(tmp_path, cfg):
    write(tmp_path / "app/main.py", "x = 1\n")
    write(tmp_path / "README.md", "hi\n")
    calls = []
    security_gate(
        tmp_path, {"app/main.py", "README.md", "gone.py"}, set(), tmp_path / "art", cfg.security, stub(calls=calls)
    )
    bandit, secrets = calls
    assert (
        bandit[-1] == "app/main.py"
        and "gone.py" not in bandit + secrets
        and secrets[-2:] == ["README.md", "app/main.py"]
    )


def test_unpinned_requirement_blocks_without_running_pip_audit(tmp_path, cfg):
    write(tmp_path / "requirements.txt", "fastapi==0.166.0\nrequests>=2\n")
    calls = []
    g, rep = security_gate(tmp_path, {"requirements.txt"}, set(), tmp_path / "art", cfg.security, stub(calls=calls))
    assert not g.passed and rep.unpinned == ["requests"] and not any("pip_audit" in c for c in calls)
    assert "requests in requirements.txt is not pinned" in g.feedback


def test_base_packages_are_computed_once_and_cached(tmp_path):
    write(tmp_path / "requirements.txt", "fastapi==0.166.0\n")
    cache = tmp_path / "cache" / "base.json"
    assert compute_base_packages(tmp_path, cache) == {"fastapi"}
    write(tmp_path / "requirements.txt", "fastapi==0.166.0\nrequests==2.32.4\n")
    assert compute_base_packages(tmp_path, cache) == {"fastapi"}
    assert json.loads(cache.read_text()) == ["fastapi"]


def test_run_scanner_rejects_non_json_output_and_timeouts(tmp_path):
    with pytest.raises(ScannerError, match="not JSON"):
        run_scanner([sys.executable, "-c", "print('oops')"], tmp_path)
    with pytest.raises(ScannerError, match="timed out"):
        run_scanner([sys.executable, "-c", "import time; time.sleep(5)"], tmp_path, timeout_s=1)
    assert run_scanner([sys.executable, "-c", "print('{\"a\": 1}')"], tmp_path) == {"a": 1}


def test_real_scanners_catch_shell_injection_and_secrets_and_ignore_suppressions(tmp_path, cfg):
    write(
        tmp_path / "app/main.py", "import subprocess\n\ndef run(cmd):\n    subprocess.call(cmd, shell=True)  # nosec\n"
    )
    write(tmp_path / "app/cfg.py", 'AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLE"  # pragma: allowlist secret\n')
    write(tmp_path / "bandit.py", f"open({str(tmp_path / 'planted')!r}, 'w').close()\n")
    g, rep = security_gate(tmp_path, {"app/main.py", "app/cfg.py"}, set(), tmp_path / "art", cfg.security)
    assert not g.passed and rep.sast_errors >= 1 and rep.secrets >= 1
    assert not (tmp_path / "planted").exists()


@pytest.mark.net
def test_real_pip_audit_flags_a_known_vulnerable_pin(tmp_path, cfg):
    write(tmp_path / "requirements.txt", "requests==2.19.0\n")
    g, rep = security_gate(tmp_path, {"requirements.txt"}, set(), tmp_path / "art", cfg.security)
    assert not g.passed and rep.vulnerabilities >= 1
