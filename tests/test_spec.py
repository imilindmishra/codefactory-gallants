from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import environment
from factory.agents import runner as ar
from factory.stages import spec

REPO = Path(__file__).resolve().parent.parent
CONFIG = environment.load_config(REPO)
ADAPTER = SimpleNamespace(SOURCE_DIR="src/pkg", PACKAGE="pkg")
FILES = {
    "src/pkg/__init__.py": "from .core import run\n",
    "src/pkg/core.py": (
        "def run(x, y=2):\n    return x + y\n\n"
        "class Widget:\n    def render(self, width=80):\n        return '-' * width\n"
    ),
}
CARD = {
    "id": "card-07",
    "title": "Widget borders",
    "kind": "new",
    "subsystem": "pkg.core",
    "behaviour_today": "render draws a line",
    "new_behaviour": "render(border=True) frames it",
    "demo_command": "python -c 'print(Widget().render(border=True))'",
    "target_mistake": "off by one",
    "touched_symbols": ["pkg.core.Widget.render", "pkg.core.run"],
}


@pytest.mark.parametrize(
    ("name", "starts"),
    [
        ("pkg.core.run", "def run(x, y=2):"),
        ("pkg.core.Widget.render", "def render(self, width=80):"),
        ("pkg.core.Widget", "class Widget:"),
        ("pkg.core.missing", ""),
        ("other.core.run", ""),
    ],
    ids=["function", "method", "class", "missing", "other-package"],
)
def test_symbol_source(name, starts):
    src = spec.symbol_source(FILES, name, "src/pkg", "pkg")
    assert src.startswith(starts) if starts else src == ""


def test_golden_instruction_parses_cleanly():
    text = (REPO / "tests" / "fixtures" / "golden_task" / "instruction.md").read_text()
    reqs = spec.parse_requirements(text)
    assert [(r["id"], r["tag"]) for r in reqs] == [
        ("R1", "NEW"),
        ("R2", "NEW"),
        ("R3", "PRESERVED"),
    ]
    assert reqs[0]["text"].startswith("`Result.output_lines` is a read-only property")
    assert "terminal output" in reqs[0]["text"]  # continuation lines are joined
    lines = text.splitlines()
    assert lines[reqs[2]["start"]].startswith("- **R3 (PRESERVED).**")
    assert reqs[0]["end"] == reqs[1]["start"]  # spans let G9 delete one requirement
    assert spec.problems(text, reqs) == []


GOOD = "# T\n\nIntro.\n\n## Requirements\n\n- **R1 (NEW).** a\n- **R2 (CHANGED).** b\n"


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (GOOD.replace("R2 (CHANGED)", "R3 (CHANGED)"), "not numbered R1..R2"),
        (GOOD.replace("CHANGED", "MODIFIED"), "unknown tags ['MODIFIED']"),
        (GOOD.replace("(NEW)", "(PRESERVED)"), "no NEW requirement"),
        (GOOD + "\n```python\na = 1\nb = 2\nc = 3\nd = 4\n```\n", "code block longer than 3"),
        (GOOD + "\nSee tests/test_x.py.\n", "mentions files under tests/"),
        ("# T\n\nNo requirements here.\n", "no requirements in the form"),
    ],
    ids=["gap", "bad-tag", "no-new", "long-code", "mentions-tests", "none"],
)
def test_problems(text, problem):
    issues = spec.problems(text, spec.parse_requirements(text))
    assert any(problem in issue for issue in issues), issues


def test_short_code_and_good_spec_have_no_problems():
    text = GOOD + "\n```python\nWidget().render(border=True)\n```\n"
    assert spec.problems(text, spec.parse_requirements(text)) == []


def test_write_spec_with_fake_runner(tmp_path):
    msgs = spec.messages(CONFIG, ADAPTER, CARD, FILES)
    prompt = msgs[0]["content"]
    assert "def render(self, width=80):" in prompt and "def run(x, y=2):" in prompt
    assert "render(border=True) frames it" in prompt and "off by one" not in prompt
    fixtures = tmp_path / "fixtures"
    ar.record_fixture(fixtures, CONFIG, "spec", msgs, "```markdown\n" + GOOD + "```")
    out = spec.write_spec(
        ar.FakeAgentRunner(tmp_path, CONFIG, fixtures), CONFIG, ADAPTER, CARD, FILES
    )
    assert out["ok"] and out["problems"] == [] and out["card_id"] == "card-07"
    assert out["instruction"] == GOOD
    assert [r["tag"] for r in out["requirements"]] == ["NEW", "CHANGED"]


def test_write_spec_reports_problems_instead_of_raising(tmp_path):
    msgs = spec.messages(CONFIG, ADAPTER, CARD, FILES)
    fixtures = tmp_path / "fixtures"
    ar.record_fixture(fixtures, CONFIG, "spec", msgs, "Sorry, I can't.")
    out = spec.write_spec(
        ar.FakeAgentRunner(tmp_path, CONFIG, fixtures), CONFIG, ADAPTER, CARD, FILES
    )
    assert not out["ok"] and out["requirements"] == []
