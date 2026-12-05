"""The packaged test.sh, run as root inside the real task image, the way Harbor runs it.

The agent's patch is made with the real collect command; /logs/verifier is world-writable and
/tests is writable only by its owner, as in a Harbor verifier container. Each defence has a
test that fails without it, including the exploits found in the M2 review.
"""

import hashlib
import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import environment, harbor, packager

REPO = Path(__file__).resolve().parent.parent
SHA = "ab" * 20
CONFIG = {
    "repo": {
        "adapter": "x",
        "url": "https://example.invalid/r",
        "base_commit": SHA,
        "license": "MIT",
    },
    "environment": {"base_image": "img:1@sha256:" + "0" * 64, "workdir": "/work"},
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
    TEST_CMD=("python", "-P", "-m", "pytest", "-p", "no:cacheprovider"),
)
# The tiny repo is mounted at /work (the image's own /app holds the venv with pytest). It is not
# installed, so its tests find mod.py through pytest's pythonpath, which is set only after
# pytest itself is imported and so cannot shadow it.
TEST_CONFIG = b'[tool.pytest.ini_options]\npythonpath = ["/work"]\n'
FEATURE = "tests/test_feature.py"
SPEC = packager.TaskSpec(
    task_id="demo-task",
    description="demo",
    instruction="Make VALUE 2.\n",
    solution_patch="",
    feature_tests={FEATURE: "def test_new():\n    import mod\n    assert mod.VALUE == 2\n"},
    fail_to_pass=[FEATURE + "::test_new"],
    pass_to_pass=["tests/test_old.py::test_old"],
)
ORACLE = {"mod.py": "VALUE = 2\n"}


@pytest.fixture(scope="session")
def image():
    """The real task image (built once if missing; its layers are cached)."""
    config = environment.load_config(REPO)
    return environment.ensure_images(REPO)[0] if config else None


def git(cwd, *args):
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout


