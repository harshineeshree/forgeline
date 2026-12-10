import pytest
from helpers import write


@pytest.fixture
def mini(tmp_path):
    """A tiny project (no git): app/calc.py with add(), pytest and coverage configured."""
    root = tmp_path / "mini"
    write(root / "app" / "__init__.py", "")
    write(root / "app" / "calc.py", "def add(a, b):\n    return a + b\n")
    write(
        root / "pyproject.toml",
        '[tool.pytest.ini_options]\npythonpath = ["."]\n\n[tool.coverage.run]\nrelative_files = true\n',
    )
    return root
