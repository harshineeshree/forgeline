"""Security gate: bandit (code), detect-secrets (secrets) and pip-audit (dependency vulnerabilities).

All three are pip-installed and run on the host as ``python -I -m <tool>``: isolated mode keeps
the workspace off ``sys.path``, so a module the agent plants there can never shadow a scanner.
They only read the changed files; none of them imports or runs workspace code. Inline
suppressions (``# nosec``, ``pragma: allowlist secret``) are ignored, because the code under
review must not be able to silence its own review.

SAST errors, known vulnerabilities, secrets and unpinned requirements block the merge;
SAST warnings and new packages only raise the risk score.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from fnmatch import fnmatch
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from forgeline.config import SecurityConfig
from forgeline.domain import GateResult

MAX_FINDINGS_IN_FEEDBACK = 20
REQUIREMENTS_GLOB = "requirements*.txt"
# Entropy detectors flag hashes and fixtures far more often than secrets; the keyword and
# provider-pattern detectors (AWS, GitHub, Slack, private keys, ...) stay on.
_NOISY_SECRET_PLUGINS = ("HexHighEntropyString", "Base64HighEntropyString")
_ALLOWLIST_FILTER = "detect_secrets.filters.allowlist.is_line_allowlisted"
_COMMENT = re.compile(r"(^|\s)#.*$")

RunJson = Callable[[list[str], Path, int], dict]


class ScannerError(RuntimeError):
    """A scanner did not produce a JSON report."""


@dataclass
class SecurityReport:
    sast_errors: int = 0
    sast_warnings: int = 0
    vulnerabilities: int = 0
    secrets: int = 0
    unpinned: list[str] = field(default_factory=list)
    new_packages: list[str] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)


def _rel(path: str) -> str:
    return str(path).replace("\\", "/").removeprefix("./")


def _finding(rule: str, path: str, line: int, severity: str, message: str) -> dict:
    return {"rule": rule, "path": path, "line": line, "severity": severity, "message": message}


def parse_bandit(data: dict) -> tuple[int, int, list[dict]]:
    """HIGH severity is an error unless bandit has LOW confidence in it; MEDIUM is a warning; LOW is ignored."""
    errors = warnings = 0
    findings: list[dict] = []
    for r in data.get("results") or []:
        severity = str(r.get("issue_severity", "")).upper()
        if severity == "HIGH" and str(r.get("issue_confidence", "")).upper() != "LOW":
            errors += 1
        elif severity in {"HIGH", "MEDIUM"}:
            warnings += 1
        else:
            continue
        findings.append(
            _finding(
                str(r.get("test_id", "")),
                _rel(r.get("filename", "")),
                int(r.get("line_number", 0)),
                severity,
                str(r.get("issue_text", "")).strip(),
            )
        )
    return errors, warnings, findings


def parse_secrets(data: dict) -> list[dict]:
    """Location and kind only: the report never carries a secret or its hash."""
    return [
        _finding("secret", _rel(path), int(s.get("line_number", 0)), "SECRET", str(s.get("type", "secret")))
        for path, items in sorted((data.get("results") or {}).items())
        for s in items
    ]


def parse_audit(data: dict) -> list[dict]:
    out = []
    for dep in data.get("dependencies") or []:
        vulns = dep.get("vulns") or []
        if not vulns:
            continue
        ids = list(dict.fromkeys(str(v.get("id")) for v in vulns))
        fixes = list(dict.fromkeys(str(fv) for v in vulns for fv in v.get("fix_versions") or []))
        message = f"{dep.get('name')}=={dep.get('version', '?')}: {', '.join(ids)}"
        if fixes:
            message += f" (fixed in {', '.join(fixes)})"
        out.append({**_finding("vulnerable-dependency", "", 0, "VULN", message), "count": len(ids)})
    return out


def _pinned_version(req: Requirement) -> str | None:
    specs = list(req.specifier)
    if req.url is None and len(specs) == 1 and specs[0].operator in {"==", "==="} and "*" not in specs[0].version:
        return specs[0].version
    return None


def _parse(spec: str) -> tuple[str, str | None]:
    try:
        req = Requirement(spec)
    except InvalidRequirement:
        return spec, None  # unparseable lines count as unpinned, so they block instead of slipping through
    return canonicalize_name(req.name), _pinned_version(req)


def _requirements(path: Path) -> dict[str, str | None]:
    """name -> exact pinned version (None when not pinned) for one requirements file."""
    text = Path(path).read_text(encoding="utf-8", errors="replace").replace("\\\n", " ")
    found: dict[str, str | None] = {}
    for raw in text.splitlines():
        line = _COMMENT.sub("", raw).strip()
        if not line or line.startswith("-"):
            continue
        name, version = _parse(line.split(" --")[0].strip())
        found[name] = version
    return found


def declared_packages(root: Path) -> dict[str, str | None]:
    """Dependencies declared by the project: top-level requirements*.txt, then pyproject [project].dependencies."""
    root = Path(root)
    found: dict[str, str | None] = {}
    for req_file in sorted(root.glob(REQUIREMENTS_GLOB)):
        found.update(_requirements(req_file))
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            deps = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {}).get("dependencies", [])
        except tomllib.TOMLDecodeError:
            deps = []
        for spec in deps:
            name, version = _parse(str(spec))
            found.setdefault(name, version)
    return found


def scanner_commands(py_files: list[str], text_files: list[str], req_files: list[str]) -> dict[str, list[str]]:
    """Commands for the scanners that have something to scan; paths are relative to the workspace."""
    py = [sys.executable, "-I", "-m"]
    cmds: dict[str, list[str]] = {}
    if py_files:
        cmds["bandit"] = [*py, "bandit", "-f", "json", "-q", "--ignore-nosec", *py_files]
    if text_files:
        plugins = [arg for p in _NOISY_SECRET_PLUGINS for arg in ("--disable-plugin", p)]
        cmds["secrets"] = [*py, "detect_secrets", "scan", *plugins, "--disable-filter", _ALLOWLIST_FILTER, *text_files]
    if req_files:
        reqs = [arg for f in req_files for arg in ("-r", f)]
        cmds["audit"] = [
            *py,
            "pip_audit",
            "-f",
            "json",
            "--progress-spinner",
            "off",
            "--no-deps",
            "--disable-pip",
            *reqs,
        ]
    return cmds


def run_scanner(argv: list[str], cwd: Path, timeout_s: int = 600) -> dict:
    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise ScannerError(f"{' '.join(argv[:5])} timed out after {timeout_s}s") from e
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise ScannerError(
            f"output of {' '.join(argv[:5])} is not JSON (exit {proc.returncode}): {proc.stderr.strip()[-2000:]}"
        ) from e


def compute_base_packages(ws_root: Path, cache_path: Path) -> set[str]:
    """Package names declared in the base checkout; computed once per base and cached as JSON."""
    cache_path = Path(cache_path)
    if cache_path.is_file():
        return set(json.loads(cache_path.read_text(encoding="utf-8")))
    packages = set(declared_packages(ws_root))
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(sorted(packages)), encoding="utf-8")
    return packages


def _feedback_line(f: dict) -> str:
    where = f["path"] + (f":{f['line']}" if f["line"] else "")
    return " ".join(part for part in (f["rule"], where, f["message"]) if part)


def security_gate(
    ws_root: Path,
    changed_files: set[str],
    base_packages: set[str],
    artifacts_dir: Path,
    cfg: SecurityConfig,
    run_json: RunJson = run_scanner,
) -> tuple[GateResult, SecurityReport]:
    ws_root = Path(ws_root)
    present = sorted(f for f in {_rel(c) for c in changed_files} if (ws_root / f).is_file())
    py_files = [f for f in present if f.endswith(".py")]
    req_files = [f for f in present if fnmatch(Path(f).name, REQUIREMENTS_GLOB)]
    unpinned = [(f, name) for f in req_files for name, v in _requirements(ws_root / f).items() if v is None]

    raw: dict[str, dict] = {"bandit": {"results": []}, "secrets": {"results": {}}, "audit": {"dependencies": []}}
    for name, argv in scanner_commands(py_files, present, [] if unpinned else req_files).items():
        raw[name] = run_json(argv, ws_root, cfg.scanner_timeout_s)
    declared = declared_packages(ws_root)
    artifacts_dir = Path(artifacts_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    for name, data in (*raw.items(), ("sbom", declared)):
        (artifacts_dir / f"{name}.json").write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")

    errors, warnings, sast = parse_bandit(raw["bandit"])
    secrets = parse_secrets(raw["secrets"])
    vulns = parse_audit(raw["audit"])
    pins = [
        _finding("unpinned-requirement", f, 0, "ERROR", f"{name} in {f} is not pinned; use {name}==<version>")
        for f, name in unpinned
    ]
    report = SecurityReport(
        sast_errors=errors,
        sast_warnings=warnings,
        vulnerabilities=sum(v["count"] for v in vulns),
        secrets=len(secrets),
        unpinned=sorted({name for _, name in unpinned}),
        new_packages=sorted(set(declared) - set(base_packages)),
        findings=[*secrets, *vulns, *pins, *sast],
    )
    summary = (
        f"bandit {errors} errors/{warnings} warnings, {report.vulnerabilities} known vulnerabilities, "
        f"{report.secrets} secrets, {len(report.unpinned)} unpinned, {len(report.new_packages)} new packages"
    )
    passed = errors == 0 and report.vulnerabilities == 0 and report.secrets == 0 and not unpinned
    feedback = ""
    if not passed:
        lines = [_feedback_line(f) for f in report.findings[:MAX_FINDINGS_IN_FEEDBACK]]
        feedback = "Security checks failed:\n" + "\n".join(lines)
    return GateResult(gate="security", passed=passed, summary=summary, feedback=feedback, data=asdict(report)), report
