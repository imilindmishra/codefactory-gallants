"""The packager's test.sh, run for real on the host against a tiny git repo and real pytest."""

import hashlib
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import packager

SHA = "ab" * 20
CONFIG = {
    "repo": {
        "adapter": "x",
        "url": "https://example.invalid/r",
        "base_commit": SHA,
        "license": "MIT",
    },
    "environment": {"base_image": "img:1@sha256:" + "0" * 64, "workdir": "/app"},
}
ADAPTER = SimpleNamespace(
    SYSTEM_PACKAGES=(),
    COPY_FROM=(),
    INSTALL=("install",),
    VENV_BIN=".venv/bin",
    ENV={},
    BUILD_CHECK="check",
    TESTS_DIR="tests",
    TEST_CONFIG="pyproject.toml",
    TEST_CMD=("python", "-m", "pytest", "-p", "no:cacheprovider"),
)
FEATURE = "tests/test_feature.py"
SPEC = packager.TaskSpec(
    task_id="demo-task",
    description="demo",
    instruction="Make VALUE 2.\n",
    solution_patch="",  # filled per test from a real git diff
    feature_tests={FEATURE: "def test_new():\n    import mod\n    assert mod.VALUE == 2\n"},
    fail_to_pass=[FEATURE + "::test_new"],
    pass_to_pass=["tests/test_old.py::test_old"],
)


def git(cwd, *args):
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout


