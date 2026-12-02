"""The factory's spend, read in one place (plan 8.12): reports/cost.jsonl (one row per paid call,
written by code) plus reports/manual_fixes.jsonl (spend no code logged, recorded with its reason).

Every row must carry `cost_usd` as a finite, non-negative number. Anything else (a negative or
NaN cost, a string, a missing field, a line that is not JSON) is an error, never skipped: a NaN
would make every budget comparison false and switch the budget off, and a negative row would hide
real spend (M8 review 2: 5). The runner's budget, the funnel page and the docs tests all read
spend through here.
"""

from __future__ import annotations

import json
import math
from pathlib import Path


class SpendError(ValueError):
    """A cost row that cannot be trusted; the budget cannot be enforced until it is fixed."""


def rows(path: Path) -> list[dict]:
    """The validated rows of one spend log ([] if it does not exist)."""
    if not path.exists():
        return []
    out = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SpendError(f"{path.name}:{n}: not JSON ({exc.msg})") from None
        cost = row.get("cost_usd") if isinstance(row, dict) else None
        if isinstance(cost, bool) or not isinstance(cost, int | float):
            raise SpendError(f"{path.name}:{n}: cost_usd must be a number, not {cost!r}")
        if not math.isfinite(cost) or cost < 0:
            raise SpendError(f"{path.name}:{n}: cost_usd must be finite and >= 0, not {cost!r}")
        out.append(row)
    return out


def logs(reports: Path) -> tuple[list[dict], list[dict]]:
    """(cost.jsonl rows, manual_fixes.jsonl rows), both validated."""
    return rows(reports / "cost.jsonl"), rows(reports / "manual_fixes.jsonl")


def total(reports: Path) -> float:
    """Everything paid so far: logged calls plus spend recorded with a manual fix."""
    calls, fixes = logs(reports)
    return sum(r["cost_usd"] for r in calls) + sum(r["cost_usd"] for r in fixes)
