import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import cli, environment, verify
from factory.adapters import click, zod
from factory.agents.runner import ScriptedRunner
from factory.stages import repair, select, solve, spec, testgen, wrong

REPO = Path(__file__).resolve().parent.parent
ZOD_TASK = REPO / "tests" / "fixtures" / "zod_task"
INSTRUCTION = (ZOD_TASK / "instruction.md").read_text()
REQS = spec.parse_requirements(INSTRUCTION)
FEATURE = f"{zod.TESTS_DIR}/factory-number-between.test.ts"

NESTED = "packages/zod/node_modules/zod/index.js"
WRITE_NESTED = f"FILE: {NESTED}\n<<<<<<< SEARCH\n=======\nmodule.exports = {{}};\n>>>>>>> REPLACE\n"

SCHEMAS = "packages/zod/src/v4/classic/schemas.ts"
BASE_TS = (
    "export const alpha = (n: number) => {\n  return n + 1;\n};\n\n"
    "export const beta = (n: number) => {\n  return n * 2;\n};\n"
)
HEAD = f"diff --git a/{SCHEMAS} b/{SCHEMAS}\n--- a/{SCHEMAS}\n+++ b/{SCHEMAS}\n"
PATCH_ALPHA = HEAD + (
    "@@ -1,3 +1,3 @@\n export const alpha = (n: number) => {\n"
    "-  return n + 1;\n+  return n + 2;\n };\n"
)
PATCH_BETA = HEAD + (
    "@@ -5,3 +5,3 @@\n export const beta = (n: number) => {\n"
    "-  return n * 2;\n+  return n * 3;\n };\n"
)
TS = SimpleNamespace(
    SOURCE_DIR="packages/zod/src/v4/classic",
    module_files=lambda paths: [p for p in paths if p.endswith(".ts")],
    owners=lambda source, lines: {"alpha" if n < 5 else "beta" for n in lines},
)
CONFIG = {"environment": {"workdir": "/app"}, "select": {"tasks": 2, "min_jaccard_distance": 0.5}}


def reached_the_container(*args):
    return {"ok": False, "error": "reached the container"}


def test_test_rules_come_from_the_adapter_when_it_has_them():
    seen = []

    def check_tests(files, **kwargs):
        seen.append((files, kwargs))
        return ["from the adapter"]

    files = {FEATURE: (ZOD_TASK / "feature" / FEATURE).read_text()}
    kwargs = {
        "existing": {f"{zod.TESTS_DIR}/number.test.ts"},
        "tests_dir": zod.TESTS_DIR,
        "package": zod.PACKAGE,
        "known": {"zod.ZodNumber"},
        "requirements": REQS,
        "instruction": INSTRUCTION,
    }
    rules = SimpleNamespace(check_tests=check_tests)
    assert testgen.check(files, rules=rules, **kwargs) == ["from the adapter"]
    assert seen == [(files, kwargs)]


def test_vitest_titles_go_to_the_list_their_requirement_tag_names():
    fixture = json.loads((ZOD_TASK / "spec.json").read_text())
    nested = f"{FEATURE}::between > r5 lte alone is unchanged"
    ids = fixture["fail_to_pass"] + fixture["pass_to_pass_extra"] + [nested]
    f2p, p2p = testgen.split_lists(ids, REQS)
    assert f2p == sorted(fixture["fail_to_pass"])
    assert p2p == sorted(fixture["pass_to_pass_extra"] + [nested])


def test_a_collected_title_without_a_known_requirement_is_left_to_g5_not_a_crash():
    stray = [f"{FEATURE}::helper builds a schema", f"{FEATURE}::r9 names no requirement"]
    assert testgen.split_lists(stray, REQS) == (sorted(stray), [])


def test_source_repair_may_not_write_into_a_nested_node_modules(monkeypatch):
    monkeypatch.setattr(solve, "check_in_container", reached_the_container)
    state = {"instruction": INSTRUCTION, "requirements": REQS, "src": {}, "tests": {}, "patch": ""}
    check = {"patch_applies_to_clean_checkout": {"pass": False, "detail": "does not apply"}}
    result = repair.repair(
        ScriptedRunner({"repair": [WRITE_NESTED]}),
        CONFIG,
        zod,
        state,
        [{"gate": "G1", "pass": False, "checks": check}],
        round_no=1,
        card={},
        base_files={},
        known=set(),
        image="img",
        stable=[],
    )
    assert not result["ok"] and result["problems"][0].startswith(f"{NESTED}:")


def test_a_wrong_patch_may_not_write_into_a_nested_node_modules(tmp_path, monkeypatch):
    monkeypatch.setattr(solve, "check_in_container", reached_the_container)
    task = tmp_path / "task"
    (task / "solution").mkdir(parents=True)
    (task / "instruction.md").write_text("## Requirements\n\n- **R1 (NEW).** alpha adds two\n")
    (task / "solution" / "solution.patch").write_text(PATCH_ALPHA)
    out = wrong.make(
        ScriptedRunner({"wrong_impl": [WRITE_NESTED] * wrong.ATTEMPTS}),
        CONFIG,
        zod,
        task,
        {SCHEMAS: BASE_TS},
        "img",
        [],
        tmp_path / "wrong",
    )
    assert not out["R1"]["ok"] and out["R1"]["problems"][0].startswith(f"{NESTED}:")