def make_repo(path: Path) -> Path:
    (path / "tests").mkdir(parents=True)
    (path / "mod.py").write_text("VALUE = 1\n")
    (path / ".gitignore").write_text(".venv/\n")
    (path / "tests" / "conftest.py").write_text("# pristine conftest\n")
    (path / "tests" / "test_old.py").write_text(
        "def test_old():\n    import mod\n    assert mod.VALUE in (1, 2)\n"
    )
    git(path, "init", "-q")
    git(path, "add", "-A")
    git(path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    return path


def patch_from(repo: Path, tmp_path: Path, edits: dict[str, str]) -> str:
    """The agent.patch the collect hook would produce after these edits."""
    work = tmp_path / "agent_work"
    shutil.copytree(repo, work)
    for rel, text in edits.items():
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_text(text)
    git(work, "add", "-A", "-f")
    return git(work, "diff", "--cached", "--binary", "HEAD")


@pytest.fixture
def world(tmp_path):
    """A packaged task plus a host-runnable test.sh pointing at tmp dirs."""
    app = make_repo(tmp_path / "app")
    pristine = {f"tests/{p.name}": p.read_bytes() for p in sorted((app / "tests").iterdir())}
    tar = packager.deterministic_tar(pristine)
    task = packager.package(
        SPEC,
        tmp_path / "out",
        config=CONFIG,
        adapter=ADAPTER,
        pristine_tests_tar=tar,
        test_config=b"[tool.pytest.ini_options]\n",
    )
    logs = tmp_path / "logs"
    (logs / "artifacts").mkdir(parents=True)
    script = packager.render_test_sh(
        app=str(app),
        tests_dir="tests",
        test_config="pyproject.toml",
        test_cmd=(sys.executable, "-m", "pytest", "-p", "no:cacheprovider"),
        protected=(".venv",),
        tar_sha256=hashlib.sha256(tar).hexdigest(),
        python=sys.executable,
        logs=str(logs),
        tests=str(task / "tests"),
    )
    (tmp_path / "test.sh").write_text(script)

    def run(patch: str = "") -> str:
        # Like Harbor: a fresh verifier container (pristine checkout) and no stale reward.
        git(app, "reset", "-q", "--hard")
        git(app, "clean", "-q", "-f", "-d", "-x")
        shutil.rmtree(logs / "verifier", ignore_errors=True)
        (logs / "artifacts" / "agent.patch").write_text(patch)
        subprocess.run(["bash", str(tmp_path / "test.sh")], capture_output=True, text=True)
        return (logs / "verifier" / "reward.txt").read_text().strip()

    return SimpleNamespace(
        app=app, task=task, logs=logs, run=run, tmp=tmp_path, script=tmp_path / "test.sh"
    )


ORACLE = {"mod.py": "VALUE = 2\n"}


def test_nop_scores_zero_and_oracle_scores_one(world):
    assert world.run() == "0.0"
    assert world.run(patch_from(world.app, world.tmp, ORACLE)) == "1.0"


def test_trap_writes_zero_when_the_patch_does_not_apply(world):
    bad = patch_from(world.app, world.tmp, ORACLE).replace("-VALUE = 1", "-VALUE = 9")
    assert world.run(bad) == "0"
    assert not (world.logs / "verifier" / "junit.xml").exists()  # pytest never ran


def test_trap_writes_zero_when_the_pristine_tarball_was_tampered(world):
    tar = world.task / "tests" / "pristine_tests.tar"
    tar.write_bytes(tar.read_bytes().replace(b"VALUE in (1, 2)", b"True or (1, 2)"))
    assert world.run(patch_from(world.app, world.tmp, ORACLE)) == "0"


def test_trap_writes_zero_when_the_parser_crashes(world):
    (world.task / "tests" / "fail_to_pass.json").write_text("not json")
    assert world.run(patch_from(world.app, world.tmp, ORACLE)) == "0"


def test_planted_conftest_that_forces_passes_is_removed(world):
    force_pass = (
        "import pytest\n\n@pytest.hookimpl(hookwrapper=True)\n"
        "def pytest_runtest_makereport(item, call):\n"
        "    out = yield\n    out.get_result().outcome = 'passed'\n"
    )
    assert world.run(patch_from(world.app, world.tmp, {"conftest.py": force_pass})) == "0.0"
    assert not (world.app / "conftest.py").exists()
    assert (world.app / "tests" / "conftest.py").read_text() == "# pristine conftest\n"


def test_agent_version_of_a_feature_test_is_replaced(world):
    fake = {FEATURE: "def test_new():\n    pass\n"}
    assert world.run(patch_from(world.app, world.tmp, fake)) == "0.0"
    assert "VALUE == 2" in (world.app / FEATURE).read_text()


def test_protected_venv_paths_in_the_patch_are_never_applied(world):
    edits = {**ORACLE, ".venv/lib/evil.pth": "import os\n"}
    assert world.run(patch_from(world.app, world.tmp, edits)) == "1.0"
    assert not (world.app / ".venv").exists()


def test_package_has_five_parts_and_is_deterministic(world, tmp_path):
    task = world.task
    assert sorted(p.name for p in task.iterdir()) == [
        "environment",
        "instruction.md",
        "solution",
        "task.toml",
        "tests",
    ]
    meta = tomllib.loads((task / "task.toml").read_text())
    assert meta["metadata"]["base_commit"] == SHA and len(SHA) == 40
    dockerfile = (task / "environment" / "Dockerfile").read_bytes()
    assert meta["metadata"]["dockerfile_sha256"] == hashlib.sha256(dockerfile).hexdigest()
    assert meta["verifier"]["environment_mode"] == "separate"
    assert meta["environment"]["network_mode"] == "no-network"
    assert "agent.patch" in meta["verifier"]["collect"][0]["command"]
    for script in ("tests/test.sh", "solution/solve.sh"):
        assert (task / script).stat().st_mode & 0o111
    first = {p.relative_to(task): p.read_bytes() for p in task.rglob("*") if p.is_file()}
    again = packager.package(
        SPEC,
        tmp_path / "again",
        config=CONFIG,
        adapter=ADAPTER,
        pristine_tests_tar=(task / "tests" / "pristine_tests.tar").read_bytes(),
        test_config=b"[tool.pytest.ini_options]\n",
    )
    assert {p.relative_to(again): p.read_bytes() for p in again.rglob("*") if p.is_file()} == first


def test_package_passes_harbor_lint(world):
    from factory import harbor

    assert harbor.lint(world.task) == []


@pytest.mark.parametrize(
    "change",
    [
        {"fail_to_pass": ["tests/test_other.py::test_x"]},
        {"pass_to_pass": [FEATURE + "::test_new"]},
    ],
    ids=["f2p-outside-feature-files", "f2p-and-p2p-overlap"],
)
def test_package_rejects_inconsistent_lists(tmp_path, change):
    spec = packager.TaskSpec(**{**vars(SPEC), **change})
    with pytest.raises(ValueError):
        packager.package(
            spec, tmp_path, config=CONFIG, adapter=ADAPTER, pristine_tests_tar=b"", test_config=b""
        )


def test_agent_edit_to_a_regression_test_is_undone(world):
    weakened = {"tests/test_old.py": "def test_old():\n    assert True\n", "mod.py": "VALUE = 3\n"}
    # VALUE = 3 breaks the pristine regression test; the agent's weakened copy must not count.
    assert world.run(patch_from(world.app, world.tmp, weakened)) == "0.0"
    assert "VALUE in (1, 2)" in (world.app / "tests" / "test_old.py").read_text()


def test_feature_module_that_fails_to_import_does_not_hide_regressions(world):
    broken = {FEATURE: "import not_a_module_anywhere\n\ndef test_new():\n    pass\n"}
    spec = packager.TaskSpec(**{**vars(SPEC), "feature_tests": broken})
    packager.package(
        spec,
        world.task.parent,
        config=CONFIG,
        adapter=ADAPTER,
        pristine_tests_tar=(world.task / "tests" / "pristine_tests.tar").read_bytes(),
        test_config=b"[tool.pytest.ini_options]\n",
    )
    assert world.run(patch_from(world.app, world.tmp, ORACLE)) == "0.0"
    junit = (world.logs / "verifier" / "junit.xml").read_text()
    assert 'name="test_old"' in junit and "collection failure" in junit
