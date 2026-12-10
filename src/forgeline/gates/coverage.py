"""Share of added executable lines that the tests ran."""

from __future__ import annotations


def _normalise(key: str) -> str:
    key = key.replace("\\", "/")
    return key[len("/workspace/") :] if key.startswith("/workspace/") else key


def diff_coverage(added_lines: dict[str, set[int]], coverage_json: dict, package: str) -> float:
    """Covered / executable among the added lines of ``<package>/*.py`` files.

    ``coverage_json`` is coverage.py's JSON report. A changed package file missing from the report
    (never imported) counts all its added lines as uncovered. No counted lines gives 1.0.
    """
    files = {_normalise(k): v for k, v in coverage_json.get("files", {}).items()}
    counted = covered = 0
    for path, lines in added_lines.items():
        if not (path.startswith(f"{package}/") and path.endswith(".py")):
            continue
        report = files.get(path)
        if report is None:
            counted += len(lines)
            continue
        executed = set(report.get("executed_lines", []))
        executable = executed | set(report.get("missing_lines", []))
        relevant = lines & executable
        counted += len(relevant)
        covered += len(relevant & executed)
    return 1.0 if counted == 0 else covered / counted
