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


def copy_as_current_code(evidence, package=None):
    """The committed golden G2/G3 records as data for G5's logic: restamped with the current
    factory source, since G5 is judged here, not the evidence's freshness (test_levels)."""
    from factory.evidence import provenance

    shutil.copytree(GOLDEN_EVIDENCE, evidence)
    for path in evidence.glob("*.json"):
        data = json.loads(path.read_text())
        if isinstance(data.get("provenance"), dict):
            data["provenance"]["factory_source_sha256"] = provenance.source_sha256()
            if package is not None:
                data["provenance"]["package_sha256"] = provenance.tree_sha256(package)
            path.write_text(json.dumps(data))


def test_committed_golden_evidence_passes_g5(golden_package, tmp_path):
    evidence = tmp_path / "ev"
    copy_as_current_code(evidence, golden_package)
    result = trace.g5(golden_package, evidence, collected_as_listed(golden_package))
    assert result["pass"], result["checks"]
    assert result["checks"]["at_least_one_real_new_requirement"]["detail"] == ["R1", "R2"]


def test_g5_refuses_missing_or_stale_evidence(golden_package, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert not trace.g5(golden_package, empty, collected_as_listed(golden_package))["pass"]
    evidence = tmp_path / "ev"
    copy_as_current_code(evidence)
    (golden_package / "instruction.md").write_text("edited after the gates ran\n")
    detail = trace.g5(golden_package, evidence, collected_as_listed(golden_package))["checks"][
        "g2_g3_evidence_for_this_package"
    ]
    assert not detail["pass"] and "G2_nop.json" in detail["detail"]["stale"]


def test_g5_needs_every_oracle_run(golden_package, tmp_path):
    """M4 suspicion 3: G5 once read only G3_oracle_1.json."""
    evidence = tmp_path / "ev"
    copy_as_current_code(evidence)
    (evidence / "G3_oracle_2.json").unlink()
    detail = trace.g5(golden_package, evidence, collected_as_listed(golden_package))["checks"][
        "g2_g3_evidence_for_this_package"
    ]
    assert not detail["pass"] and detail["detail"]["missing"] == ["G3_oracle_2.json"]


def listed(package):
    """The package's feature tests as its lists name them."""
    return [
        n
        for name in ("fail_to_pass.json", "pass_to_pass.json")
        for n in json.loads((package / "tests" / name).read_text())
        if "factory_output_lines" in n
    ]


def collected_as_listed(package):
    return {"ids": listed(package), "error": None}


# The M4 review 2 file set: pytest collects all of these; an AST scan of test_*.py saw none.
HIDDEN = {
    "extra_test.py": "def test_suffix_file_unlisted():\n    assert True\n",
    "test_hidden.py": (
        "def test_r1_listed_name():\n    assert True\n\n\n"
        "class TestOuter:\n    class TestInner:\n"
        "        def test_nested_unlisted(self):\n            assert True\n\n\n"
        "if True:\n\n    def test_in_if_unlisted():\n        assert True\n\n\n"
        "def _helper():\n    assert True\n\n\ntest_alias_unlisted = _helper\n\n\n"
        "class TestDup:\n    def test_r1_listed_name(self):\n        assert False\n"
    ),
}


def collect(package):
    from factory import environment
    from factory.gates import core

    config = environment.load_config(REPO)
    adapter = environment.load_adapter(config)
    rc, tail, image = core.package_image(package)
    assert rc == 0, tail
    return trace.collect_feature_tests(package, adapter, config["environment"]["workdir"], image)


def test_g5_collects_what_pytest_collects_not_what_an_ast_scan_sees(golden_package, tmp_path):
    """M4 review 2, finding 1: six tests pytest collects outside the lists."""
    feature = golden_package / "tests" / "feature" / "tests"
    clean = collect(golden_package)
    assert clean["error"] is None and sorted(clean["ids"]) == sorted(listed(golden_package))
    for name, text in HIDDEN.items():
        (feature / name).write_text(text)
    found = collect(golden_package)
    stray = trace.unlisted(found["ids"], listed(golden_package))["not_in_any_list"]
    assert sorted(n.split("::", 1)[1] for n in stray) == [
        "TestDup::test_r1_listed_name",
        "TestOuter::TestInner::test_nested_unlisted",
        "test_alias_unlisted",
        "test_in_if_unlisted",
        "test_r1_listed_name",
        "test_suffix_file_unlisted",
    ]
    evidence = tmp_path / "ev"
    copy_as_current_code(evidence, golden_package)
    result = trace.g5(golden_package, evidence, found)
    assert [n for n, c in result["checks"].items() if not c["pass"]] == [
        "every_collected_feature_test_is_listed_and_tagged"
    ]


def test_a_feature_file_that_does_not_collect_fails_g5(golden_package, tmp_path):
    """M4 review 2, suspicion 8: a syntax error fails the check instead of crashing G5."""
    (golden_package / "tests" / "feature" / "tests" / "test_broken.py").write_text("def (:\n")
    found = collect(golden_package)
    assert found["error"]
    evidence = tmp_path / "ev"
    copy_as_current_code(evidence, golden_package)
    check = trace.g5(golden_package, evidence, found)["checks"][
        "every_collected_feature_test_is_listed_and_tagged"
    ]
    assert not check["pass"] and check["detail"]["collection_error"]
    assert not trace.g5(golden_package, evidence, None)["pass"]


def test_g5_collects_on_the_graded_tree_with_the_patch_applied(golden_package):
    """M4 review 3, finding 2a: a test defined only once the feature exists."""
    feature = golden_package / "tests" / "feature" / "tests" / "test_factory_output_lines.py"
    feature.write_text(
        feature.read_text()
        + "\n\nimport click.testing as _ct\n\nif hasattr(_ct.Result, 'output_lines'):\n\n"
        "    def test_hidden_only_when_feature_exists():\n        assert True\n"
    )
    found = collect(golden_package)
    stray = trace.unlisted(found["ids"], listed(golden_package))
    assert found["error"] is None
    assert [n.split("::")[-1] for n in stray["not_in_any_list"]] == [
        "test_hidden_only_when_feature_exists"
    ]


def test_g5_sees_items_a_feature_conftest_makes(golden_package):
    """M4 review 3, finding 2b: a conftest collector for non-.py files."""
    extra = golden_package / "tests" / "feature" / "tests" / "extra"
    extra.mkdir()
    (extra / "conftest.py").write_text(
        "import pytest\n\n\nclass Case(pytest.Item):\n    def runtest(self):\n        pass\n\n\n"
        "class CaseFile(pytest.File):\n    def collect(self):\n"
        "        yield Case.from_parent(self, name='test_from_data_file')\n\n\n"
        "def pytest_collect_file(parent, file_path):\n"
        "    if file_path.suffix == '.case':\n"
        "        return CaseFile.from_parent(parent, path=file_path)\n"
    )
    (extra / "hidden.case").write_text("data\n")
    found = collect(golden_package)
    assert found["error"] is None
    assert (
        "tests/extra/hidden.case::test_from_data_file"
        in trace.unlisted(found["ids"], listed(golden_package))["not_in_any_list"]
    )


# M4 review 4, finding 1: a test module that registers itself as a plugin and rewrites
# collection (drops a base file's items, hides its own extra tests under --collect-only).
SELF_PLUGIN = """pytest_plugins = [__name__]


def pytest_collection_modifyitems(config, items):
    items[:] = [
        i
        for i in items
        if "test_options.py" not in i.nodeid
        and not (config.option.collectonly and "hidden" in i.name)
    ]


def test_r1_hidden():
    assert True


def test_unlisted_no_rid_hidden():
    assert True
"""


def test_g5_fails_a_feature_module_that_rewrites_collection(golden_package, tmp_path):
    (golden_package / "tests" / "feature" / "tests" / "test_factory_extra.py").write_text(
        SELF_PLUGIN
    )
    found = collect(golden_package)
    assert found["error"] is None
    assert any("test_options.py" in n for n in found["removed"])  # base items vanished
    evidence = tmp_path / "ev"
    copy_as_current_code(evidence, golden_package)
    check = trace.g5(golden_package, evidence, found)["checks"][
        "every_collected_feature_test_is_listed_and_tagged"
    ]
    assert not check["pass"]
    assert check["detail"]["base_items_removed"]
    assert any("pytest_plugins" in p for p in check["detail"]["plugin_or_hook_code"])
    assert any("pytest_collection_modifyitems" in p for p in check["detail"]["plugin_or_hook_code"])
