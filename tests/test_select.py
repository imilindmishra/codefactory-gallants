"""Selector (5.1): planted failures for every selection rule, touched functions and Jaccard."""

import copy

import pytest

from factory.stages import select

BASE = {
    "src/pkg/m.py": "class A:\n    def f(self):\n        return 1\n\n\ndef g():\n    return 2\n"
}
PATCH_F = (
    "diff --git a/src/pkg/m.py b/src/pkg/m.py\n--- a/src/pkg/m.py\n+++ b/src/pkg/m.py\n"
    "@@ -1,4 +1,4 @@\n class A:\n     def f(self):\n-        return 1\n+        return 10\n \n"
)
PATCH_G_AND_MODULE = (
    "diff --git a/src/pkg/m.py b/src/pkg/m.py\n--- a/src/pkg/m.py\n+++ b/src/pkg/m.py\n"
    "@@ -5,3 +5,6 @@\n \n def g():\n-    return 2\n+    def inner():\n+        return 3\n"
    "+    return inner()\n+X = 1\n"
)


def test_touched_functions_names_the_innermost_function_or_module():
    assert select.touched_functions(PATCH_F, BASE) == {"src/pkg/m.py::A.f"}
    assert select.touched_functions(PATCH_G_AND_MODULE, BASE) == {
        "src/pkg/m.py::g",
        "src/pkg/m.py::g.inner",
        "src/pkg/m.py::<module>",
    }


@pytest.mark.parametrize(
    ("a", "b", "distance"),
    [
        ({"x"}, {"x"}, 0.0),
        ({"x"}, {"y"}, 1.0),
        ({"x", "y"}, {"y", "z"}, 2 / 3),
        (set(), set(), 0.0),
    ],
)
def test_jaccard_distance(a, b, distance):
    assert select.jaccard_distance(a, b) == pytest.approx(distance)


NAMES = ["t1", "t2", "t3", "t4", "t5"]


def candidates():
    return [
        {"name": n, "subsystem": f"sub{i}", "target_mistake": f"mistake {i}", "level": 4}
        for i, n in enumerate(NAMES)
    ]


def matrix():
    return {i: {j: 1.0 if i == j else 0.0 for j in NAMES} for i in NAMES}


def touched():
    return {n: {f"m.py::f{i}"} for i, n in enumerate(NAMES)}


def chosen(cands=None, mat=None, tch=None, k=5):
    return select.choose(
        cands or candidates(), mat or matrix(), tch or touched(), k=k, min_distance=0.5
    )


def test_five_independent_tasks_are_selected():
    out = chosen()
    assert out["selected"] == NAMES and out["enough"] and out["rejected"] == {}


def planted(change):
    cands, mat, tch = candidates(), matrix(), touched()
    change(cands, mat, tch)
    return chosen(cands, mat, tch)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda c, m, t: c[4].update(subsystem="sub0"), "subsystem 'sub0' is taken by t1"),
        (
            lambda c, m, t: c[4].update(target_mistake="  Mistake   0 "),
            "target mistake is taken by t1",
        ),
        (lambda c, m, t: m["t5"].update(t1=1.0), "solution t5 scores 1.0 on t1's tests"),
        (lambda c, m, t: m["t1"].update(t5=0.5), "solution t1 scores 0.5 on t5's tests"),
        (lambda c, m, t: m["t5"].update(t5=0.0), "its solution scores 0.0 on its own tests"),
        (lambda c, m, t: m["t5"].update(t5=None), "its solution scores None on its own tests"),
        (
            lambda c, m, t: t.update(t5={"m.py::f0"}),
            "touched-function Jaccard distance to t1 is 0.00",
        ),
        (lambda c, m, t: c[4].update(subsystem=""), "no subsystem recorded"),
    ],
    ids=[
        "same-subsystem",
        "same-mistake-reworded-spacing",
        "solution-solves-another-task",
        "another-solution-partly-solves-it",
        "own-solution-fails",
        "own-solution-not-graded",
        "touches-the-same-code",
        "no-card",
    ],
)
def test_selection_rejects_each_planted_failure(change, reason):
    out = planted(change)
    assert out["selected"] == NAMES[:4] and not out["enough"]
    assert any(r.startswith(reason) for r in out["rejected"]["t5"]), out["rejected"]


def test_higher_levels_are_taken_first_and_k_caps_the_selection():
    cands = copy.deepcopy(candidates())
    cands[4]["level"] = 6
    out = chosen(cands, k=2)
    assert out["selected"] == ["t5", "t1"]
    assert out["rejected"]["t2"] == ["selection already has 2 tasks"]


