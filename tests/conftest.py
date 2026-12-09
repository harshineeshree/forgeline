import pytest

from forgeline.config import load_config


@pytest.fixture
def cfg(tmp_path):
    return load_config(
        overrides={
            "runs_dir": tmp_path / "runs",
            "db_path": tmp_path / "runs" / "f.db",
            "sandbox.kind": "local",
            "security.enabled": False,
        }
    )
