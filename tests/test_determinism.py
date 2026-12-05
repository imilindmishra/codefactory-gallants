"""G4: planted failures for every check (runs are synthetic; the live run is factory validate)."""

import copy
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory.gates import determinism

F2P, P2P = ["tests/test_f.py::test_r1_a"], ["tests/test_old.py::test_x"]


def rec(outcome):
    return (
        {"outcome": outcome, "kind": "missing_symbol"}
        if outcome == "failed"
        else {"outcome": outcome}
    )


def clean_runs():
    runs = []
    for v in [x["name"] for x in determinism.VARIANTS] + ["feature-files-only"]:
        only_f2p = v == "feature-files-only"
        for agent, feature, reward in (("nop", "failed", 0.0), ("oracle", "passed", 1.0)):
            runs.append(
                {
                    "variant": v,
                    "agent": agent,
                    "reward": None if only_f2p else reward,
                    "reward_recomputed": None if only_f2p else reward,
                    "collection_errors": [],
                    "tests": {
                        **{n: rec(feature) for n in F2P},
                        **({} if only_f2p else {n: rec("passed") for n in P2P}),
                    },
                }
            )
    return runs


def clean_effects():
    """Each variant's knobs observed with distinct values, as the in-image probe reports."""
    return {
        v["name"]: {knob: [knob, value] for knob, value in v["env"].items()}
        for v in determinism.VARIANTS
    }


def failed(runs, effects=None):
    effects = clean_effects() if effects is None else effects
    return sorted(
        n for n, c in determinism.judge(runs, F2P, P2P, effects)["checks"].items() if not c["pass"]
    )


def test_clean_runs_pass():
    assert determinism.judge(clean_runs(), F2P, P2P, clean_effects())["pass"]


def plant(index, **change):
    runs = copy.deepcopy(clean_runs())
    for key, value in change.items():
        if key == "tests":
            runs[index]["tests"].update(
                {n: rec(v) if isinstance(v, str) else v for n, v in value.items()}
            )
        else:
            runs[index][key] = value
    return runs


@pytest.mark.parametrize(
    ("runs", "caught_by"),
    [
        (plant(2, tests={P2P[0]: "failed"}), ["g2_holds_in_every_variant", "zero_flakes"]),
        (plant(3, tests={F2P[0]: "failed"}), ["g3_holds_in_every_variant", "zero_flakes"]),
        (plant(0, tests={F2P[0]: "passed"}), ["g2_holds_in_every_variant", "zero_flakes"]),
        (plant(5, reward=0.5), ["g3_holds_in_every_variant"]),
        (plant(4, tests={F2P[0]: "skipped"}), ["g2_holds_in_every_variant", "zero_flakes"]),
        (clean_runs()[:-2], ["variants_ran"]),
        # M4 review 2: G4 re-applies G2's whole nop judgement in every variant.
        (
            plant(
                2,
                tests={
                    F2P[0]: {"outcome": "failed", "kind": "exception", "type": "ZeroDivisionError"}
                },
            ),  # fmt: skip
            ["g2_holds_in_every_variant"],
        ),
        (plant(4, collection_errors=["tests.test_f"]), ["g2_holds_in_every_variant"]),
        (plant(0, reward_recomputed=1.0), ["g2_holds_in_every_variant"]),
        (plant(7, collection_errors=["tests.test_f"]), ["g3_holds_in_every_variant"]),
    ],
    ids=[
        "regression-flakes-in-one-variant",
        "feature-flakes-under-oracle",
        "feature-passes-under-nop-once",
        "oracle-reward-below-one",
        "feature-skipped-once",
        "collection-variant-missing",
        "nop-fails-for-the-wrong-reason",
        "nop-collection-error",
        "nop-reward-disagrees-with-junit",
        "oracle-collection-error",
    ],
)
def test_g4_catches_planted_failure(runs, caught_by):
    assert failed(runs) == caught_by


def test_ordering_tools_live_in_a_derived_image_not_the_shipped_one(tmp_path, monkeypatch):
    (tmp_path / "environment").mkdir()
    (tmp_path / "environment" / "Dockerfile").write_text("FROM base@sha256:" + "0" * 64 + "\n")
    built = []
    monkeypatch.setattr(
        determinism.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1)
    )
    monkeypatch.setattr(
        determinism.environment, "build", lambda text, tag: built.append((tag, text)) or (0, "")
    )
    adapter = SimpleNamespace(VALIDATION_INSTALL=("install ordering tools",))
    tag = determinism.validation_image(tmp_path, adapter)
    (base_tag, base_text), (derived_tag, derived_text) = built
    assert "ordering" not in base_text and base_text.startswith("FROM base@sha256:")
    assert derived_text.startswith(f"FROM {base_tag}\nRUN install ordering tools\n")
    assert tag == derived_tag and tag.startswith("factory-gate-validate:")


def test_variants_change_order_and_every_environment_knob():
    seeds = {v["seed"] for v in determinism.VARIANTS}
    assert len(seeds) == len(determinism.VARIANTS) >= 3
    for knob in ("COLUMNS", "LANG", "TZ", "PYTHONHASHSEED"):
        assert len({v["env"][knob] for v in determinism.VARIANTS}) == len(determinism.VARIANTS)


def inert(knob):
    effects = clean_effects()
    for observed in effects.values():
        observed[knob] = "same everywhere"
    return effects


@pytest.mark.parametrize("knob", ["LANG", "TZ", "COLUMNS", "PYTHONHASHSEED"])
def test_a_variant_knob_without_effect_fails_g4(knob):
    """M4 review 4: e.g. LANG=en_US.UTF-8 in an image with only the POSIX locale."""
    assert failed(clean_runs(), inert(knob)) == ["every_variant_takes_effect"]