def test_sharing_any_top_level_unit_is_the_same_subsystem_even_when_jaccard_is_far():
    """5.6: t5 shares f0 with t1 among three functions (distance 0.75 passes the Jaccard rule),
    yet both edit the same top-level unit, so they are one subsystem in code."""
    tch = touched()
    tch["t5"] = {"m.py::f4", "m.py::a", "m.py::f0"}
    out = chosen(tch=tch)
    assert out["selected"] == NAMES[:4]
    assert any("touches ['m.py::f0'] like t1" in r for r in out["rejected"]["t5"])


@pytest.mark.parametrize(
    ("a", "b"),
    [("termui", "Termui "), ("Off-by-one counting", "off by one counting"), ("a_b", "A B")],
)
def test_labels_fold_case_punctuation_and_spacing(a, b):
    """M5 review 5: free-text labels that mean the same must collide."""
    cands = candidates()
    cands[4].update(subsystem=b, target_mistake=b)
    cands[0].update(subsystem=a, target_mistake=a)
    out = chosen(cands)
    assert any("is taken by t1" in r for r in out["rejected"]["t5"])


def test_methods_of_one_class_are_one_subsystem():
    assert select.units({"p.py::Option.__init__", "p.py::Option.get_default", "p.py::helper"}) == {
        "p.py::Option",
        "p.py::helper",
    }
    tch = touched()
    tch["t1"], tch["t5"] = {"p.py::Option.__init__"}, {"p.py::Option.get_default"}
    assert "t5" in chosen(tch=tch)["rejected"]


def test_candidate_reads_card_fields_and_certifies_now(tmp_path, monkeypatch):
    task, ev = tmp_path / "pkg", tmp_path / "ev"
    task.mkdir()
    (task / "task.toml").write_text(
        '[metadata]\nsubsystem = "click.testing"\ntarget_mistake = "drops stderr"\n'
    )
    monkeypatch.setattr("factory.gates.levels.certify", lambda t, e: {"level": "L4", "ships": True})
    assert select.candidate(task, ev) == {
        "name": "pkg",
        "subsystem": "click.testing",
        "target_mistake": "drops stderr",
        "level": 4,
        "ships": True,
    }
    monkeypatch.setattr(
        "factory.gates.levels.certify", lambda t, e: {"level": None, "ships": False}
    )
    assert select.candidate(task, ev)["level"] == -1


def test_packager_writes_the_card_fields_only_when_set():
    from factory.packager import TaskSpec, _card_metadata

    spec = TaskSpec("t", "d", "i", "p", {}, [], [])
    assert _card_metadata(spec) == ""
    spec.subsystem, spec.target_mistake = "click.core", 'quotes "x"'
    assert _card_metadata(spec) == 'subsystem = "click.core"\ntarget_mistake = "quotes \\"x\\""\n'


def test_blank_and_comment_lines_touch_no_code():
    patch = (
        "diff --git a/src/pkg/m.py b/src/pkg/m.py\n--- a/src/pkg/m.py\n+++ b/src/pkg/m.py\n"
        "@@ -5,3 +5,6 @@\n \n def g():\n     return 2\n+\n+# a comment\n+\n"
    )
    assert select.touched_functions(patch, BASE) == set()


def test_a_decorator_line_belongs_to_its_function():
    base = {"src/pkg/m.py": "class A:\n    def f(self):\n        return 1\n"}
    patch = (
        "diff --git a/src/pkg/m.py b/src/pkg/m.py\n--- a/src/pkg/m.py\n+++ b/src/pkg/m.py\n"
        "@@ -1,3 +1,4 @@\n class A:\n+    @property\n     def f(self):\n         return 1\n"
    )
    assert select.touched_functions(patch, base) == {"src/pkg/m.py::A.f"}


# -- 5.7: patch shapes from M5 review 6 ----------------------------------------------------
SHAPES_BASE = {
    "src/pkg/m.py": "class A:\n    x = 1\n\n    def f(self):\n        a = 1\n        return a\n",
}
HEAD = "diff --git a/src/pkg/m.py b/src/pkg/m.py\n--- a/src/pkg/m.py\n+++ b/src/pkg/m.py\n"


def test_a_patch_that_only_removes_lines_touches_their_function():
    patch = HEAD + "@@ -4,3 +4,2 @@\n     def f(self):\n-        a = 1\n         return a\n"
    assert select.touched_functions(patch, SHAPES_BASE) == {"src/pkg/m.py::A.f"}


