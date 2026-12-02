import gzip
import io
import json
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory.stages import novelty

REPO = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    ("card", "expected"),
    [
        ({"new_behaviour": "`prompt(..., max_attempts=N)` aborts"}, ["max_attempts"]),
        ({"new_behaviour": "add `Result.output_lines`"}, ["output_lines"]),
        ({"new_behaviour": "a suffixes= allow-list"}, ["suffixes"]),
        (
            {
                "new_behaviour": "`fn(x=1, max_attempts=2)`",
                "behaviour_today": "fn(x) has no max_attempts today",
            },
            ["max_attempts"],  # mentioning it in today's behaviour must not hide it (3.11)
        ),
        (
            {
                "new_behaviour": "`default_map` strict",
                "touched_symbols": ["pkg.Context.default_map"],
            },
            [],
        ),
        ({"new_behaviour": "Deprecated values warn once on stderr"}, []),
    ],
    ids=[
        "kwarg-in-backticks",
        "snake-attribute",
        "bare-kwarg",
        "named-in-behaviour-today",
        "touched",
        "no-names",
    ],
)
def test_new_names(card, expected):
    assert novelty.new_names(card) == expected


FILES = {
    "src/pkg/core.py": "def run(terminal_width=None):\n    '''The suffixes are removed.'''\n",
    "docs/a.md": "use `obj.suffixes` here\n",
}


@pytest.mark.parametrize(
    ("name", "found"),
    [
        ("terminal_width", ["src/pkg/core.py:1"]),
        ("suffixes", ["docs/a.md:1"]),
        ("width", []),
        ("max_attempts", []),
    ],
    ids=["snake-whole-word", "plain-word-code-use-only", "substring-of-snake", "absent"],
)
def test_search_matches_whole_words_and_code_shaped_plain_words(name, found):
    hits = novelty.search([name], FILES).get(name, [])
    assert [h.split(": ", 1)[0] for h in hits] == found


def sources(base="", main="", pulls="", third=""):
    return {
        "base": {"b.py": base},
        "main": {"m.py": main},
        "pulls": {"p": pulls},
        "third": {"t.py": third},
    }


CARD = {"id": "c1", "new_behaviour": "add `max_attempts=` to prompt"}


@pytest.mark.parametrize(
    ("srcs", "verdict", "rejected", "rank"),
    [
        (sources(), "novel", False, 0),
        (sources(base="prompt(max_attempts=3)"), "upstream", True, None),
        (sources(main="max_attempts = 3"), "upstream", True, None),
        (sources(pulls="#12 Add max_attempts to prompt"), "upstream", True, None),
        (sources(third="def ask(max_attempts=3): ..."), "third_party", False, 2),
    ],
    ids=["novel", "in-base", "in-main", "in-open-pr", "third-party-only"],
)
def test_verdicts(srcs, verdict, rejected, rank):
    out = novelty.verdict(CARD, srcs)
    assert (out["verdict"], out["rejected"], out["rank"]) == (verdict, rejected, rank)


def test_card_naming_nothing_new_is_unverified_not_novel():
    out = novelty.verdict({"id": "c2", "new_behaviour": "warn once on stderr"}, sources())
    assert out["verdict"] == "unverified" and not out["rejected"]
    assert novelty.RANK["novel"] < out["rank"] < novelty.RANK["third_party"]


# -- 3.11: the reviewer's rewordings of seed 5 (terminal_width= exists at the base commit) ----
BASE_HAS_IT = sources(base="def invoke(self, cli, terminal_width=None): ...")


@pytest.mark.parametrize(
    "card",
    [
        {"new_behaviour": "`CliRunner.invoke(..., terminal_width=N)` renders at width N"},
        {
            "new_behaviour": "`CliRunner.invoke(..., terminal_width=N)` renders at width N",
            "behaviour_today": "There is no terminal_width argument today",
        },
    ],
    ids=["as-written", "named-in-behaviour-today"],
)
def test_seed_5_rewordings_that_name_the_feature_are_rejected(card):
    assert novelty.verdict({"id": "s5", **card}, BASE_HAS_IT)["verdict"] == "upstream"


def test_prose_only_rewording_is_unverified_not_novel():
    card = {"id": "s5", "new_behaviour": "let the test runner render at a chosen terminal width"}
    out = novelty.verdict(card, BASE_HAS_IT)
    assert out["verdict"] == "unverified" and out["rank"] > novelty.RANK["novel"]


