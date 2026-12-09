import subprocess
import time
from uuid import uuid4

import pytest

from forgeline.sandbox.docker import DockerSandbox, docker_available, remove_labelled_containers

pytestmark = [pytest.mark.docker, pytest.mark.skipif(not docker_available(), reason="docker not running")]


def box(tmp_path, cfg):
    return DockerSandbox(tmp_path, cfg.sandbox, f"t-{uuid4().hex[:6]}")


def py(code):
    return ["python", "-c", code]


def test_non_root_and_workspace_shared(tmp_path, cfg):
    with box(tmp_path, cfg) as sb:
        assert sb.exec(py("import os; print(os.getuid())"), 30).stdout.strip() == "1000"
        assert sb.exec(py("open('/workspace/out.txt','w').write('x')"), 30).exit_code == 0
    assert (tmp_path / "out.txt").read_text() == "x"


def test_network_disabled_and_root_fs_read_only(tmp_path, cfg):
    with box(tmp_path, cfg) as sb:
        assert sb.exec(py("import socket; socket.create_connection(('1.1.1.1', 53), timeout=3)"), 30).exit_code != 0
        assert sb.exec(py("open('/etc/x','w')"), 30).exit_code != 0


def test_timeout_kills_command(tmp_path, cfg):
    with box(tmp_path, cfg) as sb:
        t0 = time.monotonic()
        r = sb.exec(py("import time; time.sleep(30)"), 2)
        assert r.timed_out and time.monotonic() - t0 < 15


def test_git_works_on_the_bind_mount(tmp_path, cfg):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    with box(tmp_path, cfg) as sb:
        assert sb.exec(["git", "status"], 30).exit_code == 0


def test_context_manager_removes_container_on_exception(tmp_path, cfg):
    sb = box(tmp_path, cfg)
    with pytest.raises(RuntimeError), sb:
        raise RuntimeError("boom")
    ps = ["docker", "ps", "-a", "--format", "{{.Names}}"]
    names = subprocess.run(ps, capture_output=True, text=True, check=False).stdout
    assert sb.container_name not in names


def test_remove_labelled_containers(tmp_path, cfg):
    box(tmp_path, cfg).start()
    assert remove_labelled_containers() >= 1
