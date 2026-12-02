"""The generation ledger: every stage outcome per candidate, from which the funnel and the
rejection log are derived. Rejections are evidence, so the log keeps every one with its reason
(and gate report where there is one); entries are only ever appended.
"""

from __future__ import annotations

import json
from pathlib import Path

# Stage order for the funnel; a candidate counts at a stage once it has passed it.
STAGES = (
    "proposed",
    "valid_card",
    "novel",
    "spec",
    "solved",
    "tests",
    "packaged",
    "gates",
    "selected",
)


class Ledger:
    def __init__(self, reports: Path, runner: str = "live"):
        self.reports = reports
        self.runner = runner  # live, replay, fake or scripted: what produced this run
        self.events: list[dict] = []
        self.aborted: str | None = None

    def abort(self, reason: str) -> None:
        """The run stopped early (a budget stop, a cache miss in replay, ...). A later reason
        (say, the selection failing after a crash) is appended, never replacing the first."""
        self.aborted = f"{self.aborted}; {reason}" if self.aborted else reason

    def passed(self, card_id: str, stage: str, **detail) -> None:
        self._add(card_id, stage, True, [], detail)

    def rejected(self, card_id: str, stage: str, reasons: list[str], **detail) -> None:
        if not reasons:
            raise ValueError("a rejection needs at least one reason")
        self._add(card_id, stage, False, reasons, detail)

    def _add(self, card_id: str, stage: str, ok: bool, reasons: list[str], detail: dict):
        if stage not in STAGES:
            raise ValueError(f"unknown stage {stage!r}; one of {STAGES}")
        self.events.append(
            {
                "card_id": card_id,
                "stage": stage,
                "ok": ok,
                "reasons": reasons,
                "runner": self.runner,
                **detail,
            }
        )

    def funnel(self) -> dict:
        """Distinct candidates that passed, and that were rejected, at each stage."""
        passed = {stage: set() for stage in STAGES}
        rejected = {stage: set() for stage in STAGES}
        for event in self.events:
            (passed if event["ok"] else rejected)[event["stage"]].add(event["card_id"])
        # One repair round = one re-packaging of a candidate after a repair.
        repaired = len(
            {
                (e["card_id"], e["repair_round"])
                for e in self.events
                if e["stage"] == "packaged" and e.get("repair_round")
            }
        )
        return {
            "runner": self.runner,
            "aborted": self.aborted,
            "passed": {s: len(c) for s, c in passed.items()},
            "rejected": {s: len(c) for s, c in rejected.items()},
            "repair_rounds": repaired,
        }

    def rejections(self) -> list[dict]:
        return [e for e in self.events if not e["ok"]]

    def write(self) -> None:
        """Append this run's rejections to the log and rewrite the funnel for this run."""
        self.reports.mkdir(parents=True, exist_ok=True)
        log = self.reports / "rejections.json"
        old = json.loads(log.read_text()) if log.exists() else []
        log.write_text(json.dumps(old + self.rejections(), indent=1, sort_keys=True) + "\n")
        (self.reports / "funnel.json").write_text(
            json.dumps(self.funnel(), indent=1, sort_keys=True) + "\n"
        )
