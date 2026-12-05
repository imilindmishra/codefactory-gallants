import json
import re
import sys
from pathlib import Path

from factory.evidence import spend
from factory.evidence.ledger import STAGES

ROOT = Path(__file__).resolve().parent.parent
HEADING = "## Results"


def _read(path: Path):
    return json.loads(path.read_text())


def _table(header: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return lines + ["| " + " | ".join(str(c).replace("|", "\\|") for c in r) + " |" for r in rows]


def _prose(text: str) -> str:
    parts = re.split(r"(`[^`]*`)", text)
    return "".join(p if p.startswith("`") else re.sub(r"([\\_*])", r"\\\1", p) for p in parts)


def _touched(refs: list[str]) -> str:
    units: dict[str, dict[str, None]] = {}
    for ref in refs:
        path, _, name = ref.partition("::")
        units.setdefault(Path(path).name, {})[name.split(".")[0]] = None
    return "; ".join(f"`{f}`: " + ", ".join(f"`{n}`" for n in names) for f, names in units.items())


def tables(root: Path) -> list[list[str]]:
    selection = _read(root / "reports" / "selection.json")
    tasks = selection["selected"]
    cards = {c["name"]: c for c in selection["candidates"]}
    results, variation = [], []
    for task in tasks:
        evidence = root / "output" / "evidence" / task
        tests = _read(root / "output" / "tasks" / task / "tests" / "fail_to_pass.json")
        g7 = _read(evidence / "G7.json")["checks"]
        killed = g7["triaged_kill_rate_meets_threshold"]["detail"]["killed"]
        mutants = g7["mutants_generated"]["detail"]
        counted = mutants["total"] - mutants["equivalent"]
        g8 = _read(evidence / "G8.json")
        tries = len(g8["checks"]["independent_solver_scores_one"]["detail"]["rewards"])
        mistake = re.split(r"(?<=\.)\s+(?=[A-Z])", cards[task]["target_mistake"], maxsplit=1)[0]
        results.append(
            [
                f"[{task}](output/tasks/{task}/instruction.md)",
                _prose(mistake),
                len(tests),
                f"{killed / counted:.0%} ({killed}/{counted})",
                f"pass on attempt {tries}" if g8["pass"] else f"fail after {tries} attempts",
                _read(evidence / "certificate.json")["level"],
            ]
        )
        others = [o for o in tasks if o != task]
        cross = selection["cross_matrix"][task]
        variation.append(
            [
                task,
                f"`{cards[task]['subsystem']}`",
                _touched(selection["touched_functions"][task]),
                min(selection["jaccard_distance"][task][o] for o in others),
                f"{cross[task]}; " + ", ".join(str(cross[o]) for o in others),
            ]
        )
    funnel = _read(root / "reports" / "funnel.json")["passed"]
    total = spend.total(root / "reports")
    run = [
        ["Funnel", " → ".join(f"{funnel[s]} {s.replace('_', ' ')}" for s in STAGES if s in funnel)],
        ["Yield", f"{len(tasks)} shipped of {funnel['proposed']} proposed "
                  f"({len(tasks) / funnel['proposed']:.1%})"],
        ["Model spend, all runs so far",
         f"${total:.2f} (`reports/cost.jsonl` and `reports/manual_fixes.jsonl`)"],
        ["Cost per shipped task", f"${total / len(tasks):.2f}"],
    ]  # fmt: skip
    return [
        _table(
            ["Task", "Target mistake", "Feature tests", "Mutation score (G7)",
             "G8 (independent solver)", "Level"],
            results,
        ),
        _table(["Generation", "From the evidence"], run),
        _table(
            ["Task", "Subsystem", "Code its patch touches", "Nearest other task (Jaccard distance)",
             "Cross matrix: own tests; the others'"],
            variation,
        ),
    ]  # fmt: skip


def section(text: str) -> str:
    return text.split(HEADING, 1)[1].split("\n## ", 1)[0]


def blocks(text: str) -> list[list[str]]:
    found, current = [], []
    for line in text.split("\n"):
        if line.startswith("|"):
            current.append(line)
        elif current:
            found.append(current)
            current = []
    return found + [current] if current else found


def main() -> None:
    path = ROOT / "README.md"
    head, _, rest = path.read_text().partition(HEADING)
    old, sep, tail = rest.partition("\n## ")
    current, fresh = blocks(old), tables(ROOT)
    if len(current) != len(fresh):
        sys.exit(f"README.md {HEADING} has {len(current)} tables, expected {len(fresh)}")
    new = old
    for a, b in zip(current, fresh, strict=True):
        new = new.replace("\n".join(a), "\n".join(b), 1)
    path.write_text(head + HEADING + new + sep + tail)


if __name__ == "__main__":
    main()
