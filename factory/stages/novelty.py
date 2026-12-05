"""Novelty gate: reject cards whose feature already exists upstream; rank third-party hits last.

A card's "new names" are the keyword arguments and snake_case identifiers its new behaviour
introduces (in backticks or written `name=`), plus CamelCase names in its title or new
behaviour that the base API does not have, minus the parts of its touched symbols (which exist by
construction). Names mentioned in its current behaviour are NOT subtracted: saying "there is no
X today" must not hide X from the search. Each new name is searched for in:
  base     the target repo at the base commit (source, docs, examples, changelog)
  main     the target repo's default branch today
  pulls    titles of the target repo's open pull requests
  third    third-party packages and their organisations' repository names and descriptions
Verdicts: upstream (base/main/pulls hit: reject), novel (rank 0), unverified (names nothing
the search can check, e.g. pure behaviour changes or prose-only cards: kept but rank 1, never
treated as a pass on novelty), third_party (rank 2: last, as PROMPT.md asks).
"""

from __future__ import annotations

import builtins
import gzip
import hashlib
import io
import json
import keyword
import re
import subprocess
import tarfile
import urllib.request
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

from factory import testrun

Fetch = Callable[[str], bytes]
RANK = {"novel": 0, "unverified": 1, "third_party": 2}
USER_AGENT = "task-factory-novelty-gate"
_BACKTICK = re.compile(r"`([^`]+)`")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_KWARG = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=")
_CAMEL = re.compile(r"\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+\b")
# Python's own words are never a card's new names: `x: int | None = None` read `None` as a
# keyword argument and `ValueError` as a new class, and every card hit them (first live run).
_PYTHON = set(keyword.kwlist) | set(keyword.softkwlist) | set(dir(builtins))


def http_fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def new_names(card: dict, known: set[str] = frozenset()) -> list[str]:
    """known: last parts of the base API's symbol names (existing classes are not new)."""
    text = card.get("new_behaviour", "") + " " + card.get("feature", "")
    candidates = set(_KWARG.findall(text))
    for chunk in _BACKTICK.findall(text):
        candidates |= set(_KWARG.findall(chunk))
        candidates |= {w for w in _IDENT.findall(chunk) if "_" in w.strip("_")}
    camel = set(_CAMEL.findall(text + " " + card.get("title", "")))
    candidates |= camel - set(known)
    existing = set()
    for symbol in card.get("touched_symbols", []):
        existing |= set(symbol.split("."))
    return sorted(n for n in candidates - existing - _PYTHON if len(n) >= 4 and not n.isupper())


def _pattern(name: str) -> re.Pattern:
    """snake_case names are distinctive: any whole-word occurrence counts. A plain word (say
    `suffixes`) is also English, so only code-shaped uses count: `name=`, `.name`, `name:`,
    `def name` or a quoted "name"."""
    n = re.escape(name)
    if "_" in name.strip("_"):
        return re.compile(rf"(?<![A-Za-z0-9_]){n}(?![A-Za-z0-9_])")
    return re.compile(
        rf"(?<![A-Za-z0-9_]){n}\s*=(?!=)|\.{n}(?![A-Za-z0-9_])|(?<![A-Za-z0-9_]){n}\s*:"
        rf"|\bdef\s+{n}\b|[\"']{n}[\"']"
    )


def search(
    names: list[str],
    files: dict[str, str],
    limit: int = 5,
    pattern: Callable[[str], re.Pattern] = _pattern,
) -> dict[str, list[str]]:
    """For each name, up to `limit` 'path:line: text' hits as a whole word."""
    hits: dict[str, list[str]] = {}
    for name in names:
        word = pattern(name)
        found = []
        for path in sorted(files):
            for n, line in enumerate(files[path].splitlines(), 1):
                if word.search(line):
                    found.append(f"{path}:{n}: {line.strip()[:160]}")
                    if len(found) >= limit:
                        break
            if len(found) >= limit:
                break
        if found:
            hits[name] = found
    return hits


def verdict(
    card: dict,
    sources: dict[str, dict[str, str]],
    known: set[str] = frozenset(),
    names_of: Callable[[dict, set[str]], list[str]] = new_names,
    pattern: Callable[[str], re.Pattern] = _pattern,
) -> dict:
    names = names_of(card, known)
    hits = {where: search(names, files, pattern=pattern) for where, files in sources.items()}
    upstream = {w: h for w, h in hits.items() if w != "third" and h}
    if not names:
        decision = "unverified"
    elif upstream:
        decision = "upstream"
    elif hits.get("third"):
        decision = "third_party"
    else:
        decision = "novel"
    return {
        "card_id": card.get("id"),
        "new_names": names,
        "hits": hits,
        "verdict": decision,
        "rejected": decision == "upstream",
        "rank": RANK.get(decision),
    }


# -- sources -------------------------------------------------------------------------------
def _tar_texts(blob: bytes, paths: tuple[str, ...], suffixes: tuple[str, ...]) -> dict[str, str]:
    """Text files under paths from a GitHub tarball (its top-level folder is stripped)."""
    files = {}
    with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
        for member in tar.getmembers():
            rel = member.name.split("/", 1)[1] if "/" in member.name else ""
            if (
                member.isfile()
                and (
                    not paths or any(rel == p or rel.startswith(p.rstrip("/") + "/") for p in paths)
                )
                and rel.endswith(suffixes)
            ):
                files[rel] = tar.extractfile(member).read().decode("utf-8", "replace")
    return files


