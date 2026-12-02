"""G4: planted failures for every check (runs are synthetic; the live run is factory validate)."""

import copy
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
