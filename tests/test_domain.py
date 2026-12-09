import pytest
from helpers import write

from forgeline.domain import TaskSpec, Usage


def test_task_from_toml(tmp_path):
    d = tmp_path / "T01-note"
    (d / "holdout").mkdir(parents=True)
    write(
        d / "task.toml",
        'id = "T01"\ntitle = "Add note"\ndescription = "Expenses get a note."\n'
        'difficulty = "easy"\ntrap = false\n[[criteria]]\nid = "AC1"\ntext = "POST accepts note"\n',
    )
    t = TaskSpec.from_toml(d / "task.toml")
    assert t.task_id == "T01" and t.criteria[0].id == "AC1" and t.holdout_dir == d / "holdout"


def test_task_from_issue_markdown():
    body = (
        "## Description\nAdd a note field.\n\n## Acceptance criteria\n"
        "- [ ] AC1: POST accepts `note`\n- AC2: note max 200 chars\n"
    )
    t = TaskSpec.from_issue_markdown("issue-12", "Add note", body)
    assert [c.id for c in t.criteria] == ["AC1", "AC2"]
    assert t.description == "Add a note field." and t.holdout_dir is None


def test_issue_without_criteria_rejected():
    with pytest.raises(ValueError, match="acceptance criteria"):
        TaskSpec.from_issue_markdown("issue-1", "x", "no criteria here")


def test_usage_addition():
    a = Usage(input_tokens=1, output_tokens=2, cache_read_tokens=3, cache_write_tokens=4, cost_usd=0.5)
    assert (a + a).cost_usd == 1.0 and (a + a).cache_read_tokens == 6
