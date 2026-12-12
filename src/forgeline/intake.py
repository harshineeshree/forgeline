"""Turn a GitHub issue into a TaskSpec the factory can run."""

from __future__ import annotations

import json

from forgeline.domain import TaskSpec
from forgeline.publish import GhRunner, run_gh


def fetch_issue_task(repo: str, number: int, gh: GhRunner = run_gh) -> TaskSpec:
    issue = json.loads(gh(["issue", "view", str(number), "--repo", repo, "--json", "number,title,body"]))
    return TaskSpec.from_issue_markdown(f"issue-{number}", issue["title"], issue.get("body") or "")
