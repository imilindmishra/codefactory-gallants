"""Gates G1-G3: a planted failure for each check, against the real golden-path evidence."""

import copy
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory.gates import core

REPO = Path(__file__).resolve().parent.parent
EVIDENCE = REPO / "reports" / "golden" / "golden-output-lines"
NOP = json.loads((EVIDENCE / "G2_nop.json").read_text())
ORACLE = [json.loads((EVIDENCE / f"G3_oracle_{i}.json").read_text()) for i in (1, 2, 3)]
F2P = list(NOP["fail_to_pass"])
P2P = ["p"] * NOP["pass_to_pass_counts"]["passed"]


def failed_checks(result):
    return sorted(name for name, c in result["checks"].items() if not c["pass"])


# Each feature test on its own: fails without the patch (missing symbol), passes with it.
ALONE = {
    n: {
        "nop": {"outcome": "failed", "kind": "missing_symbol", "type": "AttributeError"},
        "oracle": {"outcome": "passed"},
    }
    for n in F2P
}


def test_real_golden_evidence_passes_g2_and_g3():
    assert core.judge_g2(NOP, F2P, P2P, ALONE)["pass"]
    assert core.judge_g3(ORACLE, F2P, P2P)["pass"]


def plant_g2(change):
    ev = copy.deepcopy(NOP)
    change(ev)
    return failed_checks(core.judge_g2(ev, F2P, P2P, ALONE))


@pytest.mark.parametrize(
    ("change", "caught_by"),
    [
        (lambda ev: ev.update(reward=0.25), "reward_is_zero"),
        (
            lambda ev: ev["fail_to_pass"][F2P[0]].update(outcome="passed"),
            "every_feature_test_fails_in_its_body",
        ),
        (
            lambda ev: ev["fail_to_pass"][F2P[0]].update(outcome="skipped"),
            "every_feature_test_fails_in_its_body",
        ),
        (
            lambda ev: ev["fail_to_pass"][F2P[0]].update(outcome="error", kind="setup"),
            "every_feature_test_fails_in_its_body",
        ),
        (
            lambda ev: ev["fail_to_pass"][F2P[0]].update(outcome="collection_error"),
            "every_feature_test_fails_in_its_body",
        ),
        (lambda ev: ev["fail_to_pass"].pop(F2P[0]), "every_feature_test_fails_in_its_body"),
        (
            lambda ev: ev.update(collection_errors=["tests.test_factory_output_lines"]),
            "no_collection_errors",
        ),
        (
            lambda ev: ev.update(pass_to_pass_counts={"passed": len(P2P) - 1, "failed": 1}),
            "every_regression_test_passes",
        ),
        (lambda ev: ev.update(exception="RuntimeError"), "trial_ran"),
        (lambda ev: ev.update(reward_consistent=False), "reward_matches_junit"),
    ],
    ids=[
        "reward-not-zero",
        "feature-passes-under-nop",
        "feature-skipped",
        "feature-setup-error",
        "feature-collection-error",
        "feature-missing",
        "module-collection-error",
        "regression-fails",
        "environment-crashed",
        "reward-disagrees-with-junit",
    ],
)
def test_g2_catches_planted_failure(change, caught_by):
    assert caught_by in plant_g2(change)


@pytest.mark.parametrize(
    ("change", "caught_by"),
    [
        (lambda runs: runs[1].update(reward=0.875), "every_run_rewards_one"),
        (
            lambda runs: runs[2].update(fail_to_pass_counts={"passed": 7, "failed:assertion": 1}),
            "everything_passes",
        ),
        (
            lambda runs: runs[0].update(
                pass_to_pass_counts={"passed": 2373, "failed:exception": 1}
            ),
            "everything_passes",
        ),
        (lambda runs: runs[2].update(reported_ids_sha256="0" * 64), "identical_test_id_sets"),
        (lambda runs: runs.pop(), "three_runs"),
        (lambda runs: runs[0].update(reward_consistent=False), "rewards_match_junit"),
    ],
    ids=[
        "one-run-short",
        "feature-fails-once",
        "regression-fails-once",
        "id-sets-differ",
        "only-two-runs",
        "reward-disagrees-with-junit",
    ],
)
def test_g3_catches_planted_failure(change, caught_by):
    runs = copy.deepcopy(ORACLE)
    change(runs)
    assert caught_by in failed_checks(core.judge_g3(runs, F2P, P2P))


