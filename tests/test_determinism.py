"""G4: planted failures for every check (runs are synthetic; the live run is factory validate)."""

import copy
from types import SimpleNamespace

import pytest

from factory.gates import determinism

F2P, P2P = ["tests/test_f.py::test_r1_a"], ["tests/test_old.py::test_x"]


def clean_runs():
    runs = []
    for v in [x["name"] for x in determinism.VARIANTS] + ["feature-files-only"]:
        only_f2p = v == "feature-files-only"
        runs.append(
            {
                "variant": v,
                "agent": "nop",
                "reward": None if only_f2p else 0.0,
                "tests": {
                    **{n: "failed" for n in F2P},
                    **({} if only_f2p else {n: "passed" for n in P2P}),
                },
            }
        )
        runs.append(
            {
                "variant": v,
                "agent": "oracle",
                "reward": None if only_f2p else 1.0,
                "tests": {
                    **{n: "passed" for n in F2P},
                    **({} if only_f2p else {n: "passed" for n in P2P}),
                },
            }
        )
    return runs


def failed(runs):
    return sorted(
        n for n, c in determinism.judge(runs, F2P, P2P)["checks"].items() if not c["pass"]
    )


def test_clean_runs_pass():
    assert determinism.judge(clean_runs(), F2P, P2P)["pass"]


def plant(index, **change):
    runs = copy.deepcopy(clean_runs())
    for key, value in change.items():
        if key == "tests":
            runs[index]["tests"].update(value)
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
    ],
    ids=[
        "regression-flakes-in-one-variant",
        "feature-flakes-under-oracle",
        "feature-passes-under-nop-once",
        "oracle-reward-below-one",
        "feature-skipped-once",
        "collection-variant-missing",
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
    assert derived_text == f"FROM {base_tag}\nRUN install ordering tools\n"
    assert tag == derived_tag and tag.startswith("factory-gate-validate:")


def test_variants_change_order_and_every_environment_knob():
    seeds = {v["seed"] for v in determinism.VARIANTS}
    assert len(seeds) == len(determinism.VARIANTS) >= 3
    for knob in ("COLUMNS", "LANG", "TZ", "PYTHONHASHSEED"):
        assert len({v["env"][knob] for v in determinism.VARIANTS}) == len(determinism.VARIANTS)
