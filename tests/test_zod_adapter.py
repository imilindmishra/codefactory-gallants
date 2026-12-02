"""The second adapter (plan 9.1, zod/vitest) and the runner hooks the pipeline calls. No Docker."""

import json
import tomllib
from pathlib import Path
from types import SimpleNamespace

from factory import environment, packager, probe, reward, testrun
from factory.adapters import zod
from factory.evidence import trials
from factory.gates import core

REPO = Path(__file__).resolve().parent.parent
FILE = "packages/zod/src/v4/classic/tests/x.test.ts"
# vitest's JUnit: each test twice, the run and then its type check (same classname and name).
JUNIT = f"""<testsuites>
<testsuite name="{FILE}">
<testcase classname="{FILE}" name="suite &gt; ok"/>
<testcase classname="{FILE}" name="types only fail"/>
<testcase classname="{FILE}" name="run fails"><failure message="z.between is not a function"
 type="TypeError">TypeError: z.between is not a function</failure></testcase>
</testsuite>
<testsuite name="{FILE}">
<testcase classname="{FILE}" name="suite &gt; ok"/>
<testcase classname="{FILE}" name="types only fail"><failure message="Property 'x' does not exist"
 type="TypeCheckError"/></testcase>
<testcase classname="{FILE}" name="run fails"/>
</testsuite></testsuites>"""
IDS = [f"{FILE}::suite > ok", f"{FILE}::types only fail", f"{FILE}::run fails"]


def zod_config():
    return tomllib.loads((REPO / "targets" / "zod" / "factory.toml").read_text())


def test_non_python_ids_key_on_file_and_name():
    assert reward.junit_key(f"{FILE}::suite > a::b") == (FILE, "suite > a::b")
    assert reward.junit_key("tests/a/test_b.py::T::t[x]") == ("tests.a.test_b.T", "t[x]")


def test_a_test_reported_twice_passes_only_if_both_reports_pass():
    assert reward.passed_keys(JUNIT) == {(FILE, "suite > ok")}
    assert reward.reward(reward.passed_keys(JUNIT), IDS[1:], IDS[:1]) == 0.0
    assert reward.reward(reward.passed_keys(JUNIT), IDS[:1], []) == 1.0


def test_probe_and_trials_keep_the_first_non_pass_of_a_repeated_test():
    assert probe.outcomes(JUNIT, IDS) == {
        IDS[0]: "passed",
        IDS[1]: "failed",
        IDS[2]: "failed",
    }
    records, broken = trials.classify(JUNIT, IDS)
    assert broken == []
    assert records[IDS[0]] == {"outcome": "passed"}
    # The exception name comes from the type attribute when the message lacks it.
    assert trials.failure_label(records[IDS[2]]) == "exception:TypeError"
    assert records[IDS[1]]["type"] == "TypeCheckError"


def test_parse_collected_dedupes_and_makes_ids_relative():
    listing = [
        {"name": "suite > ok", "file": f"/app/{FILE}", "projectName": "zod"},
        {"name": "suite > ok", "file": f"/app/{FILE}", "projectName": "zod"},
        {"name": "other", "file": f"/app/{FILE}", "projectName": "zod"},
        {"name": "elsewhere", "file": "/opt/x.test.ts", "projectName": "zod"},
    ]
    assert zod.parse_collected(json.dumps(listing), "/app") == [
        f"{FILE}::other",
        f"{FILE}::suite > ok",
    ]
    assert zod.parse_collected("APPLY_EXIT=0\n" + json.dumps(listing), "/app") == [
        f"{FILE}::other",
        f"{FILE}::suite > ok",
    ]
    assert zod.parse_collected("not json", "/app") == []


def test_select_args_escape_the_name_for_a_javascript_regex():
    path, flag, pattern = zod.select_args(f"{FILE}::outer > a (b) [c] $1.5?")
    assert (path, flag) == (FILE, "-t")
    assert pattern == r"^(\S+\.test\.ts )?outer a \(b\) \[c\] \$1\.5\?$"