@pytest.fixture
def two_ts_tasks(tmp_path, monkeypatch):
    tasks = []
    for name, patch in (("alpha", PATCH_ALPHA), ("beta", PATCH_BETA)):
        task = tmp_path / "tasks" / name
        (task / "solution").mkdir(parents=True)
        (task / "task.toml").write_text("")
        (task / "solution" / "solution.patch").write_text(patch)
        tasks.append(task)
    facts = {"level": 4, "ships": True}
    monkeypatch.setattr(
        select,
        "candidate",
        lambda t, ev: {"name": t.name, "subsystem": t.name, "target_mistake": t.name} | facts,
    )
    monkeypatch.setattr(
        select,
        "cross_matrix",
        lambda ts, cells=None: {i.name: {j.name: float(i == j) for j in ts} for i in ts},
    )
    monkeypatch.setattr(environment, "load_config", lambda root: CONFIG)
    monkeypatch.setattr(environment, "load_adapter", lambda config: TS)
    monkeypatch.setattr(environment, "ensure_images", lambda root: ("img", "validation-img"))
    monkeypatch.setattr(
        environment, "export_files", lambda image, workdir, paths: {SCHEMAS: BASE_TS.encode()}
    )
    return tasks


@pytest.mark.parametrize("entry", ["select.run", "verify.selection", "factory select"])
def test_two_tasks_in_one_typescript_file_are_both_selected(two_ts_tasks, tmp_path, entry):
    if entry == "select.run":
        base = {SCHEMAS: BASE_TS}
        result = select.run(two_ts_tasks, base, tmp_path, k=2, min_distance=0.5, adapter=TS)
    elif entry == "verify.selection":
        result = verify.selection(tmp_path, two_ts_tasks, tmp_path, 2, CONFIG)
    else:
        assert cli.cmd_select(tmp_path, two_ts_tasks, Path("ev"), Path("selection.json")) == 0
        result = json.loads((tmp_path / "selection.json").read_text())
    assert result["selected"] == ["alpha", "beta"]
    assert result["touched_functions"] == {
        "alpha": [f"{SCHEMAS}::alpha"],
        "beta": [f"{SCHEMAS}::beta"],
    }


def test_verify_needs_no_semantic_record_from_an_adapter_that_makes_none(tmp_path):
    task, evidence = tmp_path / "tasks" / "t1", tmp_path / "evidence"
    without = SimpleNamespace(SEMANTIC_MUTANTS=False)
    assert verify.semantic_problems(tmp_path, task, evidence, {}, {}, SimpleNamespace()) == [
        "t1 has no semantic/semantic.json"
    ]
    assert verify.semantic_problems(tmp_path, task, evidence, {}, {}, without) == []
    (evidence / "t1" / "semantic").mkdir(parents=True)
    (evidence / "t1" / "semantic" / "semantic.json").write_text('{"runner": "hand"}')
    assert verify.semantic_problems(tmp_path, task, evidence, {}, {}, without) == [
        "t1 semantic mutants were made by 'hand'"
    ]


def _blocks(text: str) -> dict[str, str]:
    parts = re.split(r"(?m)^### (\S+)\n```python\n", text.removesuffix("\n"))
    return {
        parts[i]: parts[i + 1].removesuffix("\n```\n\n").removesuffix("\n```")
        for i in range(1, len(parts), 2)
    }


def _section(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def _render(entry: dict) -> list[dict] | None:
    text = entry["messages"][0]["content"]
    if entry["role"] == "wrong_impl":
        line = _section(text, "Requirement to violate:\n", "\n\nReply with edit blocks")
        rid, tag, req_text = re.fullmatch(r"(R\d+) \((\w+)\): (.*)", line, re.S).groups()
        changed = "\n\n## The correct implementation (changed files)\n"
        instruction = _section(text, "\n## Instruction\n", changed)
        ref = _blocks(text.split(changed, 1)[1])
        requirement = {"id": rid, "tag": tag, "text": req_text}
        return wrong.messages(click, instruction, requirement, ref)
    if entry["role"] == "repair" and text.startswith("A generated task"):
        changed = "\n\n## Current changed library files\n"
        state = {
            "instruction": _section(text, "\n## Instruction\n", changed),
            "src": _blocks(text.split(changed, 1)[1]),
        }
        report = _section(text, "## Failed checks\n", "\n\n## Instruction\n")
        return repair.source_messages(click, state, report)
    return None


def test_click_wrong_and_source_repair_prompts_are_their_recorded_cache_entries():
    recorded = json.loads((REPO / "reports" / "cache_used.json").read_text())
    rendered = 0
    for rel in recorded:
        entry = json.loads((REPO / rel).read_text())
        if len(entry["messages"]) == 1 and (messages := _render(entry)) is not None:
            assert messages == entry["messages"], rel
            rendered += 1
    assert rendered
