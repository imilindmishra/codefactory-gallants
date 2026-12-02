"""Run a task through Harbor and record, per listed test, what happened and why.

Each listed test (fail_to_pass and pass_to_pass) gets one record:
  outcome: passed | failed | error | skipped | xfailed | missing | collection_error
  kind (for failed): assertion | missing_symbol | exception
  type: the exception name when there is one; message: the first line JUnit gave.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from factory import harbor, reward
from factory.evidence import provenance

# An exception the test raised because something it imports or calls does not exist yet.
MISSING_SYMBOL = {"ImportError", "ModuleNotFoundError", "AttributeError", "NameError"}
_EXC = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning|Failed))\b:?")


def classify_case(case: ET.Element) -> dict:
    """One JUnit testcase element -> outcome record."""
    kids = {child.tag: child for child in case if child.tag != "system-out"}
    if "failure" in kids:
        message = (kids["failure"].get("message") or "").strip()
        first = message.splitlines()[0] if message else ""
        match = _EXC.match(first)
        # Runners that keep the exception name out of the message (vitest) give it as `type`.
        exc = match[1].rsplit(".", 1)[-1] if match else kids["failure"].get("type")
        if exc is None and first.startswith("assert"):
            exc = "AssertionError"
        if exc == "AssertionError":
            kind = "assertion"
        elif exc in MISSING_SYMBOL:
            kind = "missing_symbol"
        else:
            kind = "exception"
        return {"outcome": "failed", "kind": kind, "type": exc, "message": first[:300]}
    if "error" in kids:
        message = (kids["error"].get("message") or "").strip()
        phase = (
            "setup"
            if message.startswith("failed on setup")
            else ("teardown" if message.startswith("failed on teardown") else "other")
        )
        return {"outcome": "error", "kind": phase, "message": message.splitlines()[0][:300]}
    if "skipped" in kids:
        outcome = "xfailed" if kids["skipped"].get("type") == "pytest.xfail" else "skipped"
        return {"outcome": outcome, "message": (kids["skipped"].get("message") or "")[:300]}
    return {"outcome": "passed"}


# How a feature test may fail under nop and still count as "failing because the feature is
# missing": the new symbol is absent, an assertion about the new behaviour fails, or the call is
# rejected (TypeError, e.g. an unexpected keyword argument). Anything else (another exception, a
# setup error, a skip) means the test is broken, not that the feature is missing.
ACCEPTED_NOP_FAILURES = {"missing_symbol", "assertion", "exception:TypeError"}


def failure_label(record: dict) -> str:
    if record.get("kind") == "exception":
        return f"exception:{record.get('type')}"
    return str(record.get("kind"))


def classify(junit_xml: str, nodeids: list[str]) -> tuple[dict[str, dict], list[str]]:
    """Records for every listed node ID, and the modules that failed to collect."""
    by_key: dict[tuple[str, str], dict] = {}
    broken_modules = []
    for case in ET.fromstring(junit_xml).iter("testcase"):
        if case.get("classname") == "" and any(
            (child.get("message") or "") == "collection failure" for child in case
        ):
            broken_modules.append(case.get("name", ""))
            continue
        key = (case.get("classname", ""), case.get("name", ""))
        # Reported twice (vitest: the run and its type check): the first non-pass stands.
        if by_key.get(key, {"outcome": "passed"})["outcome"] == "passed":
            by_key[key] = classify_case(case)
    records = {}
    for nodeid in nodeids:
        key = reward.junit_key(nodeid)
        module = nodeid.split("::", 1)[0].removesuffix(".py").replace("/", ".")
        if key in by_key:
            records[nodeid] = by_key[key]
        elif module in broken_modules:
            records[nodeid] = {"outcome": "collection_error"}
        else:
            records[nodeid] = {"outcome": "missing"}
    return records, sorted(broken_modules)


def _counts(records: dict[str, dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in records.values():
        label = r["outcome"] + (f":{r['kind']}" if "kind" in r else "")
        counts[label] = counts.get(label, 0) + 1
    return dict(sorted(counts.items()))


def _reported_ids_sha256(junit_xml: str) -> str:
    """Fingerprint of every test the run reported (listed or not), to compare runs."""
    ids = sorted(
        f"{c.get('classname')}::{c.get('name')}" for c in ET.fromstring(junit_xml).iter("testcase")
    )
    return hashlib.sha256("\n".join(ids).encode()).hexdigest()


def summarise(trial: dict, task_dir: Path, agent: str, label: str) -> dict:
    """Evidence for one finished trial: Harbor's reward plus every listed test's record."""
    f2p = json.loads((task_dir / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((task_dir / "tests" / "pass_to_pass.json").read_text())
    junit = Path(trial["dir"]) / "verifier" / "junit.xml" if trial.get("dir") else None
    evidence: dict = {
        "task": task_dir.name,
        "agent": agent,
        "label": label,
        "reward": trial["reward"],
        "exception": trial["exception"],
        "harbor_exit_code": trial.get("exit_code"),
        "junit_found": bool(junit and junit.exists()),
    }
    if not evidence["junit_found"]:
        return evidence
    text = junit.read_text()
    f2p_records, broken = classify(text, f2p)
    p2p_records, _ = classify(text, p2p)
    evidence |= {
        "collection_errors": broken,
        "fail_to_pass": f2p_records,
        "fail_to_pass_counts": _counts(f2p_records),
        # Regressions are thousands of passes; keep counts and every non-pass in full.
        "pass_to_pass_counts": _counts(p2p_records),
        "pass_to_pass_not_passed": {
            n: r for n, r in p2p_records.items() if r["outcome"] != "passed"
        },
        "reward_recomputed": reward.reward(reward.passed_keys(text), f2p, p2p),
        "reported_ids_sha256": _reported_ids_sha256(text),
    }
    evidence["reward_consistent"] = evidence["reward_recomputed"] == trial["reward"]
    return evidence


def run_and_record(
    task_dir: Path, agent: str, evidence_path: Path, label: str, prov: dict | None = None
) -> dict:
    """Run the guide's Harbor command for agent, then write the evidence JSON."""
    with tempfile.TemporaryDirectory() as tmp:
        trial = harbor.run_trial(task_dir, agent, Path(tmp) / "jobs")
        evidence = summarise(trial, task_dir, agent, label)
    evidence["provenance"] = prov if prov is not None else provenance.provenance(task_dir)
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text(json.dumps(evidence, indent=1, sort_keys=True) + "\n")
    return evidence
