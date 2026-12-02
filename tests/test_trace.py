"""G5 trace: a planted failure for each check, and the real golden evidence."""

import json
import shutil
from pathlib import Path

import pytest

from factory.gates import trace

REPO = Path(__file__).resolve().parent.parent
REQS = [
    {"id": "R1", "tag": "NEW"},
    {"id": "R2", "tag": "CHANGED"},
    {"id": "R3", "tag": "PRESERVED"},
]
T1, T2, T3 = (
    "tests/t.py::test_r1_new[a]",
    "tests/t.py::test_r2_changed",
    "tests/t.py::test_r3_kept",
)
TESTS = [T1, T2, T3]
WITHOUT = {T1: "failed", T2: "failed", T3: "passed"}
WITH = {T1: "passed", T2: "passed", T3: "passed"}


def failed(reqs=REQS, tests=TESTS, without=WITHOUT, with_patch=WITH):
    result = trace.judge(reqs, tests, without, with_patch)
    return sorted(n for n, c in result["checks"].items() if not c["pass"])


def test_consistent_trace_passes():
    assert failed() == []


@pytest.mark.parametrize(
    ("change", "caught_by"),
    [
        ({"tests": [*TESTS, "tests/t.py::test_untagged"]}, ["every_test_carries_an_r_id"]),
        ({"tests": [*TESTS, "tests/t.py::test_r9_ghost"]}, ["every_test_carries_an_r_id"]),
        ({"tests": [T1, T3]}, ["every_requirement_has_a_test"]),
        ({"without": {**WITHOUT, T3: "failed"}}, ["tags_match_observed_behaviour"]),
        ({"without": {**WITHOUT, T2: "passed"}}, ["tags_match_observed_behaviour"]),
        ({"with_patch": {**WITH, T2: "failed"}}, ["tags_match_observed_behaviour"]),
        (
            {"without": {**WITHOUT, T1: "passed"}},
            ["at_least_one_real_new_requirement", "tags_match_observed_behaviour"],
        ),
        (
            {
                "reqs": [{"id": "R1", "tag": "PRESERVED"}, *REQS[1:]],
                "without": {**WITHOUT, T1: "passed"},
            },
            ["at_least_one_real_new_requirement"],
        ),
    ],
    ids=[
        "untagged-test",
        "unknown-requirement",
        "requirement-without-test",
        "preserved-fails-before",
        "changed-passes-before",
        "changed-fails-after",
        "new-already-passes",
        "no-new-requirement",
    ],
)
def test_g5_catches_planted_failure(change, caught_by):
    assert failed(**change) == caught_by


GOLDEN_EVIDENCE = REPO / "reports" / "golden" / "golden-output-lines"


@pytest.fixture
def golden_package(tmp_path):
    """The committed golden package as G2/G3 saw it (rebuilt the same way, byte for byte)."""
    from factory.packager import build_from_spec_dir

    return build_from_spec_dir(REPO, REPO / "tests" / "fixtures" / "golden_task", tmp_path)


def copy_as_current_code(evidence):
    """The committed golden G2/G3 records as data for G5's logic: restamped with the current
    factory source, since G5 is judged here, not the evidence's freshness (test_levels)."""
    from factory.evidence import provenance

    shutil.copytree(GOLDEN_EVIDENCE, evidence)
    for path in evidence.glob("*.json"):
        data = json.loads(path.read_text())
        if isinstance(data.get("provenance"), dict):
            data["provenance"]["factory_source_sha256"] = provenance.source_sha256()
            path.write_text(json.dumps(data))


def test_committed_golden_evidence_passes_g5(golden_package, tmp_path):
    evidence = tmp_path / "ev"
    copy_as_current_code(evidence)
    result = trace.g5(golden_package, evidence)
    assert result["pass"], result["checks"]
    assert result["checks"]["at_least_one_real_new_requirement"]["detail"] == ["R1", "R2"]


def test_g5_refuses_missing_or_stale_evidence(golden_package, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert not trace.g5(golden_package, empty)["pass"]
    evidence = tmp_path / "ev"
    copy_as_current_code(evidence)
    (golden_package / "instruction.md").write_text("edited after the gates ran\n")
    detail = trace.g5(golden_package, evidence)["checks"]["g2_g3_evidence_for_this_package"]
    assert not detail["pass"] and "G2_nop.json" in detail["detail"]["stale"]
