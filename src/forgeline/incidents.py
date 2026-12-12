"""The incident loop (spec stretch): production-check failures become one follow-up task.

The failing prod tests' docstrings become the follow-up's acceptance criteria, and copies of those
tests, renamed ``test_ac<N>_…`` so the holdout maps failures back to criteria, become its gate suite.
"""

from __future__ import annotations

import ast
import re
import shutil
from pathlib import Path

from forgeline.domain import AcceptanceCriterion, TaskSpec

_AC_PREFIX_RE = re.compile(r"^test_(?:ac\d+_)?", re.IGNORECASE)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _is_test_module(path: Path) -> bool:
    return path.suffix == ".py" and path.name.startswith("test_")


def _is_test(node: ast.AST) -> bool:
    return isinstance(node, _FUNCTIONS) and node.name.startswith("test")


def _tests_in(path: Path) -> dict[str, str]:
    """Qualified name → docstring for every test function and ``Test*`` class method in a module."""
    found: dict[str, str] = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if _is_test(node):
            found[node.name] = ast.get_docstring(node) or ""
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for item in node.body:
                if _is_test(item):
                    found[f"{node.name}.{item.name}"] = ast.get_docstring(item) or ""
    return found


def prod_failures_with_docs(holdout_dir: Path, failed_names: list[str]) -> list[tuple[str, str]]:
    """``(test name, docstring)`` for each failed prod test, in suite order, each test once.

    ``failed_names`` are junit ``classname::name`` strings (``….test_mod::test_x[param]`` or
    ``….test_mod.TestK::test_y``); a class method's name comes back as ``TestK.test_y``.
    """
    index: dict[tuple[str, str], str] = {}
    for path in sorted(p for p in (Path(holdout_dir) / "prod").rglob("*.py") if _is_test_module(p)):
        for name, doc in _tests_in(path).items():
            index[(path.stem, name)] = doc
    matched = set()
    for failed in failed_names:
        classname, _, test = failed.rpartition("::")
        test, parts = test.split("[", 1)[0], classname.split(".")
        matched.add((parts[-1], test))
        if len(parts) >= 2:
            matched.add((parts[-2], f"{parts[-1]}.{test}"))
    out: list[tuple[str, str]] = []
    for key, doc in index.items():
        if key in matched and key[1] not in {name for name, _ in out}:
            out.append((key[1], doc))
    return out


def _gate_module(source: str, renames: dict[str, str]) -> str | None:
    """The module with only the renamed tests kept (helpers, fixtures and constants stay); None if none kept."""
    tree = ast.parse(source)
    body, kept = [], False
    for node in tree.body:
        if _is_test(node):
            if node.name in renames:
                node.name, kept = renames[node.name], True
                body.append(node)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            methods = []
            for item in node.body:
                key = f"{node.name}.{getattr(item, 'name', '')}"
                if not _is_test(item):
                    methods.append(item)
                elif key in renames:
                    item.name, kept = renames[key], True
                    methods.append(item)
            if any(_is_test(m) for m in methods):
                node.body = methods
                body.append(node)
        else:
            body.append(node)
    if not kept:
        return None
    tree.body = body
    return ast.unparse(tree) + "\n"


def incident_task(parent: TaskSpec, failures: list[tuple[str, str]], run_dir: Path, n: int = 1) -> TaskSpec:
    """A follow-up task for ``failures``; its holdout (gate suite only) is written to ``run_dir/incident_holdout``."""
    if not failures:
        raise ValueError("no failing prod tests to turn into an incident")
    if parent.holdout_dir is None:
        raise ValueError(f"{parent.task_id} has no holdout to take prod tests from")
    source = Path(parent.holdout_dir) / "prod"
    holdout = Path(run_dir) / "incident_holdout"
    if holdout.exists():
        shutil.rmtree(holdout)
    gate = holdout / "gate"
    gate.mkdir(parents=True)
    renames = {
        name: f"test_ac{i}_{_AC_PREFIX_RE.sub('', name.rsplit('.', 1)[-1])}" for i, (name, _) in enumerate(failures, 1)
    }
    for path in sorted(p for p in source.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        target = gate / path.relative_to(source)
        if _is_test_module(path):
            text = _gate_module(path.read_text(encoding="utf-8"), renames)
            if text is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        else:  # conftest.py, helpers, data files
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    criteria = [
        AcceptanceCriterion(id=f"AC{i}", text=" ".join(doc.split()) or f"Production check {name} passes")
        for i, (name, doc) in enumerate(failures, 1)
    ]
    checks = "\n".join(f"- {name}" for name, _ in failures)
    description = (
        f"Production checks failed after {parent.task_id} ({parent.title}) was delivered. Fix the code so they "
        f"pass without breaking existing behaviour.\n\nFailing checks:\n{checks}\n\nOriginal task:\n{parent.description}"
    )
    return TaskSpec(
        task_id=f"{parent.task_id}-INC{n}",
        title=f"Incident: {parent.title}",
        description=description,
        criteria=criteria,
        holdout_dir=holdout,
        difficulty=parent.difficulty,
    )
