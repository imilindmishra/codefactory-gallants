import json
from pathlib import Path

import pytest

from factory import environment
from factory.agents import runner as ar
from factory.stages import mine, propose

REPO = Path(__file__).resolve().parent.parent
CONFIG = environment.load_config(REPO)
ADAPTER = environment.load_adapter(CONFIG)

SOURCE = {
    "src/pkg/__init__.py": b'"""Package."""\nfrom .core import thing\n',
    "src/pkg/core.py": (
        b'def thing(a, b=1, *, c=None):\n    """Do a thing.\n\n    More."""\n\n'
        b"def _hidden():\n    pass\n\n"
        b'class Widget(Base):\n    """A widget."""\n    def __init__(self, x): ...\n'
        b"    def render(self, width=80): ...\n    def _secret(self): ...\n"
    ),
    "src/pkg/_private.py": b"def leaked(): pass\n",
    "docs/guide.md": b"# Guide\n\nText\n\n## Widgets\n",
    "CHANGES.md": b"# Version 1.0\n",
    "other/notes.md": b"# Not indexed\n",
}


def test_symbols_keep_public_api_only():
    syms = {s["name"]: s for s in mine.symbols(SOURCE, "src/pkg", "pkg")}
    assert set(syms) == {
        "pkg.core.thing",
        "pkg.core.Widget",
        "pkg.core.Widget.__init__",
        "pkg.core.Widget.render",
    }
    assert syms["pkg.core.thing"]["signature"] == "(a, b=1, *, c=None)"
    assert syms["pkg.core.thing"]["doc"] == "Do a thing."
    assert syms["pkg.core.Widget"]["bases"] == ["Base"]


def test_docs_index_reads_headings_under_doc_paths_only():
    index = mine.docs_index(SOURCE, ("docs", "CHANGES.md"))
    assert index == [
        {"path": "CHANGES.md", "headings": ["Version 1.0"], "bytes": len(SOURCE["CHANGES.md"])},
        {
            "path": "docs/guide.md",
            "headings": ["Guide", "Widgets"],
            "bytes": len(SOURCE["docs/guide.md"]),
        },
    ]


def test_render_for_prompt_is_bounded():
    syms = mine.symbols(SOURCE, "src/pkg", "pkg")
    text = mine.render_for_prompt(syms, mine.docs_index(SOURCE, ("docs",)))
    assert "pkg.core.Widget.render [method] (self, width=80)" in text
    assert "docs/guide.md: Guide; Widgets" in text
    assert mine.render_for_prompt(syms * 500, [], limit=1000).endswith("[truncated]")


MINED = {"symbols": mine.symbols(SOURCE, "src/pkg", "pkg"), "docs": []}


def card(i, **over):
    base = {
        "title": f"Feature number {i}",
        "kind": "new",
        "subsystem": "pkg.core",
        "behaviour_today": "does x",
        "new_behaviour": "does y",
        "demo_command": "python -c 'import pkg'",
        "target_mistake": "off by one",
        "touched_symbols": ["pkg.core.thing"],
    }
    return {**base, **over}


REPLY = [card(i) for i in range(1, 16)] + [
    card(16, touched_symbols=["pkg.core.does_not_exist"]),
    card(17, title="A Duration type for options"),
    card(18, title="feature NUMBER 3"),
    card(19, kind="bugfix"),
    card(20, demo_command=""),
]


@pytest.fixture
def fake(tmp_path):
    fixtures = tmp_path / "fixtures"
    msgs = propose.messages(CONFIG, ADAPTER, MINED)
    reply = "Here are the cards:\n```json\n" + json.dumps(REPLY) + "\n```\n"
    ar.record_fixture(fixtures, CONFIG, "propose", msgs, reply)
    return ar.FakeAgentRunner(tmp_path, CONFIG, fixtures)


def test_propose_keeps_valid_cards_and_records_every_rejection(fake):
    out = propose.propose(fake, CONFIG, ADAPTER, MINED)
    assert out["proposed"] == 20 and out["parse_error"] is None
    assert len(out["cards"]) == 15 and out["enough"]
    assert [c["id"] for c in out["cards"]][:2] == ["card-01", "card-02"]
    reasons = {r["card"]["title"]: r["reasons"] for r in out["rejected"]}
    assert reasons["Feature number 16"] == ["unknown symbols: ['pkg.core.does_not_exist']"]
    assert reasons["A Duration type for options"] == ["excluded idea: ['duration']"]
    assert reasons["feature NUMBER 3"] == ["duplicate title"]
    assert reasons["Feature number 19"] == ["kind must be one of ['change', 'new']"]
    assert reasons["Feature number 20"] == ["missing demo_command"]


def test_prompt_carries_seeds_exclusions_and_api(fake):
    text = propose.messages(CONFIG, ADAPTER, MINED)[0]["content"]
    assert "max_attempts=N" in text and "subcommand alias" in text
    assert "pkg.core.Widget.render" in text and CONFIG["repo"]["base_commit"] in text
    assert f"Propose {CONFIG['propose']['count']} distinct cards" in text


def test_too_few_valid_cards_is_not_enough(tmp_path):
    fixtures = tmp_path / "fixtures"
    ar.record_fixture(
        fixtures,
        CONFIG,
        "propose",
        propose.messages(CONFIG, ADAPTER, MINED),
        json.dumps([card(1), card(2)]),
    )
    out = propose.propose(ar.FakeAgentRunner(tmp_path, CONFIG, fixtures), CONFIG, ADAPTER, MINED)
    assert len(out["cards"]) == 2 and out["enough"] is False


def test_unparseable_reply_is_recorded_not_raised(tmp_path):
    fixtures = tmp_path / "fixtures"
    ar.record_fixture(
        fixtures,
        CONFIG,
        "propose",
        propose.messages(CONFIG, ADAPTER, MINED),
        "I cannot help with that.",
    )
    out = propose.propose(ar.FakeAgentRunner(tmp_path, CONFIG, fixtures), CONFIG, ADAPTER, MINED)
    assert out["cards"] == [] and "no JSON array" in out["parse_error"]


@pytest.mark.parametrize(
    "text",
    ['[{"title": "a"}]', 'Sure!\n[{"title": "a"}]\nDone.', '```\n[{"title": "a"}]\n```'],
    ids=["bare", "prose-around", "plain-fence"],
)
def test_parse_cards_accepts_common_reply_shapes(text):
    assert propose.parse_cards(text) == [{"title": "a"}]


def test_real_mine_output_covers_the_seed_subsystems():
    mined = json.loads((REPO / "reports" / "mine.json").read_text())
    names = {s["name"] for s in mined["symbols"]}
    for symbol in (
        "click.termui.prompt",
        "click.types.Choice",
        "click.types.Path",
        "click.core.Context",
        "click.testing.CliRunner.invoke",
    ):
        assert symbol in names
    assert not any(
        part.startswith("_") and part != "__init__" for n in names for part in n.split(".")
    )


@pytest.mark.parametrize(
    "title",
    [
        "OptionGroup class",
        "option_group support",
        "Option-Group headings",
        "Duration Type",
        "subcommand_alias",
    ],
    ids=["camel", "snake", "hyphen", "case", "snake-alias"],
)
def test_exclusions_match_after_normalising(title):
    _, rejected = propose.validate(
        [card(1, title=title)], {"pkg.core.thing"}, CONFIG["propose"]["excluded"]
    )
    assert rejected and rejected[0]["reasons"][0].startswith("excluded idea")