@pytest.mark.parametrize(
    "effects",
    [{}, {"seed-1": {"error": "locale.Error: unsupported locale setting"}}],
    ids=["probe-missing", "locale-not-installed"],
)
def test_missing_or_failed_effect_probe_fails_g4(effects):
    if effects:
        effects = clean_effects() | effects
    assert failed(clean_runs(), effects) == ["every_variant_takes_effect"]


def test_variant_locales_are_installed_in_the_validation_image():
    from factory import environment

    installed = {loc.split()[0] for loc in environment.VARIANT_LOCALES} | {"C", "C.UTF-8"}
    assert {v["env"]["LANG"] for v in determinism.VARIANTS} <= installed
    adapter = SimpleNamespace(VALIDATION_INSTALL=("tools",))
    assert environment.LOCALE_STEP in environment.validation_steps(adapter)


def plugin_effects(**env):
    """Run the real G4 plugin's effects() in a fresh interpreter under env."""
    import os
    import subprocess
    import sys

    from factory.gates import g4_effects

    out = subprocess.run(
        [sys.executable, "-I", g4_effects.__file__],
        env={"PATH": os.environ["PATH"], **env},
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def test_lang_c_and_c_utf8_are_one_effect_not_two():
    """M4 review 2, finding 3: LANG=C is coerced to UTF-8, so it must not count as a variant."""
    c, c_utf8 = plugin_effects(LANG="C"), plugin_effects(LANG="C.UTF-8")
    assert c["LANG"] == c_utf8["LANG"] == ["utf-8", "utf-8"]
    effects = clean_effects()
    effects["seed-1"]["LANG"], effects["seed-2"]["LANG"] = c["LANG"], c_utf8["LANG"]
    assert failed(clean_runs(), effects) == ["every_variant_takes_effect"]
    assert plugin_effects(TZ="UTC")["TZ"] != plugin_effects(TZ="EST+5")["TZ"]


def test_a_test_run_that_writes_no_effects_fails_g4(tmp_path, monkeypatch):
    """The effects come from the run test.sh starts; none written means not proven."""
    task = tmp_path / "task"
    (task / "tests").mkdir(parents=True)
    (task / "solution").mkdir()
    (task / "tests" / "fail_to_pass.json").write_text(json.dumps(F2P))
    (task / "tests" / "pass_to_pass.json").write_text(json.dumps(P2P))
    (task / "solution" / "solution.patch").write_text("")
    monkeypatch.setattr(determinism, "validation_image", lambda *a: "img")
    monkeypatch.setattr(
        determinism, "_run_test_sh", lambda *a: {"reward": 0.0, "junit": None, "effects": None}
    )
    monkeypatch.setattr(determinism, "_run_feature_files", lambda *a: {"junit": None})
    adapter = SimpleNamespace(RANDOM_ORDER_ARGS=("-p", "randomly", "--randomly-seed={seed}"))
    runs, observed = determinism.run(task, adapter, "/app")
    assert all("error" in o for o in observed.values()) and len(observed) == 3
    assert "every_variant_takes_effect" in failed(runs, observed)
    assert all("-p factory_g4_effects" in r["env"]["PYTEST_ADDOPTS"] for r in runs[:6])


PASSING = '<testsuite><testcase classname="tests.test_f" name="test_r1_a"/></testsuite>'


def leaving(monkeypatch, files, code=0):
    def docker_run(args, *, timeout, input=None):
        mounts = [args[i + 1].split(":")[:2] for i, arg in enumerate(args) if arg == "-v"]
        for host, container in mounts:
            for name, text in files.get(container, {}).items():
                Path(host, name).write_text(text)
        return subprocess.CompletedProcess(args, code, "", "")

    monkeypatch.setattr(determinism.environment, "docker_run", docker_run)


@pytest.mark.parametrize(
    ("files", "reward"),
    [
        ({"reward.txt": "0", "reward.json": '{"reward": 1.0}'}, 1.0),
        ({"reward.txt": "1", "reward.json": "{"}, None),
        ({"reward.txt": "1", "reward.json": "1.0"}, None),
        ({"reward.txt": "1", "reward.json": '{"reward": NaN}'}, None),
        ({"reward.txt": "1"}, 1.0),
    ],
    ids=["json-first", "unparsable-json", "json-not-an-object", "non-finite", "txt-alone"],
)
def test_test_sh_reward_is_read_as_harbor_reads_it(tmp_path, monkeypatch, files, reward):
    (tmp_path / "tests").mkdir()
    leaving(monkeypatch, {"/logs": {f"verifier/{n}": t for n, t in files.items()}})
    assert determinism._run_test_sh("img", tmp_path, "", {})["reward"] == reward


def test_a_killed_run_is_graded_from_nothing_it_left(tmp_path, monkeypatch):
    (tmp_path / "tests").mkdir()
    left = {"verifier/reward.json": '{"reward": 1.0}', "verifier/junit.xml": PASSING}
    leaving(monkeypatch, {"/logs": left, "/out": {"junit.xml": PASSING}}, determinism.KILLED)
    graded = determinism._run_test_sh("img", tmp_path, "", {})
    assert graded == {"reward": None, "junit": None, "effects": None}
    adapter = SimpleNamespace(TEST_CMD=("python", "-m", "pytest"), TEST_CONFIG="pyproject.toml")
    alone = determinism._run_feature_files("img", tmp_path, adapter, "/app", "", ["t.py"])
    assert alone["junit"] is None