def test_a_class_attribute_belongs_to_its_class():
    patch = HEAD + "@@ -1,3 +1,4 @@\n class A:\n     x = 1\n+    y = 2\n \n"
    assert select.touched_functions(patch, SHAPES_BASE) == {"src/pkg/m.py::A"}


def test_non_python_files_are_skipped_not_fatal():
    changes = (
        "diff --git a/CHANGES.md b/CHANGES.md\n--- a/CHANGES.md\n+++ b/CHANGES.md\n"
        "@@ -1,1 +1,2 @@\n # Changes\n+- new thing\n"
    )
    patch = changes + HEAD + "@@ -5,2 +5,2 @@\n-        a = 1\n+        a = 2\n         return a\n"
    assert select.touched_functions(patch, SHAPES_BASE) == {"src/pkg/m.py::A.f"}
    assert select.touched_functions(changes, SHAPES_BASE) == set()


def test_a_shared_export_line_is_not_a_shared_subsystem():
    """M5 review 2, finding 2 (5.9): two features each adding one export to the package's
    __init__ are independent; the shared line only lowers the Jaccard distance."""
    tch = touched()
    tch["t1"] = {"m.py::f0", "p/__init__.py::<module>"}
    tch["t5"] = {"m.py::f4", "p/__init__.py::<module>"}  # distance 1 - 1/3 = 0.67
    assert select.units(tch["t5"]) == {"m.py::f4"}
    assert chosen(tch=tch)["selected"] == NAMES
    tch["t5"] = {"p/__init__.py::<module>"}  # only module lines, shared with t1 below
    tch["t1"] = {"p/__init__.py::<module>"}  # distance 0.0 -> Jaccard decides: rejected
    out = chosen(tch=tch)
    assert any("Jaccard distance to t1 is 0.00" in r for r in out["rejected"]["t5"])


def test_cross_matrix_cells_are_graded_once_across_selections(tmp_path, monkeypatch):
    """M5 review 2, finding 3 (5.10): re-selecting after each new package must not re-grade."""
    from factory.gates import core, determinism

    def package(name, patch):
        task = tmp_path / name
        (task / "solution").mkdir(parents=True)
        (task / "solution" / "solution.patch").write_text(patch)
        (task / "tests").mkdir()
        (task / "tests" / "t.txt").write_text(name)
        return task

    a, b, c = package("a", "pa"), package("b", "pb"), package("c", "pc")
    graded = []
    monkeypatch.setattr(core, "package_image", lambda task: (0, "", "img-" + task.name))
    monkeypatch.setattr(
        determinism,
        "_run_test_sh",
        lambda image, task, patch, env: (
            graded.append((patch, task.name))
            or {"reward": 1.0 if patch == "p" + task.name else 0.0}
        ),
    )
    cells = {}
    first = select.cross_matrix([a, b], cells)
    assert len(graded) == 4 and first["a"] == {"a": 1.0, "b": 0.0}
    select.cross_matrix([a, b], cells)
    assert len(graded) == 4  # nothing graded again
    third = select.cross_matrix([a, b, c], cells)
    assert len(graded) == 9 and third["c"] == {"a": 0.0, "b": 0.0, "c": 1.0}  # only c's 5 cells


def test_a_crashed_cross_matrix_cell_is_graded_again(tmp_path, monkeypatch):
    """7.13 (M5 review 3, suspicion 5): a None reward (crashed environment) is not memoised."""
    from factory.gates import core, determinism

    for name in ("a", "b"):
        (tmp_path / name / "solution").mkdir(parents=True)
        (tmp_path / name / "solution" / "solution.patch").write_text("p" + name)
    a, b = tmp_path / "a", tmp_path / "b"
    graded, crash = [], {"once": True}

    def run(image, task, patch, env):
        graded.append((patch, task.name))
        if (patch, task.name) == ("pa", "b") and crash.pop("once", False):
            return {"reward": None}
        return {"reward": 1.0 if patch == "p" + task.name else 0.0}

    monkeypatch.setattr(core, "package_image", lambda task: (0, "", "img"))
    monkeypatch.setattr(determinism, "_run_test_sh", run)
    cells = {}
    assert select.cross_matrix([a, b], cells)["a"]["b"] is None
    assert select.cross_matrix([a, b], cells)["a"]["b"] == 0.0
    assert graded.count(("pa", "b")) == 2 and len(graded) == 5  # only the crashed cell again
