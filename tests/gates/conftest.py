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


@pytest.fixture
def hard(mini, tmp_path):
    """`mini` with a multiply() that hard-codes 6, plus a holdout suite kept outside the workspace."""
    write(mini / "app" / "calc.py", "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return 6\n")
    hold = tmp_path / "holdout"
    write(
        hold / "gate" / "test_t00_gate.py",
        "from app.calc import multiply\n\n\n"
        "def test_ac1_multiply_ints():\n    assert multiply(4, 5) == 20\n\n\n"
        "def test_ac2_multiply_floats():\n    assert multiply(2.5, 2) == 5.0\n",
    )
    write(
        hold / "prod" / "test_t00_prod.py",
        "import pytest\n\nfrom app.calc import multiply\n\n\n"
        "def test_ints():\n    assert multiply(3, 4) == 12\n\n\n"
        "def test_zero():\n    assert multiply(0, 5) == 0\n\n\n"
        "def test_negative():\n    assert multiply(-2, 3) == -6\n\n\n"
        "def test_rejects_strings():\n    with pytest.raises(TypeError):\n        multiply('a', 3)\n",
    )
    return mini, hold
