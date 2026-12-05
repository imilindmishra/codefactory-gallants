import io
import json
import re
import subprocess
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import environment, prompts, testrun
from factory.adapters import zod
from factory.stages import mine, novelty, propose, solve, spec

REPO = Path(__file__).resolve().parent.parent
ZODLIKE = SimpleNamespace(
    PACKAGE="zod",
    SOURCE_DIR="src",
    TESTS_DIR="src/tests",
    DOC_PATHS=("docs",),
    PROMPT_VARIANT="vitest",
    SOURCE_SUFFIX=".ts",
    CODE_FENCE="ts",
    SOURCE_LIMIT=120,
    DOC_SUFFIXES=(".mdx",),
    TEXT_SUFFIXES=(".ts",),
    symbols=lambda files, source_dir, package: [
        {"name": "zod.schemas.ZodString", "kind": "class", "bases": [], "doc": ""}
    ],
    symbol_source=lambda files, name, source_dir, package: f"class {name.split('.')[-1]} {{}}",
    new_names=lambda card, known: sorted(set(re.findall(r"\.(\w+)\(", card["new_behaviour"]))),
    name_pattern=lambda name: re.compile(rf"^\s*{name}\("),
)
CARD = {
    "id": "card-01",
    "title": "ULID strings",
    "kind": "new",
    "subsystem": "schemas",
    "behaviour_today": "no ULID check",
    "new_behaviour": "add a `.ulid()` check",
    "demo_command": "node -e 'z.string().ulid()'",
    "touched_symbols": ["zod.schemas.ZodString"],
}
CONFIG = {
    "repo": {"base_commit": "a" * 40, "url": "https://github.com/colinhacks/zod"},
    "propose": {"count": 1, "excluded": []},
}


def test_mine_reads_symbols_and_doc_suffixes_from_the_adapter():
    files = {
        "src/schemas.ts": b"export class ZodString {}\n",
        "docs/api.mdx": b"# API\n## Strings\n",
        "docs/conf.py": b"# not a document\n",
    }
    assert mine.symbols(files, "src", "zod", adapter=ZODLIKE) == ZODLIKE.symbols(files, "", "")
    assert mine.docs_index(files, ("docs",), adapter=ZODLIKE) == [
        {
            "path": "docs/api.mdx",
            "headings": ["API", "Strings"],
            "bytes": len(files["docs/api.mdx"]),
        }
    ]