@pytest.fixture
def package(tmp_path):
    """A copy of the committed golden fixture laid out like a package, for the static checks."""
    src = REPO / "tests" / "fixtures" / "golden_task"
    task = tmp_path / "task"
    (task / "tests").mkdir(parents=True)
    (task / "environment").mkdir()
    (task / "solution").mkdir()
    shutil.copytree(src / "feature", task / "tests" / "feature")
    shutil.copy(src / "instruction.md", task / "instruction.md")
    shutil.copy(src / "solution.patch", task / "solution" / "solution.patch")
    (task / "environment" / "Dockerfile").write_text("FROM x@sha256:" + "0" * 64 + "\n")
    import hashlib

    sha = hashlib.sha256((task / "environment" / "Dockerfile").read_bytes()).hexdigest()
    (task / "task.toml").write_text(
        f'[metadata]\nbase_commit = "{"a" * 40}"\ndockerfile_sha256 = "{sha}"\n'
    )
    spec = json.loads((src / "spec.json").read_text())
    (task / "tests" / "fail_to_pass.json").write_text(json.dumps(spec["fail_to_pass"]))
    (task / "tests" / "pass_to_pass.json").write_text(json.dumps(spec["pass_to_pass_extra"]))
    return task


def test_static_g1_checks_pass_on_the_fixture(package):
    assert failed_checks({"checks": core.static_checks(package)}) == []


def test_g1_catches_dockerfile_edited_after_packaging(package):
    (package / "environment" / "Dockerfile").write_text("FROM other\n")
    assert "dockerfile_hash_matches_task_toml" in failed_checks(
        {"checks": core.static_checks(package)}
    )


@pytest.mark.parametrize(
    "line",
    ["import socket", "import requests", "key = os.environ['OPENAI_API_KEY']"],
    ids=["socket", "requests", "credential"],
)
def test_g1_catches_network_or_credentials_in_tests(package, line):
    test_file = package / "tests" / "feature" / "tests" / "test_factory_output_lines.py"
    test_file.write_text(test_file.read_text() + f"\n{line}\n")
    assert "no_network_or_credentials_in_tests" in failed_checks(
        {"checks": core.static_checks(package)}
    )


def test_g1_catches_solution_code_copied_into_the_instruction(package):
    instruction = package / "instruction.md"
    instruction.write_text(instruction.read_text() + "\nHint: `return self.output.splitlines()`\n")
    failed = failed_checks({"checks": core.static_checks(package)})
    assert "no_patch_code_in_instruction" in failed


def test_g1_allows_public_names_from_the_spec(package):
    """`Result.output_lines` and its signature are the API the spec defines, not leaked code."""
    instruction = package / "instruction.md"
    instruction.write_text(instruction.read_text() + "\n`def output_lines(self) -> list[str]`\n")
    assert failed_checks({"checks": core.static_checks(package)}) == []


@pytest.mark.parametrize(
    ("f2p", "p2p"), [([], ["a"]), (["a"], ["a", "b"])], ids=["no-feature-tests", "overlap"]
)
def test_g1_catches_bad_test_lists(package, f2p, p2p):
    (package / "tests" / "fail_to_pass.json").write_text(json.dumps(f2p))
    (package / "tests" / "pass_to_pass.json").write_text(json.dumps(p2p))
    assert "lists_disjoint_and_nonempty" in failed_checks({"checks": core.static_checks(package)})


def plant_alone(nop=None, oracle=None):
    alone = copy.deepcopy(ALONE)
    if nop is not None:
        alone[F2P[0]]["nop"] = nop
    if oracle is not None:
        alone[F2P[0]]["oracle"] = oracle
    return failed_checks(core.judge_g2(NOP, F2P, P2P, alone))


@pytest.mark.parametrize(
    ("nop", "oracle", "caught_by"),
    [
        ({"outcome": "passed"}, None, "every_feature_test_fails_on_its_own"),
        ({"outcome": "error", "kind": "setup"}, None, "every_feature_test_fails_on_its_own"),
        ({"outcome": "skipped"}, None, "every_feature_test_fails_on_its_own"),
        (
            {"outcome": "failed", "kind": "exception", "type": "ValueError"},
            None,
            "failure_is_the_missing_feature",
        ),
        (
            {"outcome": "failed", "kind": "exception", "type": "FileNotFoundError"},
            None,
            "failure_is_the_missing_feature",
        ),
        # `assert False`: fails without the patch, and still fails with it.
        (
            {"outcome": "failed", "kind": "assertion", "type": "AssertionError"},
            {"outcome": "failed", "kind": "assertion"},
            "failure_is_the_missing_feature",
        ),
        (None, {"outcome": "error", "kind": "setup"}, "failure_is_the_missing_feature"),
    ],
    ids=[
        "passes-alone",
        "setup-error-alone",
        "skipped-alone",
        "unrelated-exception",
        "environment-exception",
        "assert-false",
        "reference-patch-alone-errors",
    ],
)
def test_g2_isolated_runs_catch_planted_failure(nop, oracle, caught_by):
    assert caught_by in plant_alone(nop, oracle)


