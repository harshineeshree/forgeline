from forgeline.tools.policy import ROLE_POLICIES


def test_role_policies():
    c, t = ROLE_POLICIES["coder"], ROLE_POLICIES["tester"]
    assert c.may_write("app/main.py") and not c.may_write("tests/test_x.py") and not c.may_write(".github/w.yml")
    assert t.may_write("tests/test_x.py") and not t.may_write("app/main.py")
    assert ROLE_POLICIES["coder_with_tests"].may_write("tests/test_x.py")
    for r in ("planner", "reviewer"):
        assert not ROLE_POLICIES[r].may_write("a.py") and not ROLE_POLICIES[r].bash