def _cached(cache: Path, name: str, build: Callable[[], dict]) -> dict:
    path = cache / f"{name}.json.gz"
    if path.exists():
        return json.loads(gzip.decompress(path.read_bytes()))
    data = build()
    cache.mkdir(parents=True, exist_ok=True)
    # mtime=0: the cache file's bytes depend only on its content.
    path.write_bytes(gzip.compress(json.dumps(data, sort_keys=True).encode(), mtime=0))
    return data


def git_head(repo: str) -> str:
    out = subprocess.run(
        ["git", "ls-remote", f"https://github.com/{repo}", "HEAD"],
        capture_output=True,
        text=True,
        timeout=120,
    ).stdout.split()
    if not out:
        raise RuntimeError(f"cannot resolve HEAD of {repo}")
    return out[0]


def upstream_sources(
    root: Path,
    config: dict,
    adapter,
    base_files: dict[str, str],
    fetch: Fetch = http_fetch,
    head: Callable[[str], str] = git_head,
) -> tuple[dict[str, dict[str, str]], dict]:
    """The four search corpora, fetching (once, then from cache/upstream/) what is remote."""
    cfg, cache = config["novelty"], root / "cache" / "upstream"
    repo = cfg["upstream"]
    paths = (adapter.SOURCE_DIR, *adapter.DOC_PATHS)
    suffixes = testrun.text_suffixes(adapter)
    notes: dict = {}

    def main() -> dict:
        commit = head(repo)
        blob = fetch(f"https://codeload.github.com/{repo}/tar.gz/{commit}")
        return {"commit": commit, "files": _tar_texts(blob, paths, suffixes)}

    def pulls() -> dict:
        titles = []
        for page in range(1, 11):
            batch = json.loads(
                fetch(
                    f"https://api.github.com/repos/{repo}/pulls?state=open&per_page=100&page={page}"
                )
            )
            titles += [f"#{p['number']} {p['title']}" for p in batch]
            if len(batch) < 100:
                break
        return {"titles": titles}

    def third() -> dict:
        files = {}
        for other in cfg["third_party"]:
            for rel, text in _tar_texts(
                fetch(f"https://codeload.github.com/{other}/tar.gz/HEAD"), (), suffixes
            ).items():
                files[f"{other}/{rel}"] = text
        for org in cfg.get("third_party_orgs", []):
            repos = json.loads(fetch(f"https://api.github.com/orgs/{org}/repos?per_page=100"))
            files[f"{org}/REPOSITORIES"] = "\n".join(
                f"{r['name']}: {r.get('description') or ''}" for r in repos
            )
        return {"files": files}

    m, p, t = (
        _cached(cache, "main", main),
        _cached(cache, "pulls", pulls),
        _cached(cache, "third_party", third),
    )
    notes = {
        "main_commit": m["commit"],
        "open_pulls": len(p["titles"]),
        "third_party_files": len(t["files"]),
    }
    return {
        "base": base_files,
        "main": m["files"],
        "pulls": {"open-pull-requests": "\n".join(p["titles"])},
        "third": t["files"],
    }, notes


def card_key(card: dict) -> str:
    """File name for a card's novelty evidence: its id plus a hash of its content, so a later
    run's card with the same id never overwrites evidence an earlier rejection points to."""
    digest = hashlib.sha256(json.dumps(card, sort_keys=True).encode()).hexdigest()[:12]
    return f"{card.get('id', 'card')}-{digest}"


def judge(
    card: dict,
    sources: dict,
    notes: dict,
    base_commit: str,
    known: set[str],
    out_dir: Path,
    runner_kind: str = "live",
    *,
    adapter: ModuleType | None = None,
) -> dict:
    """The verdict for one card, written with its provenance to out_dir/<card_key>.json."""
    hooks = {
        arg: getattr(adapter, hook)
        for arg, hook in (("names_of", "new_names"), ("pattern", "name_pattern"))
        if hasattr(adapter, hook)
    }
    result = verdict(card, sources, known, **hooks) | {
        "card": card,
        "sources": notes,
        "base_commit": base_commit,
        "runner": runner_kind,
        "file": f"{card_key(card)}.json",
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / result["file"]).write_text(json.dumps(result, indent=1) + "\n")
    return result


def known_names(raw: dict[str, bytes], adapter) -> set[str]:
    from factory.stages import mine

    return {
        s["name"].split(".")[-1]
        for s in mine.symbols(raw, adapter.SOURCE_DIR, adapter.PACKAGE, adapter=adapter)
    }


def run_cards(
    root: Path,
    cards: list[dict],
    out_dir: Path,
    fetch: Fetch = http_fetch,
    runner_kind: str = "live",
) -> list[dict]:
    from factory import environment

    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    tag, _ = environment.ensure_images(root)
    raw = environment.export_files(
        tag, config["environment"]["workdir"], [adapter.SOURCE_DIR, *adapter.DOC_PATHS]
    )
    base = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    sources, notes = upstream_sources(root, config, adapter, base, fetch)
    known = known_names(raw, adapter)
    return [
        judge(
            card,
            sources,
            notes,
            config["repo"]["base_commit"],
            known,
            out_dir,
            runner_kind,
            adapter=adapter,
        )
        for card in cards
    ]


def seed_cards(config: dict) -> list[dict]:
    """The brief's seed features as cards, so the gate can judge them before any model runs."""
    return [
        {
            "id": f"seed-{i}",
            "title": s["feature"],
            "subsystem": s["subsystem"],
            "feature": s["feature"],
            "new_behaviour": s["feature"],
            "behaviour_today": "",
        }
        for i, s in enumerate(config.get("seeds", []), 1)
    ]
