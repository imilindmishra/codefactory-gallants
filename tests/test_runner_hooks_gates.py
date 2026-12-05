"""Plan 9.3: G4-G7, testgen and solve reach the test runner only through factory/testrun.py, and
protected paths come from the adapter. Unit tests without Docker, except the last two, which run
the Node preload and the TypeScript mutator in the zod image."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import environment, testrun
from factory.adapters import zod
from factory.gates import determinism, mutation, mutator, trace
from factory.stages import solve, testgen

REPO = Path(__file__).resolve().parent.parent
FILE = "packages/zod/src/v4/classic/tests/factory-x.test.ts"
PYTEST = SimpleNamespace(
    TEST_CMD=("python", "-m", "pytest"),
    VENV_BIN=".venv/bin",
    RANDOM_ORDER_ARGS=("-p", "randomly", "--randomly-seed={seed}"),
    TEST_CONFIG="pyproject.toml",
    TESTS_DIR="tests",
)


def test_protected_paths_match_directories_and_nested_patterns():
    zp, cp = testrun.protected(zod), testrun.protected(PYTEST)
    assert testrun.is_protected(zp, "node_modules/x/index.js")
    assert testrun.is_protected(zp, "packages/zod/node_modules/y/z.js")
    assert not testrun.is_protected(zp, "packages/zod/src/v4/classic/schemas.ts")
    assert not testrun.is_protected(zp, "node_modules_extra/a.ts")
    assert testrun.is_protected(cp, ".venv/lib/x.py") and not testrun.is_protected(cp, "src/a.py")


def test_solve_refuses_edits_under_any_protected_path():
    files = {"packages/zod/node_modules/y/z.js": "a", "packages/zod/src/a.ts": "a"}
    for path in ("node_modules/x.js", "packages/zod/node_modules/y/z.js"):
        with pytest.raises(solve.EditError, match="not allowed"):
            solve.apply_edits(files, [{"path": path, "search": "a", "replace": "b"}],
                              zod.TESTS_DIR, testrun.protected(zod))  # fmt: skip
    edit = [{"path": "packages/zod/src/a.ts", "search": "a", "replace": "b"}]
    assert solve.apply_edits(files, edit, zod.TESTS_DIR, testrun.protected(zod)) == {
        "packages/zod/src/a.ts": "b"
    }


def test_order_env_is_pytest_addopts_by_default_and_the_node_preload_for_zod():
    assert testrun.order_env(PYTEST, 3) == {
        "PYTEST_ADDOPTS": "-p randomly --randomly-seed=3 -p factory_g4_effects"
    }
    env = testrun.order_env(zod, 3)
    assert env["FACTORY_G4_ARGS"] == "--sequence.shuffle.files --sequence.seed=3"
    assert env["NODE_OPTIONS"] == f"--require={environment.NODE_EFFECTS_PATH}"


def test_zod_variants_vary_node_knobs_and_judge_only_those():
    variants = determinism.variants(zod)
    assert determinism.variants(PYTEST) is determinism.VARIANTS
    assert [v["seed"] for v in variants] == [v["seed"] for v in determinism.VARIANTS]
    for knob in ("COLUMNS", "LANG", "TZ"):
        assert len({v["env"][knob] for v in variants}) == 3
    assert all(set(v["env"]) == {"COLUMNS", "LANG", "TZ"} for v in variants)
    observed = {v["name"]: {k: [k, x] for k, x in v["env"].items()} for v in variants}
    assert determinism.ineffective(observed, variants) == {}
    observed["seed-2"]["LANG"] = observed["seed-1"]["LANG"]
    assert list(determinism.ineffective(observed, variants)) == ["LANG"]


def _task(tmp_path, f2p, p2p=()):
    task = tmp_path / "task"
    (task / "tests" / "feature" / Path(FILE).parent).mkdir(parents=True)
    (task / "solution").mkdir()
    (task / "tests" / "feature" / FILE).write_text("test('r1 a', () => {});\n")
    (task / "tests" / "fail_to_pass.json").write_text(json.dumps(list(f2p)))
    (task / "tests" / "pass_to_pass.json").write_text(json.dumps(list(p2p)))
    (task / "solution" / "solution.patch").write_text("")
    return task


def _capture(monkeypatch, module, stdout=""):
    """Replace module.subprocess.run; return the list of argv it receives."""
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout, "")

    monkeypatch.setattr(module.subprocess, "run", run)
    return calls


def test_g4_runs_zod_with_its_knobs_order_env_and_vitest_feature_run(tmp_path, monkeypatch):
    task = _task(tmp_path, [f"{FILE}::r1 a"])
    seen = []
    monkeypatch.setattr(determinism, "validation_image", lambda *a: "img")
    monkeypatch.setattr(
        determinism,
        "_run_test_sh",
        lambda image, task, patch, env: seen.append(env) or {"reward": 0, "junit": None,
                                                             "effects": {}},
    )  # fmt: skip
    calls = _capture(monkeypatch, determinism)
    runs, _ = determinism.run(task, zod, "/app")
    assert [e["TZ"] for e in seen[::2]] == ["UTC", "Asia/Kolkata", "America/New_York"]
    assert all("PYTHONHASHSEED" not in e and "PYTEST_ADDOPTS" not in e for e in seen)
    assert seen[2]["FACTORY_G4_ARGS"].endswith("--sequence.seed=2")
    script = calls[0][-1]
    assert "vitest run --configLoader runner --project zod --reporter=junit" in script
    assert f"--outputFile=/out/junit.xml {FILE}" in script and "--junitxml" not in script


def test_requirement_ids_read_pytest_and_vitest_names():
    assert trace.requirement_of("tests/t.py::test_r2_x[a]") == "R2"
    assert trace.requirement_of(f"{FILE}::r12 accepts [x]") == "R12"
    assert trace.requirement_of(f"{FILE}::outer suite > r3 inner") == "R3"
    assert trace.requirement_of(f"{FILE}::rejects r1 later") is None
    assert trace.requirement_of("tests/t.py::test_helper") is None


def test_g5_collects_zod_feature_tests_through_the_collect_hook(tmp_path, monkeypatch):
    task = _task(tmp_path, [f"{FILE}::r1 a"])
    listing = [{"name": "r1 a", "file": f"/app/{FILE}"}]
    base = json.dumps([{"name": "old", "file": "/app/packages/zod/src/v4/classic/tests/o.test.ts"}])
    stdout = "\n".join([base, f"{trace.MARK} 0", json.dumps(listing + json.loads(base)),
                        f"{trace.MARK} 0", json.dumps(listing), f"{trace.MARK} 0"])  # fmt: skip
    calls = _capture(monkeypatch, environment, stdout)
    got = trace.collect_feature_tests(task, zod, "/app", "img")
    assert got == {"ids": [f"{FILE}::r1 a"], "error": None, "removed": []}
    script = calls[0][-1]
    assert "vitest list" in script and "--collect-only" not in script
    # vitest's JSON ends without a newline: each mark must still start its own line.
    assert script.count(f"; echo; echo {trace.MARK} $rc") == 3
    assert trace.feature_files(task) == [FILE]


def test_the_zod_fixture_instruction_parses_into_its_requirements():
    from factory.stages import spec

    text = (REPO / "tests" / "fixtures" / "zod_task" / "instruction.md").read_text()
    reqs = [(r["id"], r["tag"]) for r in spec.parse_requirements(text)]
    assert reqs == [("R1", "NEW"), ("R2", "NEW"), ("R3", "NEW"), ("R4", "NEW"), ("R5", "PRESERVED")]
    wrong = REPO / "tests" / "fixtures" / "zod_task" / "wrong"
    assert sorted(p.stem for p in wrong.glob("*.patch")) == ["R1", "R2", "R3", "R4"]


def test_g7_runs_mutants_through_the_run_hook_and_lists_ts_feature_files(tmp_path, monkeypatch):
    task = _task(tmp_path, [f"{FILE}::r1 a"])
    assert mutation.feature_tests(task) == ([f"{FILE}::r1 a"], [FILE])
    calls = _capture(monkeypatch, environment)
    found = [{"id": "t001", "path": "a.ts", "source": "x"}]
    mutation.run_mutants(task, zod, "/app", "img", found)
    script = calls[0][calls[0].index("-c", calls[0].index("bash")) + 1]
    assert f'--reporter=junit --outputFile="/out/$1.xml" {FILE}' in script
    assert "--junitxml" not in script and "--rootdir" not in script


def test_g7_pytest_mutant_command_keeps_the_pristine_config(tmp_path, monkeypatch):
    task = tmp_path / "task"
    (task / "tests" / "feature" / "tests").mkdir(parents=True)
    (task / "tests" / "feature" / "tests" / "test_f.py").write_text("")
    (task / "tests" / "fail_to_pass.json").write_text('["tests/test_f.py::test_r1_a"]')
    (task / "tests" / "pass_to_pass.json").write_text("[]")
    calls = _capture(monkeypatch, environment)
    mutation.run_mutants(task, PYTEST, "/app", "img", [])
    script = calls[0][calls[0].index("-c", calls[0].index("bash")) + 1]
    assert "-c /tests/config/pyproject.toml --rootdir /app" in script
    assert '--junitxml="/out/$1.xml" tests/test_f.py' in script


def test_added_lines_can_keep_every_file():
    patch = "+++ b/a.ts\n@@ -1,0 +1,2 @@\n+x\n+y\n+++ b/b.py\n@@ -3,0 +3 @@\n+z\n"
    assert mutator.added_lines(patch) == {"b.py": {3}}
    assert mutator.added_lines(patch, suffixes=None) == {"a.ts": {1, 2}, "b.py": {3}}


def test_testgen_collects_through_the_collect_hook(monkeypatch):
    stdout = json.dumps([{"name": "r1 a", "file": f"/app/{FILE}"}])
    calls = _capture(monkeypatch, environment, stdout)
    ids, error = testgen.collect("img", "/app", zod, {FILE: "test('r1 a', () => {});"})
    assert (ids, error) == ([f"{FILE}::r1 a"], "")
    assert "vitest list" in calls[0][-1]


def test_solve_runs_the_suite_through_the_run_hook(monkeypatch):
    calls = _capture(monkeypatch, environment)
    solve.check_in_container("img", "/app", zod, {"packages/zod/src/a.ts": "x"}, [])
    script = calls[0][-1]
    assert "vitest run --configLoader runner --project zod --reporter=junit" in script
    assert "--outputFile=/out/junit.xml" in script and "--junitxml" not in script


@pytest.fixture(scope="module")
def zod_image():
    return environment.ensure_images(REPO / "targets" / "zod")[0]


def test_node_preload_passes_order_flags_and_records_distinct_effects(zod_image):
    """g4_effects.cjs in a real Node: the first process takes FACTORY_G4_ARGS (children never
    see it) and each variant's knobs give distinct effects."""
    script = (
        "process.stdout.write(JSON.stringify({argv: process.argv.slice(1),"
        " child: require('child_process').execSync('node -p process.argv.length').toString()}))"
    )
    seen = []
    for variant in determinism.variants(zod):
        p = subprocess.run(
            ["docker", "run", "--rm", "--network", "none"]
            + ["-v", f"{environment.NODE_EFFECTS}:{environment.NODE_EFFECTS_PATH}:ro"]
            + [arg for k, v in variant["env"].items() for arg in ("-e", f"{k}={v}")]
            + [
                arg
                for k, v in testrun.order_env(zod, variant["seed"]).items()
                for arg in ("-e", f"{k}={v}")
            ]  # fmt: skip
            + [
                "-e",
                "FACTORY_G4_EFFECTS=/tmp/e.json",
                zod_image,
                "bash",
                "-c",
                f'node -e "{script}" && echo && cat /tmp/e.json',
            ],  # fmt: skip
            capture_output=True,
            text=True,
            check=True,
        )
        run, effects = (json.loads(line) for line in p.stdout.splitlines())
        assert run["argv"] == testrun.order_env(zod, variant["seed"])["FACTORY_G4_ARGS"].split()
        assert run["child"].strip() == "1"  # the child got no extra words
        seen.append(effects)
    for knob in ("COLUMNS", "LANG", "TZ"):
        assert len({json.dumps(e[knob]) for e in seen}) == 3, knob