@pytest.mark.parametrize(
    "nop",
    [
        {"outcome": "failed", "kind": "assertion", "type": "AssertionError"},
        {"outcome": "failed", "kind": "exception", "type": "TypeError"},
    ],
    ids=["behaviour-assertion", "unexpected-keyword"],
)
def test_g2_accepts_the_stated_failure_kinds(nop):
    assert plant_alone(nop) == []


def scan(tmp_path, source):
    feature = tmp_path / "feature" / "tests"
    feature.mkdir(parents=True)
    (feature / "test_x.py").write_text(source)
    return core.network_or_secret_uses(tmp_path / "feature")


@pytest.mark.parametrize(
    "source",
    [
        "import click\n\n@click.password_option()\ndef cli(password): pass\n",
        "def test_tokens(parser):\n    assert parser.tokens == []\n",
        "def test_url():\n    assert 'https://example.org' in text\n",
        "import subprocess\nsubprocess.run(['echo', 'hi'])\n",
        "import os\nos.environ['COLUMNS'] = '80'\n",
    ],
    ids=["password-option", "tokens", "url-string", "local-subprocess", "columns-env"],
)
def test_g1_scan_allows_ordinary_click_tests(tmp_path, source):
    assert scan(tmp_path, source) == []


@pytest.mark.parametrize(
    "source",
    [
        "import ssl\n",
        "from urllib.request import urlopen\n",
        "import socket\n",
        "import subprocess\nsubprocess.run(['curl', 'example.com'])\n",
        "import os\nos.system('wget http://x')\n",
        "import os\nkey = os.environ['OPENAI_API_KEY']\n",
        "import os\ntoken = os.getenv('GITHUB_TOKEN')\n",
        "import os\nsecret = os.environ.get('DB_PASSWORD')\n",
    ],
    ids=[
        "ssl",
        "urllib",
        "socket",
        "curl",
        "wget",
        "environ-key",
        "getenv-token",
        "environ-get-password",
    ],
)
def test_g1_scan_catches_network_and_credentials(tmp_path, source):
    assert scan(tmp_path, source) != []


def test_g1_leak_check_ignores_whitespace_changes(package):
    instruction = package / "instruction.md"
    instruction.write_text(instruction.read_text() + "\n`return self.output.splitlines( )`\n")
    assert "no_patch_code_in_instruction" in failed_checks({"checks": core.static_checks(package)})


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [("APPLY_EXIT=0\ntests/x.py::t\n", "0"), ("APPLY_EXIT=1\n", "1"), ("", None)],
    ids=["applies", "does-not-apply", "never-ran"],
)
def test_g1_patch_applies_reads_the_apply_step_itself(stdout, expected):
    assert core.apply_exit(stdout) == expected


def test_a_killed_isolated_run_records_every_test_missing(tmp_path, monkeypatch):
    passing = '<testsuite><testcase classname="tests.test_f" name="test_r1_a"/></testsuite>'

    def docker_run(args, *, timeout, input=None):
        out = Path(next(arg.split(":")[0] for arg in args if arg.endswith(":/out")))
        for name in ("nop_1", "oracle_1"):
            (out / f"{name}.xml").write_text(passing)
        return subprocess.CompletedProcess(args, core.determinism.KILLED, "", "")

    monkeypatch.setattr(core, "package_image", lambda task: (0, "", "img"))
    monkeypatch.setattr(core.environment, "docker_run", docker_run)
    adapter = SimpleNamespace(TEST_CMD=("python", "-m", "pytest"), TEST_CONFIG="pyproject.toml")
    nodeid, missing = "tests/test_f.py::test_r1_a", {"outcome": "missing"}
    alone = core.run_alone(tmp_path, adapter, "/app", [nodeid])
    assert alone == {nodeid: {"nop": missing, "oracle": missing}}
