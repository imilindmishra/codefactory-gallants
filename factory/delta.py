"""Fresh-run delta (PROMPT.md 6.3): what differs between two generation runs.

A run is a directory with tasks/, evidence/ and reports/ (as `factory generate --out D/tasks
--evidence-dir D/evidence --reports-dir D/reports` leaves it). Compared: the cards judged for
novelty, the funnel, the shipped packages (names and tree hashes), each shipped package's gate
results and level, and the rejection reasons. The report says plainly what is repeatable and what
is not.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

STATEMENT = (
    "Gates on shipped packages are designed to be repeatable: they are deterministic checks "
    "over fixed packages and images, and `make verify` re-runs them with no model; this report "
    "shows it only for packages both runs shipped with the same tree hash (same package, "
    "different gate results is called out below). LLM generations are not repeatable: the "
    "cards, specs, reference solutions and tests a model writes can differ from run to run, so "
    "a second generation can ship different tasks, or fewer."
)


def is_run(path: Path) -> bool:
    """A generation run leaves reports/funnel.json; anything else is not a run."""
    return (path / "reports" / "funnel.json").is_file()


def _json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def summary(run: Path) -> dict:
    from factory import reproduce

    # Content hashes as reproduce compares them: the runner line (`generated_by = "live"` vs
    # "replay") is not the package's content, so a live run and its replay match (M6 review 2).
    # A real `generate` writes output/tasks and output/evidence; scripted runs write them at the
    # run's top level.
    out = run / "output" if (run / "output" / "tasks").is_dir() else run
    shipped = reproduce.tree_hashes(out / "tasks")
    gates = {}
    for name in shipped:
        ev = out / "evidence" / name
        cert = _json(ev / "certificate.json", {})
        gates[name] = {
            "level": cert.get("level"),
            "gates": {
                f.stem: bool(_json(f, {}).get("pass")) for f in sorted(ev.glob("G[0-9].json"))
            },
        }
    cards = sorted(
        _json(f, {}).get("card", {}).get("title", f.stem)
        for f in (run / "reports" / "novelty").glob("*.json")
    )
    funnel = _json(run / "reports" / "funnel.json", {})
    reasons = Counter(
        f"{e.get('stage')}: {r}"[:160]
        for e in _json(run / "reports" / "rejections.json", [])
        for r in e.get("reasons", [])
    )
    return {
        "shipped": shipped,
        "gates": gates,
        "cards": cards,
        "funnel": {k: funnel.get(k) for k in ("passed", "rejected", "runner", "aborted")},
        "rejection_reasons": dict(reasons),
    }


def compare(a: dict, b: dict) -> dict:
    same_name = sorted(set(a["shipped"]) & set(b["shipped"]))
    return {
        "cards_only_in_a": sorted(set(a["cards"]) - set(b["cards"])),
        "cards_only_in_b": sorted(set(b["cards"]) - set(a["cards"])),
        "shipped_only_in_a": sorted(set(a["shipped"]) - set(b["shipped"])),
        "shipped_only_in_b": sorted(set(b["shipped"]) - set(a["shipped"])),
        "same_name_different_package": [n for n in same_name if a["shipped"][n] != b["shipped"][n]],
        "same_package_different_gates": [
            n
            for n in same_name
            if a["shipped"][n] == b["shipped"][n] and a["gates"][n] != b["gates"][n]
        ],
        "funnel_differs": a["funnel"]["passed"] != b["funnel"]["passed"]
        or a["funnel"]["rejected"] != b["funnel"]["rejected"],
        "rejection_reasons_only_in_a": sorted(
            set(a["rejection_reasons"]) - set(b["rejection_reasons"])
        ),
        "rejection_reasons_only_in_b": sorted(
            set(b["rejection_reasons"]) - set(a["rejection_reasons"])
        ),
    }


def report(run_a: Path, run_b: Path) -> tuple[dict, str]:
    a, b = summary(run_a), summary(run_b)
    delta = compare(a, b)
    identical = not any(v for v in delta.values())
    lines = [
        "# Fresh-run delta",
        "",
        f"Run A: `{run_a}` (runner {a['funnel'].get('runner')}); run B: `{run_b}` "
        f"(runner {b['funnel'].get('runner')}).",
        "",
        STATEMENT,
        "",
        "Verdict: "
        + ("the two runs are identical." if identical else "the two runs differ, as listed."),
        "",
        "| | Run A | Run B |",
        "| --- | --- | --- |",
        f"| cards judged | {len(a['cards'])} | {len(b['cards'])} |",
        f"| shipped | {', '.join(a['shipped']) or '-'} | {', '.join(b['shipped']) or '-'} |",
        f"| funnel passed | `{json.dumps(a['funnel']['passed'])}` "
        f"| `{json.dumps(b['funnel']['passed'])}` |",
        "",
        "## Differences",
        "",
    ]
    for key, value in delta.items():
        lines.append(f"- {key.replace('_', ' ')}: {value if value else 'none'}")
    # A package shipped by both runs with the same tree hash must have the same gate results:
    # anything else is a gate that is not repeatable, and is called out.
    if delta["same_package_different_gates"]:
        lines += ["", "**Not repeatable:** the same package got different gate results above."]
    return {"a": a, "b": b, "delta": delta, "identical": identical}, "\n".join(lines) + "\n"
