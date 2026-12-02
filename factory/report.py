"""Report stage (PROMPT.md 4): a quality card per shipped task (<evidence>/<task>/card.html) and a
funnel page (<reports>/funnel.html), generated only from the JSON the gates and the ledger wrote.
Nothing here judges: a missing or stale gate file shows as such, never as a pass.
"""

from __future__ import annotations

import json
import re
import tomllib
from html import escape
from pathlib import Path

from factory.stages import spec

STYLE = """body{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;
color:#1b1b1b}table{border-collapse:collapse;margin:.5rem 0 1.5rem}td,th{border:1px solid #ccc;
padding:.25rem .6rem;text-align:left;vertical-align:top}th{background:#f3f3f3}.pass{color:#11632a}
.fail{color:#a11}.muted{color:#666}code{font-size:90%}"""


def _json(path: Path, default=None):
    return json.loads(path.read_text()) if path.is_file() else default


def _md(text: str) -> str:
    """Escaped text with `code` spans rendered."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", escape(text))


def _page(title: str, body: str) -> str:
    return (
        f"<!doctype html><html lang=en><meta charset=utf-8><title>{escape(title)}</title>"
        f"<style>{STYLE}</style><body><h1>{_md(title)}</h1>{body}</body></html>\n"
    )


def _verdict(passed: bool | None, stale: bool = False) -> str:
    if passed is None:
        return '<span class="muted">not run</span>'
    if stale:
        return '<span class="fail">stale</span>'
    return '<span class="pass">pass</span>' if passed else '<span class="fail">FAIL</span>'


def _table(head: list[str], rows: list[list[str]]) -> str:
    th = "".join(f"<th>{h}</th>" for h in head)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{th}</tr>{trs}</table>"


def standing(task: Path, evidence: Path) -> dict:
    """What the evidence says about this package today (8.6): every gate's freshness recomputed as
    certify does it, the level that fresh evidence earns now, and whether the certificate on
    disk is fresh and agrees. A package changed after certification never shows as shipping."""
    from factory.evidence import provenance
    from factory.gates import levels

    gates = levels.gate_results(task, evidence)
    now = levels.level({g: r["pass"] for g, r in gates.items()})
    cert = _json(evidence / "certificate.json", {})
    cert_fresh = bool(cert) and provenance.fresh(
        cert.get("provenance") or {}, provenance.tree_sha256(task), evidence
    )
    level_now = f"L{now}" if now is not None else None
    agrees = cert_fresh and cert.get("level") == level_now
    ships = agrees and bool(cert.get("ships")) and now is not None and now >= levels.SHIP_LEVEL
    return {"gates": gates, "level_now": level_now, "cert": cert, "cert_fresh": cert_fresh,
            "agrees": agrees, "ships": ships}  # fmt: skip


def _level_cell(st: dict) -> str:
    cert = st["cert"]
    if not cert:
        return '<span class="fail">no certificate: does not ship</span>'
    if not st["cert_fresh"]:
        return (
            f'<span class="fail">stale: does not ship</span> (the certificate says '
            f"{escape(str(cert.get('level')))} for a package or factory that has changed)"
        )
    if not st["agrees"]:
        return (
            f'<span class="fail">does not ship</span>: the certificate says '
            f"{escape(str(cert.get('level')))}, fresh evidence now earns "
            f"{escape(str(st['level_now']))}; rerun certify"
        )
    if st["ships"]:
        return f"{escape(str(cert.get('level')))} (ships)"
    return f'{escape(str(cert.get("level")))} <span class="fail">(does not ship)</span>'


def card(task: Path, evidence: Path) -> str:
    """One task's quality card from its package and its evidence dir."""
    meta = tomllib.loads((task / "task.toml").read_text()).get("metadata", {})
    instruction = (task / "instruction.md").read_text()
    title = instruction.splitlines()[0].lstrip("# ").strip() if instruction else task.name
    st = standing(task, evidence)
    cert = st["cert"]
    f2p = _json(task / "tests" / "fail_to_pass.json", [])
    p2p = _json(task / "tests" / "pass_to_pass.json", [])
    facts = [
        ["Task", f"<code>{escape(task.name)}</code>"],
        ["Level", _level_cell(st)],
        ["Subsystem", escape(str(meta.get("subsystem", "")))],
        ["Target mistake", escape(str(meta.get("target_mistake", "")))],
        ["Made by", escape(str(meta.get("generated_by", "")))],
        ["Base commit", f"<code>{escape(str(meta.get('base_commit', '')))}</code>"],
        ["Tests", f"{len(f2p)} fail-to-pass, {len(p2p)} pass-to-pass"],
        ["Factory commit",
         f"<code>{escape(str((cert.get('provenance') or {}).get('factory_commit', '')))}</code>"],
    ]  # fmt: skip
    reqs = [[escape(r["id"]), escape(r["tag"]), _md(r["text"])]
            for r in spec.parse_requirements(instruction)]  # fmt: skip
    gates = []
    for n in range(1, 13):
        name = f"G{n}"
        g = st["gates"].get(name)
        note = ("badge" if name == "G11" else "advisory") if name in ("G11", "G12") else ""
        # Failing checks only from a fresh gate file: a stale one describes another package.
        failing = []
        if g is not None and not g["stale"]:
            data = _json(evidence / f"{name}.json", {})
            failing = [c for c, v in (data.get("checks") or {}).items() if not v.get("pass")]
        gates.append([
            name,
            _verdict(None if g is None else g["pass"], bool(g and g["stale"])),
            escape(", ".join(failing)) or '<span class="muted">-</span>',
            note,
        ])  # fmt: skip
    body = _table(["", ""], facts) + "<h2>Requirements</h2>" + _table(["Id", "Tag", "Text"], reqs)
    body += "<h2>Gates (freshness checked now)</h2>"
    body += _table(["Gate", "Result", "Failing checks", ""], gates)
    body += _mutation(evidence) + _independent(evidence)
    return _page(title, body)


