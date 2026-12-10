"""Security gate: Semgrep (code), Trivy (vulnerabilities and secrets) and Syft (new dependencies).

Each scanner runs in its own container with the workspace mounted read-only at /src.
Errors, high/critical vulnerabilities and secrets block the merge; warnings and new
packages only raise the risk score.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from forgeline.config import SecurityConfig
from forgeline.domain import GateResult

MAX_FINDINGS_IN_FEEDBACK = 20
_ERROR = {"ERROR", "CRITICAL", "HIGH"}
_WARNING = {"WARNING", "MEDIUM"}

RunJson = Callable[[list[str]], dict]


class ScannerError(RuntimeError):
    """A scanner did not produce a JSON report."""


@dataclass
class SecurityReport:
    semgrep_errors: int = 0
    semgrep_warnings: int = 0
    vuln_high_critical: int = 0
    secrets: int = 0
    new_packages: list[str] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)


def parse_semgrep(data: dict, changed_files: set[str]) -> tuple[int, int, list[dict]]:
    """Errors, warnings and findings in the changed files only (pre-existing issues elsewhere are ignored)."""
    errors = warnings = 0
    findings: list[dict] = []
    for r in data.get("results") or []:
        path = str(r.get("path", "")).removeprefix("/src/")
        if path not in changed_files:
            continue
        extra = r.get("extra") or {}
        severity = str(extra.get("severity", "")).upper()
        if severity in _ERROR:
            errors += 1
        elif severity in _WARNING:
            warnings += 1
        else:
            continue
        findings.append(
            {
                "rule": r.get("check_id", ""),
                "path": path,
                "line": (r.get("start") or {}).get("line", 0),
                "severity": severity,
                "message": str(extra.get("message", "")).strip(),
            }
        )
    return errors, warnings, findings


def parse_trivy(data: dict) -> tuple[int, int]:
    """(HIGH/CRITICAL vulnerabilities, secrets)."""
    vulns = secrets = 0
    for result in data.get("Results") or []:
        vulns += sum(1 for v in result.get("Vulnerabilities") or [] if v.get("Severity") in ("HIGH", "CRITICAL"))
        secrets += len(result.get("Secrets") or [])
    return vulns, secrets


def sbom_packages(cyclonedx: dict) -> set[str]:
    return {str(c["name"]).lower() for c in cyclonedx.get("components") or [] if c.get("type") == "library"}


def scanner_commands(ws_root: Path, cfg: SecurityConfig) -> dict[str, list[str]]:
    base = ["docker", "run", "--rm", "--mount", f"type=bind,source={Path(ws_root).resolve()},target=/src,readonly"]
    return {
        "semgrep": [
            *base, cfg.semgrep_image,
            "semgrep", "scan", "--config", cfg.semgrep_config, "--json", "--metrics=off", "--quiet", "/src",
        ],
        "trivy": [
            *base, "-v", "forgeline-trivy-cache:/root/.cache/", cfg.trivy_image,
            "fs", "--scanners", "vuln,secret", "--format", "json", "--quiet", "/src",
        ],
        "syft": [*base, cfg.syft_image, "scan", "dir:/src", "-o", "cyclonedx-json", "-q"],
    }  # fmt: skip


def docker_json(argv: list[str], timeout_s: int = 600) -> dict:
    proc = subprocess.run(
        argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_s, check=False
    )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise ScannerError(
            f"output of {' '.join(argv[-8:])} is not JSON (exit {proc.returncode}): {proc.stderr.strip()[-2000:]}"
        ) from e


def compute_base_packages(
    ws_root: Path, cache_path: Path, cfg: SecurityConfig, run_json: RunJson = docker_json
) -> set[str]:
    """Library names in the base checkout, from Syft; computed once per base and cached as JSON."""
    cache_path = Path(cache_path)
    if cache_path.is_file():
        return set(json.loads(cache_path.read_text(encoding="utf-8")))
    packages = sbom_packages(run_json(scanner_commands(ws_root, cfg)["syft"]))
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(sorted(packages)), encoding="utf-8")
    return packages


def security_gate(
    ws_root: Path,
    changed_files: set[str],
    base_packages: set[str],
    artifacts_dir: Path,
    cfg: SecurityConfig,
    run_json: RunJson = docker_json,
) -> tuple[GateResult, SecurityReport]:
    cmds = scanner_commands(ws_root, cfg)
    artifacts_dir = Path(artifacts_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    raw = {}
    for name, filename in (("semgrep", "semgrep.json"), ("trivy", "trivy.json"), ("syft", "sbom.json")):
        raw[name] = run_json(cmds[name])
        (artifacts_dir / filename).write_text(json.dumps(raw[name], indent=1), encoding="utf-8")

    errors, warnings, findings = parse_semgrep(raw["semgrep"], set(changed_files))
    vulns, secrets = parse_trivy(raw["trivy"])
    report = SecurityReport(
        semgrep_errors=errors,
        semgrep_warnings=warnings,
        vuln_high_critical=vulns,
        secrets=secrets,
        new_packages=sorted(sbom_packages(raw["syft"]) - set(base_packages)),
        findings=findings,
    )
    summary = (
        f"semgrep {errors} errors/{warnings} warnings, {vulns} high/critical vulnerabilities, "
        f"{secrets} secrets, {len(report.new_packages)} new packages"
    )
    passed = errors == 0 and vulns == 0 and secrets == 0
    feedback = ""
    if not passed:
        lines = [f"{f['rule']} {f['path']}:{f['line']} {f['message']}" for f in findings[:MAX_FINDINGS_IN_FEEDBACK]]
        if vulns:
            lines.append(f"{vulns} HIGH/CRITICAL dependency vulnerabilities (trivy)")
        if secrets:
            lines.append(f"{secrets} hard-coded secrets detected (trivy); remove them")
        feedback = "Security checks failed:\n" + "\n".join(lines)
    return GateResult(gate="security", passed=passed, summary=summary, feedback=feedback, data=asdict(report)), report
