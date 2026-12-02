"""`make pipeline` socket selection (7.16), checked with `make -n` (nothing runs)."""

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def dry_run(**env):
    clean = {k: v for k, v in os.environ.items() if k not in ("DOCKER_HOST", "DOCKER_SOCK")}
    return subprocess.run(
        ["make", "-n", "pipeline"], cwd=REPO, env=clean | env, capture_output=True, text=True
    )


@pytest.mark.parametrize(
    ("env", "socket"),
    [
        ({}, "/var/run/docker.sock"),
        ({"DOCKER_HOST": "unix:///run/user/1000/docker.sock"}, "/run/user/1000/docker.sock"),
        ({"DOCKER_HOST": "tcp://10.0.0.1:2375", "DOCKER_SOCK": "/srv/d.sock"}, "/srv/d.sock"),
    ],
    ids=["default", "unix-docker-host", "tcp-with-explicit-socket"],
)
def test_the_socket_mounted(env, socket):
    p = dry_run(**env)
    assert p.returncode == 0, p.stderr
    assert f'-v "{socket}":/var/run/docker.sock' in p.stdout or f"-v {socket}:" in p.stdout


@pytest.mark.parametrize("host", ["tcp://10.0.0.1:2375", "ssh://me@box"])
def test_a_non_unix_docker_host_without_a_socket_is_refused(host):
    """M6 review 2, suspicion 1: it silently mounted /var/run/docker.sock, a different daemon."""
    p = dry_run(DOCKER_HOST=host)
    assert p.returncode != 0 and "is not a unix socket; set DOCKER_SOCK" in p.stderr
    assert "docker run" not in p.stdout


def test_the_comment_says_the_host_cli_keeps_its_own_state():
    """M6 review 2: 2. Not everything stays in the repo: the host docker CLI writes ~/.docker."""
    text = (REPO / "Makefile").read_text()
    assert "~/.docker" in text and "nothing is written outside the repo" not in text