def test_ts_mutator_covers_every_family_on_added_lines_only(zod_image):
    source = (
        "export function f(a: number, b: number): number {\n"  # 1
        "  if (a > b && !flag) {\n"  # 2 (added)
        '    throw new RangeError("a > b");\n'  # 3 (added)
        "  }\n"
        "  const t: 1 = 1;\n"  # 5 (added: the type literal is never mutated)
        "  return a === b ? 0 : t;\n"  # 6 (added)
        "}\n"
        "const g = 2 < 3;\n"  # 8 (not added)
    )
    found = mutation.script_mutants(
        zod_image, "/app", [{"path": "a.ts", "source": source, "lines": [2, 3, 5, 6]}]
    )
    families = {m["family"] for m in found}
    assert families == {"comparison_flip", "boundary_shift", "boolean_negation", "constant_swap",
                        "return_replacement", "statement_deletion", "exception_swap"}  # fmt: skip
    assert all(m["line"] in (2, 3, 5, 6) for m in found)
    assert [m["id"] for m in found] == [f"t{i:03d}" for i in range(1, len(found) + 1)]
    for m in found:
        assert m["source"] != source and m["diff"].startswith("--- a/a.ts")
    stubs = {(m["family"], m["line"]) for m in found if m["stub"]}
    assert stubs == {("statement_deletion", 3), ("return_replacement", 6),
                     ("statement_deletion", 6)}  # fmt: skip
    assert not any(m["original"] == "1" and m["line"] == 5 and m["col"] < 12 for m in found)