def test_runner_hooks_default_to_pytest_and_dispatch_to_the_adapter():
    plain = SimpleNamespace(TEST_CMD=("python", "-m", "pytest"), VENV_BIN=".venv/bin")
    assert testrun.run_args(plain, "j.xml", ["tests"], "c.toml", "/w") == [
        "-c",
        "c.toml",
        "--rootdir",
        "/w",
        "--continue-on-collection-errors",
        "--junitxml=j.xml",
        "tests",
    ]
    assert testrun.collect_cmd(plain, ["tests"])[-3:] == ["--collect-only", "-q", "tests"]
    assert testrun.parse_collected(plain, "a::b\nnoise\n", "/w") == ["a::b"]
    assert testrun.select_args(plain, "t.py::x") == ["t.py::x"]
    assert (testrun.python(plain), testrun.feature_suffix(plain)) == ("python", ".py")
    assert testrun.protected(plain) == (".venv",)
    assert testrun.run_args(zod, "j.xml", ["d"], "c", "/w") == [
        "--reporter=junit",
        "--outputFile=j.xml",
        "d",
    ]
    assert testrun.collect_cmd(zod, ["d"])[-1] == "d"
    assert (testrun.python(zod), testrun.feature_suffix(zod)) == ("python3", ".test.ts")
    assert "*/node_modules/*" in testrun.protected(zod)


def test_zod_config_renders_its_dockerfile_and_a_validation_image_with_the_node_preload():
    config = zod_config()
    assert environment.load_adapter(config) is zod
    dockerfile = environment.render_dockerfile(config, zod)
    assert config["repo"]["base_commit"] in dockerfile
    assert "pnpm install --frozen-lockfile" in dockerfile
    assert "ENV PATH=/app/node_modules/.bin:$PATH" in dockerfile
    assert environment.image_tag(config, zod).startswith("factory-env-zod:e8e206fa33ac-")
    steps = environment.validation_steps(zod)
    assert "factory_g4_effects.py" not in steps and "locale-gen" in steps
    assert environment.NODE_EFFECTS_PATH in steps and "site.getsitepackages" not in steps


def test_zod_test_sh_runs_vitest_with_python3_grading_and_protects_nested_node_modules():
    script = packager.render_test_sh(
        app="/app",
        tests_dir=zod.TESTS_DIR,
        test_config=zod.TEST_CONFIG,
        test_cmd=zod.TEST_CMD,
        protected=zod.PROTECTED,
        hashes=dict.fromkeys(
            ["reward.py", "patch_guard.py", "fail_to_pass.json", "pass_to_pass.json"], "0"
        )
        | {"config": "0", "pristine_tests.tar": "0"},
        python=zod.PYTHON,
        adapter=zod,
        verifier_cmd=zod.VERIFIER_CMD,
    )
    assert (
        "vitest run --configLoader runner --project zod --reporter=junit"
        ' --outputFile="$OUT/junit.xml" /app/packages/zod/src/v4/classic/tests' in script
    )
    assert (
        "python3 -I -S" in script
        and "-m pytest" not in script
        and "os._exit" not in script.split("#")[0]
    )
    assert "--exclude='*/node_modules/*'" in script and "--exclude='node_modules/*'" in script
    collect = packager.collect_command("/app", "ab" * 20, zod.PROTECTED)
    assert "':(exclude)*/node_modules/*'" in collect


def test_pristine_tarball_carries_the_vitest_config_files():
    exported = {f"{zod.TESTS_DIR}/a.test.ts": b"t", "vitest.config.ts": b"c", "README.md": b"r"}
    exported |= {path: b"x" for path in zod.PRISTINE_EXTRA if path != "vitest.config.ts"}
    tar, config = packager.pristine_inputs(exported, zod)
    assert config == b"c"
    import io
    import tarfile

    names = tarfile.open(fileobj=io.BytesIO(tar)).getnames()
    assert sorted(names) == sorted([f"{zod.TESTS_DIR}/a.test.ts", *zod.PRISTINE_EXTRA])


def test_script_feature_tests_are_scanned_for_network_and_environment_use(tmp_path):
    (tmp_path / "a.test.ts").write_text(
        'import * as z from "zod/v4";\nimport http from "node:http";\nconst k = process.env.KEY;\n'
        'await fetch ("https://x");\nconst ok = "fetching";\n'
    )
    hits = core.network_or_secret_uses(tmp_path)
    assert [h.split(":")[1] for h in hits] == ["2", "3", "4"]


def test_the_zod_fixture_lists_only_its_own_feature_file():
    fixture = REPO / "tests" / "fixtures" / "zod_task"
    spec = json.loads((fixture / "spec.json").read_text())
    files = {str(p.relative_to(fixture / "feature")) for p in (fixture / "feature").rglob("*.ts")}
    for nodeid in spec["fail_to_pass"] + spec["pass_to_pass_extra"]:
        assert nodeid.split("::", 1)[0] in files
        assert nodeid.startswith(zod.TESTS_DIR + "/")