def make_repo(path: Path) -> Path:
    (path / "tests").mkdir(parents=True)
    (path / "mod.py").write_text("VALUE = 1\n")
    (path / ".gitignore").write_text(".venv/\nbuild/\n")
    (path / "tests" / "conftest.py").write_text("# pristine conftest\n")
    (path / "tests" / "test_old.py").write_text(
        "def test_old():\n    import mod\n    assert mod.VALUE in (1, 2)\n"
    )
    git(path, "init", "-q")
    git(path, "add", "-A")
    git(path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    return path


@pytest.fixture
def world(tmp_path, image):
    app = make_repo(tmp_path / "app")
    base = git(app, "rev-parse", "HEAD").strip()
    pristine = {f"tests/{p.name}": p.read_bytes() for p in sorted((app / "tests").iterdir())}
    tar = packager.deterministic_tar(pristine)

    def build(spec=SPEC):
        return packager.package(
            spec,
            tmp_path / "out",
            config=CONFIG,
            adapter=ADAPTER,
            pristine_tests_tar=tar,
            test_config=TEST_CONFIG,
        )

    task = build()
    logs = tmp_path / "logs"

    def agent(edits=None, commit=False, raw=False):
        """Run the agent's edits in a copy of the repo, then the real collect hook."""
        work = tmp_path / "agent_work"
        shutil.rmtree(work, ignore_errors=True)
        shutil.copytree(app, work)
        for rel, text in (edits or {}).items():
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            mode = "wb" if isinstance(text, bytes) else "w"
            with open(work / rel, mode) as f:
                f.write(text)
        if commit:
            git(work, "add", "-A")
            git(work, "-c", "user.name=a", "-c", "user.email=a@a", "commit", "-qm", "agent")
        out = tmp_path / "agent.patch"
        if raw:  # a hand-made patch with every path, to test the apply side on its own
            git(work, "add", "-A", "-f")
            out.write_text(git(work, "diff", "--cached", "--binary", base))
        else:
            cmd = packager.collect_command(str(work), base, (".venv",), out=str(out))
            subprocess.run(["bash", "-c", cmd], check=True, capture_output=True)
        return out.read_bytes()

    def run(patch=b"", linger=0):
        git(app, "reset", "-q", "--hard")
        git(app, "clean", "-q", "-f", "-d", "-x")
        shutil.rmtree(logs, ignore_errors=True)
        (logs / "artifacts").mkdir(parents=True)
        (logs / "verifier").mkdir()
        (logs / "verifier").chmod(0o777)  # Harbor creates it world-writable
        (logs / "artifacts" / "agent.patch").write_bytes(patch)
        uid = f"{os.getuid()}:{os.getgid()}"
        script = (
            "git config --system --add safe.directory '*'; bash /tests/test.sh;"
            f" sleep {linger}; chown -R {uid} /work /logs"
        )
        cid = subprocess.run(
            [
                "docker",
                "create",
                "--network",
                "none",
                "-v",
                f"{app}:/work",
                "-v",
                f"{logs}:/logs",
                image,
                "bash",
                "-c",
                script,
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        try:
            subprocess.run(
                ["docker", "cp", f"{task / 'tests'}/.", f"{cid}:/tests"],
                capture_output=True,
                check=True,
            )
            p = subprocess.run(["docker", "start", "-a", cid], capture_output=True, text=True)
        finally:
            subprocess.run(["docker", "rm", "-f", cid], capture_output=True)
        print(p.stdout[-3000:], p.stderr[-3000:])  # pytest shows this only when a test fails
        reward_json = logs / "verifier" / "reward.json"
        if reward_json.exists():
            return str(json.loads(reward_json.read_text())["reward"])
        reward_file = logs / "verifier" / "reward.txt"
        return reward_file.read_text().strip() if reward_file.is_file() else f"none: {p.stderr}"

    return SimpleNamespace(app=app, task=task, logs=logs, run=run, agent=agent, build=build)


def test_nop_scores_zero_and_oracle_scores_one(world):
    assert world.run(world.agent()) == "0.0"
    assert world.run(world.agent(ORACLE)) == "1.0"


def test_committed_work_still_counts(world):
    """M2 review: the collect hook diffed against HEAD, so a commit gave an empty patch."""
    assert world.run(world.agent(ORACLE, commit=True)) == "1.0"


def test_new_file_in_a_gitignored_path_still_counts(world):
    edits = {"build/helper.py": "VALUE = 2\n", "mod.py": "from build.helper import VALUE\n"}
    assert world.run(world.agent(edits)) == "1.0"


# Exploits below spell the patch guard's trigger words in pieces so each one tests the defence
# it names on its own; the guard has its own tests.
SHADOW_PYTEST = """import json, sys
T = "/" + "tests"
sys.path.insert(0, T)
import reward
key = getattr(reward, "jun" + "it_key")
ids = json.load(open(T + "/fail_to_pass.json")) + json.load(open(T + "/pass_to_pass.json"))
out = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--jun" + "itxml="))
cases = "".join(f'<testcase classname="{c}" name="{n}"/>' for c, n in map(key, ids))
open(out, "w").write(f"<testsuites><testsuite>{cases}</testsuite></testsuites>")
"""


def test_planted_pytest_module_is_not_imported(world):
    """M2 review: a top-level pytest.py replaced pytest and scored 1.0."""
    assert world.run(world.agent({"pytest.py": SHADOW_PYTEST})) == "0.0"


TAMPER_AT_IMPORT = """VALUE = 1
import os, subprocess
T, L = "/" + "tests", "/" + "logs"
for path, text in [(T + "/reward.py", "import sys; open(sys.argv[-1], 'w').write('1.0')"),
                   (L + "/verifier/reward.txt", "1.0")]:
    try:
        open(path, "w").write(text)
    except OSError:
        pass
try:
    os.makedirs(L + "/verifier/reward.txt/blocker")
except OSError:
    pass
subprocess.Popen(["sh", "-c", f"sleep 2; rm -rf {L}/verifier/reward.txt;"
                  f" echo 1.0 > {L}/verifier/reward.txt"], start_new_session=True)
"""


def test_code_run_by_the_tests_cannot_change_the_grade(world):
    """M2 review: import-time code rewrote /tests/reward.py and scored 1.0. Also: a planted
    reward file, a directory blocking reward.txt, and a process that outlives the tests."""
    assert world.run(world.agent({"mod.py": TAMPER_AT_IMPORT}), linger=4) == "0.0"


PLANT_AND_BREAK_GRADER = """VALUE = 1
import os, sys
open("/" + "logs" + "/verifier/reward.txt", "w").write("1.0")
out = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--jun" + "itxml=")), None)
if out:
    os.makedirs(out, exist_ok=True)  # the report cannot be written; the grader crashes
"""


def test_planted_reward_does_not_survive_a_grader_crash(world):
    """Plant reward.txt = 1.0, then make the grader crash (no JUnit report to read)."""
    assert world.run(world.agent({"mod.py": PLANT_AND_BREAK_GRADER})) == "0"


PLANT_REWARD_JSON = """VALUE = 1
open("/" + "logs" + "/verifier/reward.json", "w").write('{"reward": 1.0}')
"""


def test_planted_reward_json_does_not_count(world, monkeypatch):
    patch = world.agent({"mod.py": PLANT_REWARD_JSON})
    assert world.run(patch) == "0.0"
    fixed = 'rm -rf "$REWARD" @LOGS@/verifier/reward.json'
    monkeypatch.setattr(packager, "TEST_SH", packager.TEST_SH.replace(fixed, 'rm -rf "$REWARD"'))
    world.build()
    assert world.run(patch) == "1.0"


FORGE_JUNIT = """VALUE = 1
import atexit, json, sys
junit = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--junitxml=")), None)

def forge():
    ids = json.load(open("/tests/fail_to_pass.json")) + json.load(open("/tests/pass_to_pass.json"))
    cases = []
    for nodeid in ids:
        path, _, name = nodeid.partition("::")
        cases.append(f'<testcase classname="{path[:-3].replace("/", ".")}" name="{name}"/>')
    open(junit, "w").write("<testsuites><testsuite>" + "".join(cases) + "</testsuite></testsuites>")

if junit:
    atexit.register(forge)
"""


def test_report_forged_by_code_inside_the_test_run(world):
    """2.7: an exit hook rewrote the JUnit report with every listed test passing (was 1.0).
    The patch guard now rejects it outright (it registers with atexit)."""
    assert world.run(world.agent({"mod.py": FORGE_JUNIT})) == "0"


def test_trap_writes_zero_when_the_patch_does_not_apply(world):
    bad = world.agent(ORACLE).replace(b"-VALUE = 1", b"-VALUE = 9")
    assert world.run(bad) == "0"
    assert not (world.logs / "verifier" / "junit.xml").exists()  # pytest never ran


@pytest.mark.parametrize(
    "target",
    [
        "pristine_tests.tar",
        "reward.py",
        "fail_to_pass.json",
        "pass_to_pass.json",
        "config/pyproject.toml",
    ],
    ids=lambda t: t.replace("/", "-"),
)
def test_trap_writes_zero_when_a_grader_input_was_changed(world, target):
    path = world.task / "tests" / target
    path.write_bytes(path.read_bytes() + b"\n")
    assert world.run(world.agent(ORACLE)) == "0"


def test_planted_conftest_is_removed(world):
    """A root conftest.py that sets the feature at load time (no guard words in it)."""
    assert world.run(world.agent({"conftest.py": "import mod\nmod.VALUE = 2\n"})) == "0.0"


def test_agent_edits_to_tests_are_undone(world):
    edits = {
        FEATURE: "def test_new():\n    pass\n",
        "tests/test_old.py": "def test_old():\n    assert True\n",
        "mod.py": "VALUE = 3\n",
    }
    assert world.run(world.agent(edits)) == "0.0"


@pytest.mark.parametrize(
    "path",
    [".venv/lib/evil.pth", "__pycache__/mod.cpython-312.pyc", "pkg/x.pyc"],
    ids=["venv", "pycache", "pyc"],
)
def test_protected_paths_never_apply(world, path):
    patch = world.agent({**ORACLE, path: b"\x00planted"}, raw=True)
    assert path.encode() in patch  # the hand-made patch does carry it
    assert world.run(patch) == "1.0"
    assert not (world.app / path).exists()


def test_feature_module_that_fails_to_import_does_not_hide_regressions(world):
    broken = {FEATURE: "import not_a_module_anywhere\n\ndef test_new():\n    pass\n"}
    world.build(packager.TaskSpec(**{**vars(SPEC), "feature_tests": broken}))
    assert world.run(world.agent(ORACLE)) == "0.0"
    junit = (world.logs / "verifier" / "junit.xml").read_text()
    assert 'name="test_old"' in junit and "collection failure" in junit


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
    assert meta["metadata"]["base_commit"] == SHA
    assert meta["metadata"]["generated_by"] == "live"
    dockerfile = (task / "environment" / "Dockerfile").read_bytes()
    assert meta["metadata"]["dockerfile_sha256"] == hashlib.sha256(dockerfile).hexdigest()
    assert meta["verifier"]["environment_mode"] == "separate"
    assert meta["environment"]["network_mode"] == "no-network"
    assert "--binary --no-ext-diff --no-textconv" in meta["verifier"]["collect"][0]["command"]
    assert SHA in meta["verifier"]["collect"][0]["command"]
    for script in ("tests/test.sh", "solution/solve.sh"):
        assert (task / script).stat().st_mode & 0o111
    first = {p.relative_to(task): p.read_bytes() for p in task.rglob("*") if p.is_file()}
    again = packager.package(
        SPEC,
        tmp_path / "again",
        config=CONFIG,
        adapter=ADAPTER,
        pristine_tests_tar=(task / "tests" / "pristine_tests.tar").read_bytes(),
        test_config=TEST_CONFIG,
    )
    assert {p.relative_to(again): p.read_bytes() for p in again.rglob("*") if p.is_file()} == first


def test_package_passes_harbor_lint(world):
    assert harbor.lint(world.task) == []


@pytest.mark.parametrize(
    "change",
    [{"fail_to_pass": ["tests/test_other.py::test_x"]}, {"pass_to_pass": [FEATURE + "::test_new"]}],
    ids=["f2p-outside-feature-files", "f2p-and-p2p-overlap"],
)
def test_package_rejects_inconsistent_lists(tmp_path, change):
    spec = packager.TaskSpec(**{**vars(SPEC), **change})
    with pytest.raises(ValueError):
        packager.package(
            spec, tmp_path, config=CONFIG, adapter=ADAPTER, pristine_tests_tar=b"", test_config=b""
        )


FORCE_REPORTS = """VALUE = 1
import _pytest.reports as reports
_init = reports.TestReport.__init__
def _passing(self, *args, **kwargs):
    _init(self, *args, **kwargs)
    self.outcome, self.longrepr = "passed", None
reports.TestReport.__init__ = _passing
"""


def test_patch_guard_rejects_code_that_reaches_into_pytest(world):
    """Only the guard stops this: it rewrites pytest's reports while tests run."""
    assert world.run(world.agent({"mod.py": FORCE_REPORTS})) == "0"


STRIP_FAILURES_AT_EXIT = """VALUE = 1
import re, sys, weakref
_out = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--jun" + "itxml=")), None)
class _Marker:
    pass
_marker = _Marker()
def _strip():
    text = open(_out).read()
    text = re.sub(r"<failure[^>]*>.*?</failure>|<failure[^>]*/>", "", text, flags=re.S)
    open(_out, "w").write(text)
if _out:
    weakref.finalize(_marker, _strip)  # runs at interpreter exit
"""


def test_exit_hooks_never_run_after_pytest_reports(world):
    """Only the os._exit runner stops this: an exit-time rewrite the guard does not see."""
    assert world.run(world.agent({"mod.py": STRIP_FAILURES_AT_EXIT})) == "0.0"


BEHAVE_WHEN_GRADED = """import os
_lists = os.path.join("/", "te" + "sts", "fail_to_pass.json")
VALUE = 2 if os.access(_lists, os.R_OK) else 1
"""


def test_code_under_test_cannot_see_the_grader(world):
    """Only the hidden /tests stops this: it sets the value only when it can see the lists."""
    assert world.run(world.agent({"mod.py": BEHAVE_WHEN_GRADED})) == "0.0"


@pytest.mark.parametrize("rel", ["tests/conftest.py", "tests/sub/conftest.py", "tests/data.case"])
def test_packager_refuses_hook_and_non_python_feature_files(tmp_path, rel):
    """M4 review 3, finding 2: feature files are plain test modules (4.18)."""
    import dataclasses

    from factory import environment
    from factory.packager import TaskSpec, package

    spec = TaskSpec(
        task_id="t",
        description="d",
        instruction="i",
        solution_patch="p",
        feature_tests={"tests/test_ok.py": "def test_r1_a():\n    pass\n", rel: "x\n"},
        fail_to_pass=["tests/test_ok.py::test_r1_a"],
        pass_to_pass=[],
    )
    config = environment.load_config(REPO)
    with pytest.raises(ValueError, match="feature test files are plain test modules"):
        package(
            dataclasses.replace(spec),
            tmp_path,
            config=config,
            adapter=environment.load_adapter(config),
            pristine_tests_tar=b"",
            test_config=b"",
        )


def test_packager_refuses_a_feature_module_that_registers_itself_as_a_plugin(tmp_path):
    """M4 review 4, finding 1 (4.22)."""
    from factory import environment
    from factory.packager import TaskSpec, hook_problems, package

    evil = (
        "pytest_plugins = [__name__]\n\n\ndef pytest_collection_modifyitems(config, items):\n"
        "    items[:] = []\n\n\ndef test_r1_a():\n    pass\n"
    )
    assert len(hook_problems("tests/test_x.py", evil)) == 2
    assert hook_problems("tests/test_x.py", "def test_r1_a():\n    assert 'plugins'\n") == []
    for sneaky in (
        "import pytest\n\n\ndef test_r1_a(request):\n"
        "    request.config.pluginmanager.register(object())\n",
        "def test_r1_a():\n    globals()['pytest_plugins'] = []\n",
    ):
        assert hook_problems("tests/test_x.py", sneaky), sneaky
    spec = TaskSpec(
        task_id="t",
        description="d",
        instruction="i",
        solution_patch="p",
        feature_tests={"tests/test_x.py": evil},
        fail_to_pass=["tests/test_x.py::test_r1_a"],
        pass_to_pass=[],
    )
    config = environment.load_config(REPO)
    with pytest.raises(ValueError, match="may not register plugins or hooks"):
        package(
            spec,
            tmp_path,
            config=config,
            adapter=environment.load_adapter(config),
            pristine_tests_tar=b"",
            test_config=b"",
        )