def test_new_camelcase_names_are_searched_but_existing_classes_are_not():
    card = {
        "id": "c",
        "title": "OptionGroup class",
        "new_behaviour": "an OptionGroup holds options shown under one Context heading",
    }
    assert novelty.new_names(card, known={"Context", "Option"}) == ["OptionGroup"]
    out = novelty.verdict(card, sources(third="class OptionGroup: ..."), {"Context"})
    assert out["verdict"] == "third_party" and out["rank"] == novelty.RANK["third_party"]


def test_judge_writes_evidence_keyed_by_card_content(tmp_path):
    card = {"id": "card-01", "new_behaviour": "add `max_attempts=`"}
    first = novelty.judge(
        card, sources(), {"main_commit": "m"}, "b" * 40, set(), tmp_path, "scripted"
    )
    saved = json.loads((tmp_path / first["file"]).read_text())
    assert saved["runner"] == "scripted" and saved["base_commit"] == "b" * 40
    assert saved["sources"] == {"main_commit": "m"} and saved["card"] == card
    other = novelty.judge(
        {**card, "new_behaviour": "add `retries=`"}, sources(), {}, "b" * 40, set(), tmp_path
    )
    assert other["file"] != first["file"] and (tmp_path / first["file"]).exists()


def tarball(top, files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"{top}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_upstream_sources_fetch_once_then_come_from_the_cache(tmp_path):
    calls = []

    def fetch(url):
        calls.append(url)
        if "codeload" in url and "pallets" in url:
            return tarball(
                "click-abc",
                {"src/pkg/core.py": "max_attempts = 1\n", "tests/test_x.py": "ignored\n"},
            )
        if "codeload" in url:
            return tarball("other-xyz", {"lib.py": "x = 1\n"})
        if "/pulls" in url:
            return json.dumps([{"number": 7, "title": "Add retries"}]).encode()
        return json.dumps([{"name": "click-thing", "description": "adds things"}]).encode()

    config = {
        "novelty": {
            "upstream": "pallets/click",
            "third_party": ["a/b"],
            "third_party_orgs": ["org"],
        }
    }
    adapter = SimpleNamespace(SOURCE_DIR="src/pkg", DOC_PATHS=("docs",))
    srcs, notes = novelty.upstream_sources(
        tmp_path, config, adapter, {"b.py": ""}, fetch, head=lambda repo: "abc123"
    )
    assert srcs["main"] == {"src/pkg/core.py": "max_attempts = 1\n"}  # tests/ not searched
    assert srcs["pulls"]["open-pull-requests"] == "#7 Add retries"
    assert srcs["third"]["org/REPOSITORIES"] == "click-thing: adds things"
    assert notes == {"main_commit": "abc123", "open_pulls": 1, "third_party_files": 2}
    first = len(calls)
    again, _ = novelty.upstream_sources(
        tmp_path,
        config,
        adapter,
        {"b.py": ""},
        lambda url: pytest.fail("fetched again"),
        head=lambda repo: pytest.fail("ls-remote"),
    )
    assert again == srcs and len(calls) == first
    cached = tmp_path / "cache" / "upstream" / "main.json.gz"
    assert json.loads(gzip.decompress(cached.read_bytes()))["commit"] == "abc123"


def test_seed_evidence_rejects_the_seed_that_already_exists():
    """Seed 5 (CliRunner terminal_width=) already exists at the base commit."""
    seed5 = json.loads(next((REPO / "reports" / "novelty").glob("seed-5-*.json")).read_text())
    assert seed5["verdict"] == "upstream" and seed5["new_names"] == ["terminal_width"]
    assert any(
        "docs/testing.md" in h and "terminal_width=60" in h
        for h in seed5["hits"]["base"]["terminal_width"]
    )
    seed1 = json.loads(next((REPO / "reports" / "novelty").glob("seed-1-*.json")).read_text())
    assert seed1["verdict"] == "novel" and seed1["new_names"] == ["max_attempts"]


def test_python_keywords_and_builtins_are_never_new_names():
    """First live run: `max_attempts: int | None = None` gave the names None and ValueError,
    which every source contains, so every card was rejected as already upstream."""
    from factory.stages import novelty

    card = {
        "title": "prompt max_attempts",
        "new_behaviour": "Add `max_attempts: int | None = None`. Values below 1 raise "
        "ValueError; TypeError for a bool. `None` keeps today's behaviour.",
        "touched_symbols": ["click.termui.prompt"],
    }
    assert novelty.new_names(card) == ["max_attempts"]
