import json

import pydantic
import pytest
from helpers import write

from forgeline.domain import Review
from forgeline.sandbox import LocalSandbox
from forgeline.tools.submit import parse_submission, strict_schema, submit_tool_definition
from forgeline.tools.toolbox import build_toolbox


def test_definitions_order_and_types(tmp_path, cfg):
    defs = build_toolbox("coder", tmp_path, LocalSandbox(tmp_path), cfg).definitions()
    assert [d.get("type", "custom") for d in defs] == ["text_editor_20250728", "bash_20250124", "custom"]
    assert defs[2]["name"] == "submit_change" and defs[2]["strict"] is True


def test_read_only_role_has_no_bash(tmp_path, cfg):
    names = [d["name"] for d in build_toolbox("reviewer", tmp_path, LocalSandbox(tmp_path), cfg).definitions()]
    assert names == ["str_replace_based_edit_tool", "submit_review"]


def test_strict_schema_is_closed_and_inlined():
    s = strict_schema(Review)
    assert s["additionalProperties"] is False and set(s["required"]) == {"verdict", "issues", "summary"}
    item = s["properties"]["issues"]["items"]
    assert item["additionalProperties"] is False and "$ref" not in json.dumps(s)
    assert item["properties"]["severity"]["enum"] == ["blocker", "major", "minor"]


def test_strict_schema_keeps_a_field_named_title():
    class Doc(pydantic.BaseModel):
        title: str
        body: str = "x"

    s = strict_schema(Doc)
    assert set(s["properties"]) == {"title", "body"} and set(s["required"]) == {"title", "body"}
    assert "default" not in s["properties"]["body"] and "title" not in s["properties"]["body"]


def test_submit_tool_definition_shape():
    d = submit_tool_definition("submit_plan")
    assert set(d) == {"name", "description", "strict", "input_schema"} and d["strict"] is True
    assert "$defs" not in d["input_schema"] and d["input_schema"]["required"] == ["steps", "test_strategy", "risks"]


def test_parse_submission_validates():
    with pytest.raises(pydantic.ValidationError):
        parse_submission("submit_review", {"verdict": "maybe", "issues": [], "summary": ""})
    ok = parse_submission("submit_review", {"verdict": "approve", "issues": [], "summary": "fine"})
    assert isinstance(ok, Review) and ok.verdict == "approve"


def test_dispatch_unknown_tool_is_error(tmp_path, cfg):
    assert build_toolbox("coder", tmp_path, LocalSandbox(tmp_path), cfg).dispatch("web_fetch", {}).is_error


def test_dispatch_routes_editor_and_bash_and_refuses_submit(tmp_path, cfg):
    write(tmp_path / "a.py", "x = 1\n")
    box = build_toolbox("coder", tmp_path, LocalSandbox(tmp_path), cfg)
    assert box.dispatch("str_replace_based_edit_tool", {"command": "view", "path": "a.py"}).content == "     1\tx = 1"
    assert box.dispatch("bash", {"command": 'python -c "print(42)"'}).content.startswith("exit_code: 0\n42")
    with pytest.raises(ValueError):
        box.dispatch("submit_change", {"summary": "s", "files_changed": []})
