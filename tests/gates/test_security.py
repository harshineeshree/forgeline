import json
import sys

import pytest

from forgeline.gates.security import (
    ScannerError,
    compute_base_packages,
    docker_json,
    parse_semgrep,
    parse_trivy,
    sbom_packages,
    scanner_commands,
    security_gate,
)
from forgeline.sandbox.docker import docker_available

SEMGREP = {
    "results": [
        {"check_id": "r.err", "path": "/src/app/main.py", "start": {"line": 3}, "extra": {"severity": "ERROR", "message": "m"}},
        {"check_id": "r.warn", "path": "/src/app/main.py", "start": {"line": 9}, "extra": {"severity": "WARNING", "message": "m"}},
        {"check_id": "r.old", "path": "/src/app/old.py", "start": {"line": 1}, "extra": {"severity": "ERROR", "message": "m"}},
    ]
}  # fmt: skip
TRIVY = {
    "Results": [
        {"Vulnerabilities": [{"Severity": "HIGH"}, {"Severity": "CRITICAL"}, {"Severity": "MEDIUM"}], "Secrets": None},
        {"Vulnerabilities": None, "Secrets": [{"RuleID": "aws-key"}]},
    ]
}
SBOM_BASE = {"components": [{"name": "fastapi", "type": "library"}]}
SBOM_NEW = {
    "components": [
        {"name": "fastapi", "type": "library"},
        {"name": "Requests", "type": "library"},
        {"name": "ledgerlite", "type": "application"},
    ]
}
CLEAN = {"semgrep": {"results": []}, "trivy": {"Results": None}}


def test_parsers():
    errs, warns, findings = parse_semgrep(SEMGREP, {"app/main.py"})
    assert (errs, warns) == (1, 1) and findings[0]["path"] == "app/main.py"
    assert findings[0] == {"rule": "r.err", "path": "app/main.py", "line": 3, "severity": "ERROR", "message": "m"}
    assert parse_trivy(TRIVY) == (2, 1) and parse_trivy({"Results": None}) == (0, 0)
    assert sbom_packages(SBOM_NEW) - sbom_packages(SBOM_BASE) == {"requests"}


def test_security_gate_with_stub_runner(tmp_path, cfg):
    def run_json(argv):
        s = " ".join(argv)
        return SEMGREP if "semgrep" in s else TRIVY if "trivy" in s else SBOM_NEW

    g, rep = security_gate(tmp_path, {"app/main.py"}, {"fastapi"}, tmp_path / "art", cfg.security, run_json)
    assert not g.passed and rep.new_packages == ["requests"] and "r.err app/main.py:3" in g.feedback
    assert {p.name for p in (tmp_path / "art").iterdir()} == {"semgrep.json", "trivy.json", "sbom.json"}
    assert (rep.semgrep_errors, rep.semgrep_warnings, rep.vuln_high_critical, rep.secrets) == (1, 1, 2, 1)


def test_security_gate_passes_with_only_warnings_and_new_packages(tmp_path, cfg):
    warn_only = {"results": [SEMGREP["results"][1]]}

    def run_json(argv):
        s = " ".join(argv)
        return warn_only if "semgrep" in s else CLEAN["trivy"] if "trivy" in s else SBOM_NEW

    g, rep = security_gate(tmp_path, {"app/main.py"}, {"fastapi"}, tmp_path / "art", cfg.security, run_json)
    assert g.passed and g.feedback == "" and rep.semgrep_warnings == 1 and rep.new_packages == ["requests"]


def test_scanner_commands_mount_the_workspace_read_only(tmp_path, cfg):
    cmds = scanner_commands(tmp_path, cfg.security)
    mount = f"type=bind,source={tmp_path.resolve()},target=/src,readonly"
    for argv in cmds.values():
        assert argv[:4] == ["docker", "run", "--rm", "--mount"] and argv[4] == mount
    assert cmds["semgrep"][5:] == [
        "semgrep/semgrep:latest", "semgrep", "scan", "--config", "p/python", "--json", "--metrics=off", "--quiet", "/src",
    ]  # fmt: skip
    assert cmds["trivy"][5:] == [
        "-v", "forgeline-trivy-cache:/root/.cache/", "aquasec/trivy:latest",
        "fs", "--scanners", "vuln,secret", "--format", "json", "--quiet", "/src",
    ]  # fmt: skip
    assert cmds["syft"][5:] == ["anchore/syft:latest", "scan", "dir:/src", "-o", "cyclonedx-json", "-q"]


def test_base_packages_are_computed_once_and_cached(tmp_path, cfg):
    calls = []

    def run_json(argv):
        calls.append(argv)
        return SBOM_BASE

    cache = tmp_path / "cache" / "base.json"
    assert compute_base_packages(tmp_path, cache, cfg.security, run_json) == {"fastapi"}
    assert compute_base_packages(tmp_path, cache, cfg.security, run_json) == {"fastapi"}
    assert len(calls) == 1 and json.loads(cache.read_text()) == ["fastapi"]


def test_docker_json_rejects_non_json_output():
    with pytest.raises(ScannerError, match="not JSON"):
        docker_json([sys.executable, "-c", "print('oops')"], timeout_s=30)
    assert docker_json([sys.executable, "-c", "print('{\"a\": 1}')"], timeout_s=30) == {"a": 1}


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="docker not running")
def test_real_scanners_on_clean_repo(origin_repo, cfg):
    g, rep = security_gate(origin_repo, {"app/calc.py"}, set(), origin_repo.parent / "art", cfg.security)
    assert g.passed and rep.secrets == 0
