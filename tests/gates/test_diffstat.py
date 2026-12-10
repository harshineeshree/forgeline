from forgeline.gates.diffstat import parse_unified_diff

DIFF = """diff --git a/app/calc.py b/app/calc.py
--- a/app/calc.py
+++ b/app/calc.py
@@ -3,0 +4,3 @@ def add(a, b):
+
+def multiply(a, b):
+    return a * b
diff --git a/tests/test_calc.py b/tests/test_calc.py
--- a/tests/test_calc.py
+++ b/tests/test_calc.py
@@ -1,1 +1,1 @@
-from app.calc import add
+from app.calc import add, multiply
"""


def test_parse_unified_diff():
    d = parse_unified_diff(DIFF)
    assert d.files == ["app/calc.py", "tests/test_calc.py"] and (d.lines_added, d.lines_deleted) == (4, 1)
    assert d.added_lines["app/calc.py"] == {4, 5, 6}


def test_new_and_deleted_files():
    d = parse_unified_diff(
        "--- /dev/null\n+++ b/app/n.py\n@@ -0,0 +1,2 @@\n+a\n+b\n--- a/app/old.py\n+++ /dev/null\n@@ -1,1 +0,0 @@\n-x\n"
    )
    assert d.files == ["app/n.py", "app/old.py"] and d.added_lines["app/n.py"] == {1, 2} and d.lines_deleted == 1


def test_context_lines_advance_and_no_newline_marker_is_ignored():
    d = parse_unified_diff(
        "--- a/app/m.py\n+++ b/app/m.py\n@@ -1,3 +1,4 @@\n a = 1\n-b = 2\n+b = 3\n+c = 4\n d = 5\n"
        "\\ No newline at end of file\n"
    )
    assert d.added_lines["app/m.py"] == {2, 3} and (d.lines_added, d.lines_deleted) == (2, 1)


def test_added_lines_that_look_like_headers_are_content():
    d = parse_unified_diff("--- a/app/m.py\n+++ b/app/m.py\n@@ -1,0 +2,2 @@\n+++x\n+--- y\n")
    assert d.files == ["app/m.py"] and d.added_lines["app/m.py"] == {2, 3} and d.lines_added == 2
