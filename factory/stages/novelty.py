"""Novelty gate: reject cards whose feature already exists upstream; rank third-party hits last.

A card's "new names" are the keyword arguments and snake_case identifiers its new behaviour
introduces (in backticks or written `name=`), minus names its current behaviour or its touched
symbols already use. Each new name is searched for as a whole word in:
  base     the target repo at the base commit (source, docs, examples, changelog)
  main     the target repo's default branch today
  pulls    titles of the target repo's open pull requests
  third    third-party packages and their organisations' repository names and descriptions
Verdicts: upstream (base/main/pulls hit: reject), third_party (kept, ranked last), novel,
no_new_names (a change to existing behaviour that names nothing new: kept, ranked after novel).
"""

from __future__ import annotations

import gzip
import io
import json
import re
import subprocess
import tarfile
import urllib.request
from collections.abc import Callable
from pathlib import Path

Fetch = Callable[[str], bytes]
RANK = {"novel": 0, "no_new_names": 1, "third_party": 2}
USER_AGENT = "task-factory-novelty-gate"
_BACKTICK = re.compile(r"`([^`]+)`")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_KWARG = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=")


def http_fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def new_names(card: dict) -> list[str]:
    text = card.get("new_behaviour", "") + " " + card.get("feature", "")
    candidates = set(_KWARG.findall(text))
    for chunk in _BACKTICK.findall(text):
        candidates |= set(_KWARG.findall(chunk))
        candidates |= {w for w in _IDENT.findall(chunk) if "_" in w.strip("_")}
    existing = set(_IDENT.findall(card.get("behaviour_today", "")))
    for symbol in card.get("touched_symbols", []):
        existing |= set(symbol.split("."))
    return sorted(n for n in candidates - existing if len(n) >= 4 and not n.isupper())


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


def search(names: list[str], files: dict[str, str], limit: int = 5) -> dict[str, list[str]]:
    """For each name, up to `limit` 'path:line: text' hits as a whole word."""
    hits: dict[str, list[str]] = {}
    for name in names:
        word = _pattern(name)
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


def verdict(card: dict, sources: dict[str, dict[str, str]]) -> dict:
    names = new_names(card)
    hits = {where: search(names, files) for where, files in sources.items()}
    upstream = {w: h for w, h in hits.items() if w != "third" and h}
    if not names:
        decision = "no_new_names"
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
def _tar_texts(blob: bytes, paths: tuple[str, ...]) -> dict[str, str]:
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
                and rel.endswith((".py", ".md", ".rst", ".txt", ".toml", ".cfg"))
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
    notes: dict = {}

    def main() -> dict:
        commit = head(repo)
        blob = fetch(f"https://codeload.github.com/{repo}/tar.gz/{commit}")
        return {"commit": commit, "files": _tar_texts(blob, paths)}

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
                fetch(f"https://codeload.github.com/{other}/tar.gz/HEAD"), ()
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


def run_cards(
    root: Path, cards: list[dict], out_dir: Path, fetch: Fetch = http_fetch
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
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for card in cards:
        result = verdict(card, sources) | {
            "sources": notes,
            "base_commit": config["repo"]["base_commit"],
        }
        (out_dir / f"{card['id']}.json").write_text(json.dumps(result, indent=1) + "\n")
        results.append(result)
    return results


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
