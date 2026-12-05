"""Propose feature cards with the `propose` agent, then validate them with deterministic code.

A card is kept only if every field is present, every touched symbol exists in the mined API,
and it is not an excluded idea or a duplicate; every rejection keeps its reason.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from factory import prompts, testrun
from factory.stages import mine as mine_stage

FIELDS = (
    "title",
    "kind",
    "subsystem",
    "behaviour_today",
    "new_behaviour",
    "demo_command",
    "target_mistake",
)
KINDS = {"new", "change"}


def messages(config: dict, adapter, mined: dict) -> list[dict]:
    seeds = "\n".join(
        f"- {s['subsystem']} | {s['feature']} | {s['mistake']}" for s in config.get("seeds", [])
    )
    template = prompts.path(adapter, "propose").read_text()
    prompt = template.format(
        package=adapter.PACKAGE,
        base_commit=config["repo"]["base_commit"],
        url=config["repo"]["url"],
        count=config["propose"]["count"],
        excluded="; ".join(config["propose"]["excluded"]),
        seeds=seeds or "(none)",
        api=mine_stage.render_for_prompt(
            mined["symbols"], mined["docs"], testrun.source_limit(adapter)
        ),
    )
    return [{"role": "user", "content": prompt}]


def parse_cards(text: str) -> list:
    """The JSON array in the reply, with or without a Markdown code fence around it."""
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    body = fenced[1] if fenced else text
    start, end = body.find("["), body.rfind("]")
    if start < 0 or end < start:
        raise ValueError("reply contains no JSON array")
    cards = json.loads(body[start : end + 1])
    if not isinstance(cards, list):
        raise ValueError("reply is not a JSON array")
    return cards


def _squash(text: str) -> str:
    """Lower-case with spaces, underscores and hyphens removed: "OptionGroup", "option_group"
    and "option group" all become "optiongroup"."""
    return re.sub(r"[\s_\-]+", "", text.lower())


def _normal(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def validate(cards: list, symbol_names: set[str], excluded: list[str]) -> tuple[list, list]:
    kept, rejected, seen = [], [], set()
    for raw in cards:
        reasons = []
        if not isinstance(raw, dict):
            rejected.append({"card": raw, "reasons": ["not an object"]})
            continue
        for field in FIELDS:
            if not isinstance(raw.get(field), str) or not raw[field].strip():
                reasons.append(f"missing {field}")
        if raw.get("kind") not in KINDS:
            reasons.append(f"kind must be one of {sorted(KINDS)}")
        touched = raw.get("touched_symbols")
        if not isinstance(touched, list) or not touched:
            reasons.append("missing touched_symbols")
        else:
            unknown = [s for s in touched if s not in symbol_names]
            if unknown:
                reasons.append(f"unknown symbols: {unknown}")
        text = _squash(" ".join(str(raw.get(f, "")) for f in ("title", "new_behaviour")))
        hit = [e for e in excluded if _squash(e) in text]
        if hit:
            reasons.append(f"excluded idea: {hit}")
        key = _normal(str(raw.get("title", "")))
        if key and key in seen:
            reasons.append("duplicate title")
        if reasons:
            rejected.append({"card": raw, "reasons": reasons})
            continue
        seen.add(key)
        kept.append({**{f: raw[f].strip() for f in FIELDS}, "touched_symbols": touched})
    for i, card in enumerate(kept, 1):
        card["id"] = f"card-{i:02d}"
    return kept, rejected


def propose(runner, config: dict, adapter, mined: dict) -> dict:
    msgs = messages(config, adapter, mined)
    result = runner.run("propose", msgs)
    try:
        raw = parse_cards(result.text)
    except (ValueError, json.JSONDecodeError) as exc:
        raw, parse_error = [], str(exc)
    else:
        parse_error = None
    names = {s["name"] for s in mined["symbols"]}
    cards, rejected = validate(raw, names, config["propose"]["excluded"])
    return {
        "cache_key": result.cache_key,
        "model": result.model,
        "parse_error": parse_error,
        "proposed": len(raw),
        "cards": cards,
        "rejected": rejected,
        "enough": len(cards) >= config["propose"]["min_cards"],
    }


def run(root: Path) -> int:
    from factory import environment
    from factory.agents.runner import AgentRunner

    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    mined_path = root / "reports" / "mine.json"
    if not mined_path.exists():
        raise FileNotFoundError("reports/mine.json is missing; run `factory mine` first")
    out = propose(AgentRunner(root, config), config, adapter, json.loads(mined_path.read_text()))
    (root / "reports" / "cards.json").write_text(json.dumps(out, indent=1) + "\n")
    print(
        f"PROPOSE: {len(out['cards'])} cards kept, {len(out['rejected'])} rejected "
        f"(need {config['propose']['min_cards']}); wrote reports/cards.json"
    )
    return 0 if out["enough"] else 1