def tarball(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text in files.items():
            info = tarfile.TarInfo(f"zod-abc/{name}")
            info.size = len(text.encode())
            tar.addfile(info, io.BytesIO(text.encode()))
    return buf.getvalue()


def test_novelty_takes_names_patterns_known_symbols_and_upstream_files_from_the_adapter(tmp_path):
    assert novelty.known_names({"src/schemas.ts": b""}, ZODLIKE) == {"ZodString"}
    upstream = {"src/schemas.ts": "  ulid(params) {\n", "src/legacy.py": "ulid = 1\n"}
    config = {"novelty": {"upstream": "colinhacks/zod", "third_party": []}}
    sources, _ = novelty.upstream_sources(
        tmp_path,
        config,
        ZODLIKE,
        {"src/schemas.ts": "  ulid(params) {\n"},
        lambda url: tarball(upstream) if "codeload" in url else b"[]",
        head=lambda repo: "abc",
    )
    assert sources["main"] == {"src/schemas.ts": "  ulid(params) {\n"}
    out = novelty.judge(CARD, sources, {}, "b" * 40, set(), tmp_path / "novelty", adapter=ZODLIKE)
    assert out["new_names"] == ["ulid"] and out["verdict"] == "upstream"
    assert out["hits"]["base"] == {"ulid": ["src/schemas.ts:1: ulid(params) {"]}


def test_propose_spec_and_solve_render_the_variant_prompt_with_target_source(monkeypatch, tmp_path):
    (tmp_path / "vitest").mkdir()
    for name, fields in (
        ("propose", "{package}|{api}"),
        ("spec", "{package}|{title}|{sources}"),
        ("solve", "{package}|{tests_dir}|{instruction}|{sources}"),
    ):
        (tmp_path / f"{name}.md").write_text("ROOT")
        (tmp_path / "vitest" / f"{name}.md").write_text(fields)
    monkeypatch.setattr(prompts, "DIR", tmp_path)
    mined = {
        "symbols": ZODLIKE.symbols({}, "", ""),
        "docs": [{"path": "docs/api.mdx", "headings": ["API"]}],
    }
    api = mine.render_for_prompt(mined["symbols"], mined["docs"], ZODLIKE.SOURCE_LIMIT)
    assert api.endswith("[truncated]")
    assert propose.messages(CONFIG, ZODLIKE, mined)[0]["content"] == f"zod|{api}"
    files = {"src/schemas.ts": "export class ZodString {}\n" * 10}
    assert spec.messages(CONFIG, ZODLIKE, CARD, files)[0]["content"] == (
        "zod|ULID strings|### zod.schemas.ZodString\n```ts\nclass ZodString {}\n```"
    )
    shown = f"### src/schemas.ts\n```ts\n{files['src/schemas.ts']}\n```"[: ZODLIKE.SOURCE_LIMIT]
    assert solve.messages(CONFIG, ZODLIKE, "Do it.", CARD, files)[0]["content"] == (
        f"zod|src/tests|Do it.|{shown}\n[truncated]"
    )


def test_solve_refuses_edits_inside_a_nested_tests_dir():
    files = {
        "packages/zod/src/v4/classic/schemas.ts": "a",
        "packages/zod/src/v4/classic/tests/string.test.ts": "a",
    }
    for name, search in (("string", "a"), ("new", "")):
        edit = [{"path": f"{zod.TESTS_DIR}/{name}.test.ts", "search": search, "replace": "b"}]
        with pytest.raises(solve.EditError, match=f"under {zod.TESTS_DIR}/ are not allowed"):
            solve.apply_edits(files, edit, zod.TESTS_DIR, testrun.protected(zod))
    edit = [{"path": "packages/zod/src/v4/classic/schemas.ts", "search": "a", "replace": "b"}]
    assert solve.apply_edits(files, edit, zod.TESTS_DIR, testrun.protected(zod)) == {
        "packages/zod/src/v4/classic/schemas.ts": "b"
    }


def test_solve_check_runs_the_solve_targets_through_docker_run(monkeypatch):
    seen = []

    def docker_run(args, *, timeout, input=None):
        seen.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(environment, "docker_run", docker_run)
    monkeypatch.setattr(zod, "SOLVE_TARGETS", (zod.TESTS_DIR,), raising=False)
    solve.check_in_container("img", "/app", zod, {"packages/zod/src/v4/classic/a.ts": "x"}, [])
    (args,) = seen
    assert args[:3] == ["--rm", "--network", "none"]
    assert f"--outputFile=/out/junit.xml {zod.TESTS_DIR} > /out/pytest.txt" in args[-1]


@pytest.fixture(scope="module")
def click_world():
    config = environment.load_config(REPO)
    adapter = environment.load_adapter(config)
    tag, _ = environment.ensure_images(REPO)
    paths = [adapter.SOURCE_DIR, *adapter.DOC_PATHS]
    return config, adapter, environment.export_files(tag, config["environment"]["workdir"], paths)


def test_click_renders_the_messages_its_used_cache_entries_were_made_for(click_world):
    config, adapter, raw = click_world
    files = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    used = [
        json.loads((REPO / p).read_text())
        for p in json.loads((REPO / "reports" / "cache_used.json").read_text())
    ]
    mined = {
        "symbols": mine.symbols(raw, adapter.SOURCE_DIR, adapter.PACKAGE, adapter=adapter),
        "docs": mine.docs_index(raw, adapter.DOC_PATHS, adapter=adapter),
    }
    first = propose.messages(config, adapter, mined)
    replies = [e["text"] for e in used if e["role"] == "propose" and e["messages"] == first]
    assert replies
    cards, _ = propose.validate(
        propose.parse_cards(replies[0]),
        {s["name"] for s in mined["symbols"]},
        config["propose"]["excluded"],
    )
    by_title = {c["title"]: c for c in cards}
    title = re.compile(r"^- Title: (.*)$", re.M)
    specs = [
        (by_title[t], e)
        for e in used
        if e["role"] == "spec" and (t := title.search(e["messages"][0]["content"])[1]) in by_title
    ]
    solver = [e["messages"][:1] for e in used if e["role"] == "solver_a"]
    assert specs
    for card, entry in specs:
        assert spec.messages(config, adapter, card, files) == entry["messages"]
        instruction = spec.strip_fence(entry["text"])
        if not spec.problems(instruction, spec.parse_requirements(instruction)):
            assert solve.messages(config, adapter, instruction, card, files) in solver