def _mutation(evidence: Path) -> str:
    g7 = _json(evidence / "G7.json")
    if not g7:
        return ""
    scores = g7.get("scores") or {}
    detail = (g7.get("checks", {}).get("triaged_kill_rate_at_least_90_percent") or {}).get(
        "detail"
    ) or {}
    out = (
        f"<h2>Mutation (G7)</h2><p>raw {scores.get('raw')}, triaged {scores.get('triaged')}: "
        f"{detail.get('killed')} of {detail.get('total')} killed, "
        f"{detail.get('equivalent')} equivalent.</p>"
    )
    survivors = detail.get("survivors") or []
    if survivors:
        out += _table(
            ["Survivor", "Family", "Diff"],
            [[escape(s["id"]), escape(s["family"]), f"<pre>{escape(s.get('diff', ''))}</pre>"]
             for s in survivors],
        )  # fmt: skip
    return out


def _independent(evidence: Path) -> str:
    g8 = _json(evidence / "G8_attempts.json")
    if not g8:
        return ""
    rewards = [a.get("reward") for a in g8.get("attempts", [])]
    cls = (g8.get("classification") or {}).get("class")
    runner = (g8.get("provenance") or {}).get("runner", "")
    return (
        f"<h2>Independent solver (G8)</h2><p>agent C rewards {escape(str(rewards))}"
        + (f", failure class <code>{escape(cls)}</code>" if cls else "")
        + (f" ({escape(runner)})" if runner else "")
        + ".</p>"
    )


def funnel_page(reports: Path, cost_file: Path | None = None) -> str:
    funnel = _json(reports / "funnel.json", {})
    passed, rejected = funnel.get("passed", {}), funnel.get("rejected", {})
    from factory.evidence.ledger import STAGES

    order = [s for s in STAGES if s in passed] + [s for s in passed if s not in STAGES]
    rows = [[escape(s), str(passed.get(s, 0)), str(rejected.get(s, 0))] for s in order]
    body = _table(["Stage", "Passed", "Rejected"], rows)
    body += (
        f"<p>Runner: {escape(str(funnel.get('runner')))}. "
        f"Repair rounds: {funnel.get('repair_rounds', 0)}."
        + (f' <span class="fail">Aborted: {escape(funnel["aborted"])}</span>'
           if funnel.get("aborted") else "")
        + "</p>"
    )  # fmt: skip
    cost = cost_file or reports / "cost.jsonl"
    if cost.is_file():
        lines = [json.loads(line) for line in cost.read_text().splitlines() if line.strip()]
        spent = sum(c["cost_usd"] for c in lines)
        body += f"<p>Spent by the factory so far (all runs): ${spent:.2f}, {len(lines)} calls.</p>"
    by_stage: dict[str, list[str]] = {}
    for r in _json(reports / "rejections.json", []):
        by_stage.setdefault(r["stage"], []).append(
            f"<code>{escape(str(r.get('card_id')))}</code>: {escape('; '.join(r['reasons']))[:400]}"
        )
    if by_stage:
        body += "<h2>Rejections</h2>" + _table(
            ["Stage", "Candidates and reasons"],
            [[escape(s), "<br>".join(v)] for s, v in by_stage.items()],
        )
    return _page("Generation funnel", body)


def write(tasks_dir: Path, evidence_root: Path, reports: Path, cost_file: Path) -> list[Path]:
    """card.html for every package in tasks_dir and funnel.html in reports; returns the paths.
    cost_file: the factory's one cost log (root/reports/cost.jsonl), whatever the reports dir."""
    written = []
    for task in sorted(p for p in tasks_dir.glob("*") if (p / "task.toml").is_file()):
        ev = evidence_root / task.name
        ev.mkdir(parents=True, exist_ok=True)
        (ev / "card.html").write_text(card(task, ev))
        written.append(ev / "card.html")
    if (reports / "funnel.json").is_file():
        (reports / "funnel.html").write_text(funnel_page(reports, cost_file))
        written.append(reports / "funnel.html")
    return written
