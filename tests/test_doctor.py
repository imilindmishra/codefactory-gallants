import json

import pytest

from factory import doctor

GOOD = {"git": (0, "git version 2.43.0"), "docker": (0, "29.1.3"), "harbor": (0, "0.25.0")}


@pytest.fixture
def root(tmp_path, monkeypatch):
    (tmp_path / "factory.toml").write_text(
        '[doctor]\nharbor_version_prefix = "0.25."\nmin_free_gb = 0\n'
        '[providers.primary]\nbase_url = "http://x/v1"\napi_key_env = "FAKE_KEY_A"\n'
        '[providers.secondary]\nbase_url = "http://y/v1"\napi_key_env = "FAKE_KEY_B"\n'
    )
    (tmp_path / "BLOCKED.md").write_text("# BLOCKED\n\n(none)\n")
    monkeypatch.delenv("FAKE_KEY_A", raising=False)
    monkeypatch.delenv("FAKE_KEY_B", raising=False)
    return tmp_path


def fake_run(table):
    def run(cmd):
        key = "buildx" if cmd[:2] == ["docker", "buildx"] else cmd[0].rsplit("/", 1)[-1]
        return table.get(key, (0, "buildx 0.30.1"))

    return run


def test_all_present_exits_zero_and_writes_env_json(root, monkeypatch):
    monkeypatch.setattr(doctor, "_run", fake_run(GOOD))
    assert doctor.run(root) == 0
    report = json.loads((root / "reports" / "env.json").read_text())
    assert report["ok"] is True and report["mode"] == "code-only"
    assert report["api_keys_present"] == {"FAKE_KEY_A": False, "FAKE_KEY_B": False}
    assert (root / "BLOCKED.md").read_text() == "# BLOCKED\n\n(none)\n"


def test_key_is_reported_by_name_never_by_value(root, monkeypatch):
    monkeypatch.setattr(doctor, "_run", fake_run(GOOD))
    monkeypatch.setenv("FAKE_KEY_B", "sk-very-secret")
    assert doctor.run(root) == 0
    text = (root / "reports" / "env.json").read_text()
    assert json.loads(text)["mode"] == "live"
    assert json.loads(text)["api_keys_present"]["FAKE_KEY_B"] is True
    assert "sk-very-secret" not in text


@pytest.mark.parametrize(
    ("tool", "result", "name"),
    [
        ("harbor", (0, "0.24.3"), "harbor"),
        ("harbor", (127, "harbor: not found"), "harbor"),
        ("docker", (1, "Cannot connect to the Docker daemon"), "docker_daemon"),
        ("git", (127, "git: not found"), "git"),
        ("buildx", (1, "docker: unknown command: docker buildx"), "docker_buildx"),
    ],
    ids=["harbor-wrong-version", "harbor-absent", "docker-down", "git-absent", "buildx-absent"],
)
def test_missing_tool_fails_and_is_listed_in_blocked(root, monkeypatch, tool, result, name):
    monkeypatch.setattr(doctor, "_run", fake_run({**GOOD, tool: result}))
    assert doctor.run(root) == 1
    blocked = (root / "BLOCKED.md").read_text()
    assert f"- {name}:" in blocked and "(none)" in blocked
    # A second failing run replaces the section instead of stacking another one.
    assert doctor.run(root) == 1
    assert (root / "BLOCKED.md").read_text().count(doctor.START) == 1
    # Once the host is fixed the section goes away.
    monkeypatch.setattr(doctor, "_run", fake_run(GOOD))
    assert doctor.run(root) == 0
    assert doctor.START not in (root / "BLOCKED.md").read_text()


def test_low_disk_fails(root, monkeypatch):
    monkeypatch.setattr(doctor, "_run", fake_run(GOOD))
    (root / "factory.toml").write_text(
        (root / "factory.toml").read_text().replace("min_free_gb = 0", "min_free_gb = 10000000")
    )
    assert doctor.run(root) == 1
    assert "- disk_space:" in (root / "BLOCKED.md").read_text()


def test_run_reports_absent_binary():
    assert doctor._run(["definitely-not-a-real-binary-xyz"])[0] == 127
