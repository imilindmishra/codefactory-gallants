import json
import re
import string
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
PROMPTS = REPO / "factory" / "prompts"
ROLES = {
    "propose": "propose",
    "spec": "spec",
    "solve": "solver_a",
    "testgen": "testgen_b",
    "repair": "repair",
    "repair_tests": "testgen_b",
    "harden": "testgen_b",
    "wrong": "wrong_impl",
    "semantic_mutants": "mutant",
    "mutant_triage": "triage_a",
    "g8_solve": "solver_c",
    "g8_classify": "repair",
}
VITEST = ("propose", "spec", "solve", "testgen", "repair", "repair_tests", "harden", "wrong")


def _parts(path: Path) -> list[tuple]:
    return list(string.Formatter().parse(path.read_text()))


@pytest.fixture(scope="module")
def cached_prompts() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in (REPO / "cache" / "llm").glob("*.json"):
        entry = json.loads(path.read_text())
        found.setdefault(entry["role"], []).append(entry["messages"][0]["content"])
    return found


@pytest.mark.parametrize("name", sorted(ROLES))
def test_root_prompt_still_renders_a_committed_click_call(name, cached_prompts):
    parts = _parts(PROMPTS / f"{name}.md")
    pattern = re.compile(
        "".join(re.escape(text) + ("" if field is None else "(.*?)") for text, field, *_ in parts),
        re.S,
    )
    head = parts[0][0]
    assert any(
        sent.startswith(head) and pattern.fullmatch(sent) for sent in cached_prompts[ROLES[name]]
    )


@pytest.mark.parametrize("name", VITEST)
def test_vitest_prompt_takes_the_root_placeholders_and_keeps_its_sections(name):
    def shape(path: Path) -> tuple[set, list]:
        fields = {field for _, field, _, _ in _parts(path) if field is not None}
        return fields, re.findall(r"^## .*$", path.read_text(), re.M)

    assert shape(PROMPTS / "vitest" / f"{name}.md") == shape(PROMPTS / f"{name}.md")
