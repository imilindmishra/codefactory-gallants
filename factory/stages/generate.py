"""`factory generate`: cards -> novelty -> spec -> solver A -> test writer B -> package ->
gates G1-G3, with up to two repair rounds; every outcome goes into the ledger.

Agents are reached through one runner (AgentRunner, FakeAgentRunner or ScriptedRunner).
"""

from __future__ import annotations

import dataclasses
import json
import re
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from factory import environment, packager
from factory.agents.runner import AgentTimeout
from factory.evidence.ledger import STAGES, Ledger
from factory.gates import core as gates_core
from factory.gates import levels, semantic
from factory.stages import (
    harden,
    mine,
    novelty,
    propose,
    repair,
    select,
    solve,
    spec,
    testgen,
    wrong,
)

SUPERSEDED_REASON = (
    "asserts behaviour that a CHANGED requirement replaces (fails with the reference patch)"
)


def _selection(config, files, out_dir, shipped, evidence_dir, k, cells=None) -> dict:
    """The selector over every package shipped so far (PROMPT.md 4 select stage). It sees the
    source files only, as `verify` does, so both select over the same base."""
    adapter = environment.load_adapter(config)
    source_dir = adapter.SOURCE_DIR.rstrip("/") + "/"
    return select.run(
        [out_dir / t for t in shipped],
        {p: text for p, text in files.items() if p.startswith(source_dir)},
        evidence_dir,
        k=k,
        min_distance=config.get("select", {}).get("min_jaccard_distance", 0.5),
        cells=cells,
        adapter=adapter,
    )


def _keep_selected(selection, shipped, card_of, out_dir, reports_dir, ledger) -> list[str]:
    """Record the final selection, put every outcome in the ledger, and remove every package
    that was not selected: only selected tasks ship (M5 review 1)."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "selection.json").write_text(json.dumps(selection, indent=1) + "\n")
    for name in shipped:
        if name in selection["selected"]:
            ledger.passed(card_of[name], "selected", task=name)
        else:
            reasons = selection["rejected"].get(name, ["not selected"])
            ledger.rejected(card_of[name], "selected", reasons)
            shutil.rmtree(out_dir / name, ignore_errors=True)
    return [n for n in shipped if n in selection["selected"]]


def _write_cache_used(root: Path, runner, reports_dir: Path) -> None:
    """The LLM cache entries this run read or wrote, with their SHA-256, so a reproduction can
    check it replays exactly these and that each one is committed (M4 review 5)."""
    import hashlib

    used = getattr(runner, "used", None)
    if used is None:  # fake and scripted runners use no cache
        return
    entries = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(set(used))
        if p.exists()
    }
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "cache_used.json").write_text(json.dumps(entries, indent=1) + "\n")


def slug(title: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48].strip("-") or "task"
    name, n = base, 2
    while name in taken:
        name, n = f"{base}-{n}", n + 1
    taken.add(name)
    return name


def _failed_checks(results: list[dict]) -> list[str]:
    return [
        f"{r['gate']} {name}" for r in results for name, c in r["checks"].items() if not c["pass"]
    ]


MAX_HARDEN_ROUNDS = 2
STUB_CHECK = "every_new_test_function_fails_a_stub"


def _g6_test_report(g6: dict, evidence: Path) -> dict:
    """G6's failed checks for test repair, with each requirement's wrong-patch problems: test
    ids and outcomes only, never a patch (the wrong patches are edits of the reference)."""
    record = json.loads((evidence / "wrong" / "wrong.json").read_text())
    problems = {
        rid: [p[:600] for p in r.get("problems", [])]
        for rid, r in record.get("results", {}).items()
        if not r.get("ok")
    }
    failed = {n: c for n, c in g6["checks"].items() if not c["pass"]}
    failed["wrong_patch_problems_by_requirement"] = {"pass": False, "detail": problems}
    return {"gate": "G6", "pass": False, "checks": failed}


def generation_paths(adapter) -> list[str]:
    """The repo paths every stage of a run sees (source, tests, test config, docs). verify
    rebuilds wrong patches over exactly these, or a reference that also edits docs fails (7.11)."""
    return [adapter.SOURCE_DIR, adapter.TESTS_DIR, adapter.TEST_CONFIG, *adapter.DOC_PATHS]


LOWER = ["G1", "G2", "G3"]


def _stale_for(stale: list[str], gates: list[str]) -> list[str]:
    """The stale evidence files that belong to these gates (G2.json, G2_alone.json, ...)."""
    return [s for s in stale if any(s == f"{g}.json" or s.startswith(f"{g}_") for g in gates)]


def _g8_step(
    root, runner, config, adapter, card, state, task_spec, task, out_dir, evidence_dir, files,
    known, image, regressions, tar, test_config, ledger, cert,
):  # fmt: skip
    """G8 (L5) on a task that already ships at L4: agent C from the instruction alone. An
    ambiguous spec is rewritten and an over-strict test repaired (test repair, never the
    reference), then the package is rebuilt and G1-G8 run once more. If the repaired task no
    longer ships, the original package is restored and re-proven: reaching for L5 never loses an
    L4 task. A solver error keeps the task at L4 with its G8 failure recorded."""
    from factory.gates import independent

    cid, workdir = card["id"], config["environment"]["workdir"]
    source = {p: t for p, t in files.items() if p.startswith(adapter.SOURCE_DIR.rstrip("/") + "/")}
    kind = getattr(runner, "kind", "live")

    def run_g8(pkg):
        grade, make_patch = independent.tools(pkg, adapter, workdir, image)
        result = independent.run(runner, adapter, pkg, source, image, workdir, grade, make_patch)
        independent.write(pkg, evidence_dir / pkg.name, result, kind)
        return result

    result = run_g8(task)
    cls = (result.get("classification") or {}).get("class")
    if result["passed"] or cls not in independent.REPAIRABLE:
        return task, levels.certify(task, evidence_dir / task.name), task_spec
    if cls == "ambiguous_spec":
        fixed = independent.spec_repair(runner, state["instruction"], result)
        if not fixed["ok"]:
            ledger.passed(cid, "packaged", g8_repair=cls, g8_repair_problems=fixed["problems"])
            return task, cert, task_spec
        new_spec = dataclasses.replace(task_spec, instruction=fixed["instruction"])
    else:  # over_strict_test: test repair (testgen_b, base files only)
        fixed = repair.repair(
            runner, config, adapter, state, [independent.as_gate_failure(result)], round_no=1,
            card=card, base_files=files, known=known, image=image, stable=regressions,
        )  # fmt: skip
        if not fixed["ok"]:
            ledger.passed(cid, "packaged", g8_repair=cls, g8_repair_problems=fixed["problems"])
            return task, cert, task_spec
        new_spec = dataclasses.replace(
            task_spec,
            feature_tests=fixed["state"]["tests"],
            fail_to_pass=fixed["fail_to_pass"],
            pass_to_pass=regressions + fixed["pass_to_pass"],
        )
    pack = dict(config=config, adapter=adapter, pristine_tests_tar=tar, test_config=test_config)
    repaired = packager.package(new_spec, out_dir, **pack)
    ledger.passed(cid, "packaged", g8_repair=cls)
    gates_core.validate(root, repaired, LOWER + ["G4", "G5", "G6", "G7"], evidence_dir)
    run_g8(repaired)
    new_cert = levels.certify(repaired, evidence_dir / repaired.name)
    if new_cert["ships"]:
        return repaired, new_cert, new_spec
    # The repair broke the task: restore and re-prove the original L4 package.
    original = packager.package(task_spec, out_dir, **pack)
    gates_core.validate(root, original, LOWER + ["G4", "G5", "G6", "G7"], evidence_dir)
    ledger.passed(cid, "packaged", g8_repair=cls, g8_repair_reverted=True)
    return original, levels.certify(original, evidence_dir / original.name), task_spec


def _level(cert: dict) -> int:
    return int(cert["level"][1:]) if cert["level"] else -1


def _g9_step(
    root, runner, config, adapter, card, task_spec, task, out_dir, evidence_dir, files, image,
    tar, test_config, ledger, cert,
):  # fmt: skip
    from factory.gates import ablation, independent

    cid, workdir = card["id"], config["environment"]["workdir"]
    source = {p: t for p, t in files.items() if p.startswith(adapter.SOURCE_DIR.rstrip("/") + "/")}
    kind = getattr(runner, "kind", "live")
    evidence = evidence_dir / task.name

    def run_g9(pkg):
        grade, make_patch = independent.tools(pkg, adapter, workdir, image)
        result = ablation.run(runner, adapter, pkg, source, grade, make_patch)
        return result, ablation.write(pkg, evidence, result, kind)

    result, gate = run_g9(task)
    cert = levels.certify(task, evidence)
    if gate["checks"]["each_requirement_is_needed"]["pass"]:
        return task, cert
    fixed = ablation.spec_repair(runner, task_spec.instruction, result)
    if not fixed["ok"]:
        ledger.passed(cid, "packaged", g9_repair_problems=fixed["problems"])
        return task, cert
    pack = dict(config=config, adapter=adapter, pristine_tests_tar=tar, test_config=test_config)
    with tempfile.TemporaryDirectory() as tmp:
        kept = shutil.copytree(evidence, Path(tmp) / "evidence")
        new_spec = dataclasses.replace(task_spec, instruction=fixed["instruction"])
        repaired = packager.package(new_spec, out_dir, **pack)
        ledger.passed(cid, "packaged", g9_repair=True)
        gates_core.validate(root, repaired, LOWER + ["G4", "G5", "G6", "G7"], evidence_dir)
        grade, make_patch = independent.tools(repaired, adapter, workdir, image)
        g8 = independent.run(runner, adapter, repaired, source, image, workdir, grade, make_patch)
        independent.write(repaired, evidence, g8, kind)
        if _level(levels.certify(repaired, evidence)) >= _level(cert):
            _, new_gate = run_g9(repaired)
            if new_gate["independence"]["needed"] > gate["independence"]["needed"]:
                return repaired, levels.certify(repaired, evidence)
        original = packager.package(task_spec, out_dir, **pack)
        shutil.rmtree(evidence)
        shutil.copytree(kept, evidence)
    ledger.passed(cid, "packaged", g9_repair_reverted=True)
    return original, cert


def _upper_levels(
    root,
    runner,
    config,
    adapter,
    card,
    state,
    task_spec,
    task,
    out_dir,
    evidence_dir,
    files,
    known,
    image,
    regressions,
    tar,
    test_config,
    ledger,
    g9_repair=True,
) -> bool:
    """After G1-G3: wrong implementations, G4-G7, the G7 hardening loop (new tests from agent B,
    then G1-G3, wrong implementations and G4-G7 again), then the level. Ships only at
    SHIP_LEVEL or higher."""
    cid = card["id"]
    evidence = evidence_dir / task.name
    # Semantic mutants and their triage (7.5b): made once, against the reference, which
    # hardening never changes; every G7 run below includes them.
    if getattr(adapter, "SEMANTIC_MUTANTS", True):
        semantic.make(runner, adapter, task, files, evidence / "semantic")
    for hardening_round in range(MAX_HARDEN_ROUNDS + 1):
        # Every round: hardening adds tests, so wrong patches graded against the old tests may
        # no longer hold (M4 review 4); they are made and graded again for this package.
        wrong.make(runner, config, adapter, task, files, image, regressions, evidence / "wrong")
        upper, _ = gates_core.validate(root, task, ["G4", "G5", "G6", "G7"], evidence_dir)
        g7 = next(r for r in upper if r["gate"] == "G7")
        g6 = next(r for r in upper if r["gate"] == "G6")
        # G6 failing means the tests couple requirements or miss a wrong implementation: test
        # repair can fix that (first live five-task runs: most rejections were G6).
        others_pass = all(r["pass"] for r in upper if r["gate"] not in ("G6", "G7"))
        mutants = json.loads((evidence / "G7_mutants.json").read_text())["mutants"]
        survivors = [m for m in mutants if not m["killed"] and not m["equivalent"]]
        weak = not g7["checks"].get(STUB_CHECK, {"pass": True})["pass"]
        coupled = not g6["pass"]
        last = hardening_round == MAX_HARDEN_ROUNDS
        if (g7["pass"] and not coupled) or not (survivors or weak or coupled):
            break
        if not others_pass or last:
            break
        # Keep this round's evidence: the rerun below overwrites G7 and the wrong patches.
        kept = evidence / "hardening" / f"round-{hardening_round + 1}"
        kept.mkdir(parents=True, exist_ok=True)
        for name in ("G7.json", "G7_mutants.json", "wrong/wrong.json"):
            if (evidence / name).exists():
                shutil.copy(evidence / name, kept / Path(name).name)
        if weak and g7["checks"][STUB_CHECK]["detail"] == {"no_stub_mutants": True}:
            # No stub mutant of the reference exists, so no test rewrite can meet the check:
            # reject with that reason rather than spend a repair on it (M4 review 6, susp. 2).
            ledger.rejected(
                cid, "gates", ["the reference has no stub mutant; the stub check cannot be met"],
                gate_report=upper,
            )  # fmt: skip
            break
        if weak or coupled:
            # Test functions no stub fails, or tests that couple requirements or miss a wrong
            # implementation: adding tests cannot fix them, rewriting can (test repair, which
            # never sees the reference source: only the stub check and G6's test outcomes go,
            # never the kill-rate check, whose survivors carry reference lines; 7.9).
            report = []
            if weak:
                report.append(
                    {"gate": "G7", "pass": False, "checks": {STUB_CHECK: g7["checks"][STUB_CHECK]}}
                )
            if coupled:
                report.append(_g6_test_report(g6, evidence))
            fixed = repair.repair(
                runner,
                config,
                adapter,
                state,
                report,
                round_no=1,
                card=card,
                base_files=files,
                known=known,
                image=image,
                stable=regressions,
            )
            if not fixed["ok"]:
                ledger.rejected(
                    cid, "gates", ["weak test repair failed"] + fixed["problems"], gate_report=upper
                )
                break
            state = fixed["state"]
            hardened = {
                "tests": state["tests"],
                "fail_to_pass": fixed["fail_to_pass"],
                "pass_to_pass": fixed["pass_to_pass"],
            }
        else:
            hardened = harden.harden(
                runner,
                config,
                adapter,
                state,
                survivors,
                card=card,
                base_files=files,
                known=known,
                image=image,
            )
            if not hardened["ok"]:
                ledger.rejected(
                    cid, "gates", ["hardening failed"] + hardened["problems"], gate_report=upper
                )
                break
        state["tests"] = hardened["tests"]
        task_spec = dataclasses.replace(
            task_spec,
            feature_tests=hardened["tests"],
            fail_to_pass=hardened["fail_to_pass"],
            pass_to_pass=regressions + hardened["pass_to_pass"],
        )
        task = packager.package(
            task_spec,
            out_dir,
            config=config,
            adapter=adapter,
            pristine_tests_tar=tar,
            test_config=test_config,
        )
        # The weak-test path is a test repair, and the funnel counts it as one (7.10).
        repaired = {"repair_round": f"weak-tests-{hardening_round + 1}"} if weak else {}
        ledger.passed(cid, "packaged", hardening_round=hardening_round + 1, **repaired)
        lower, stale = gates_core.validate(root, task, LOWER, evidence_dir)
        # G4-G7 files are stale here by construction: the next round reruns them.
        if _failed_checks(lower) or _stale_for(stale, LOWER):
            upper = lower
            break
    cert = levels.certify(task, evidence)
    if cert["ships"]:
        if getattr(adapter, "INDEPENDENT_SOLVER", True):
            task, cert, task_spec = _g8_step(
                root, runner, config, adapter, card, state, task_spec, task, out_dir,
                evidence_dir, files, known, image, regressions, tar, test_config, ledger, cert,
            )  # fmt: skip
            if g9_repair and _level(cert) >= 5:
                task, cert = _g9_step(
                    root, runner, config, adapter, card, task_spec, task, out_dir, evidence_dir,
                    files, image, tar, test_config, ledger, cert,
                )  # fmt: skip
        ledger.passed(cid, "gates", task=task.name, level=cert["level"])
        return True
    ledger.rejected(
        cid,
        "gates",
        [f"level {cert['level']} is below L{levels.SHIP_LEVEL}"] + _failed_checks(upper),
        gate_report=upper,
        certificate=cert,
    )
    shutil.rmtree(task)
    return False


def generate(
    root: Path,
    runner,
    *,
    tasks: int,
    out_dir: Path,
    evidence_dir: Path,
    reports_dir: Path,
    gates: tuple[str, ...] = ("G1", "G2", "G3"),
    runner_kind: str | None = None,
    only: set[str] | None = None,
    g9_repair: bool = True,
) -> dict:
    started = datetime.now(UTC).isoformat(timespec="seconds")
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    workdir = config["environment"]["workdir"]
    image, _ = environment.ensure_images(root)
    raw = environment.export_files(image, workdir, generation_paths(adapter))
    files = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    mined = {
        "symbols": mine.symbols(raw, adapter.SOURCE_DIR, adapter.PACKAGE, adapter=adapter),
        "docs": mine.docs_index(raw, adapter.DOC_PATHS, adapter=adapter),
    }
    known = {s["name"] for s in mined["symbols"]}
    stable = solve.stable_ids(root)
    tar, test_config = packager.pristine_inputs(raw, adapter)
    # What produces this run (live, replay, fake, scripted): on every ledger event, novelty
    # file and package, so evidence never passes for something it is not.
    runner_kind = runner_kind or getattr(runner, "kind", "live")
    ledger = Ledger(reports_dir, runner_kind)
    shipped: list[str] = []
    made: set[str] = set()  # every package this run wrote; none outlives the run unshipped
    interrupted = False
    card_of: dict[str, str] = {}
    selection: dict | None = None
    cells: dict = {}  # cross-matrix cells, graded once per run
    selected: list[str] = []
    proposal = {"enough": False}
    seen: set[str] = set()

    def finished() -> bool:
        return bool(selection and selection["enough"]) or (only is not None and only <= seen)

    try:
        sources, notes = novelty.upstream_sources(root, config, adapter, files)
        known_short = novelty.known_names(raw, adapter)
        taken: set[str] = set()
        seen_titles: list[str] = []
        # More proposal rounds while the selector still lacks `tasks` independent tasks: one
        # round of cards often has too few novel ones (first live five-task run: 6 of 19).
        # Each later round excludes every title already proposed, so it asks for new ideas.
        for round_no in range(int(config.get("propose", {}).get("rounds", 1))):
            if finished():
                break
            round_config = config
            if round_no:
                round_config = {
                    **config,
                    "propose": {
                        **config.get("propose", {}),
                        "excluded": [*config.get("propose", {}).get("excluded", []), *seen_titles],
                    },
                }
            proposal = propose.propose(runner, round_config, adapter, mined)
            if round_no:  # card ids stay unique across rounds
                for card in proposal["cards"]:
                    card["id"] = f"r{round_no + 1}-{card['id']}"
            seen_titles += [c["title"] for c in proposal["cards"]]
            for i, rejected in enumerate(proposal["rejected"], 1):
                ledger.passed(f"proposal-{round_no + 1}-{i}", "proposed")
                ledger.rejected(f"proposal-{round_no + 1}-{i}", "valid_card", rejected["reasons"])
            if proposal["parse_error"]:
                ledger.passed(f"proposal-reply-{round_no + 1}", "proposed")
                ledger.rejected(
                    f"proposal-reply-{round_no + 1}", "valid_card", [proposal["parse_error"]]
                )

            ranked = []
            for card in proposal["cards"]:
                ledger.passed(card["id"], "proposed")
                ledger.passed(card["id"], "valid_card")
                verdict = novelty.judge(
                    card,
                    sources,
                    notes,
                    config["repo"]["base_commit"],
                    known_short,
                    reports_dir / "novelty",
                    runner_kind,
                    adapter=adapter,
                )
                if verdict["rejected"]:
                    hits = {w: sorted(h) for w, h in verdict["hits"].items() if h}
                    ledger.rejected(
                        card["id"], "novel", [f"upstream hit: {hits}"], novelty_file=verdict["file"]
                    )
                else:
                    ledger.passed(
                        card["id"],
                        "novel",
                        verdict=verdict["verdict"],
                        novelty_file=verdict["file"],
                    )
                    ranked.append((verdict["rank"], card))
            ranked.sort(key=lambda pair: pair[0])

            def build(card, task_id, card_ledger) -> bool:
                """One card from spec to shipped (True) or rejected (False); its ledger events
                go to `card_ledger`, which the caller merges in rank order."""
                if only is not None and task_id not in only:
                    return False
                # Files an earlier run left for this task (wrong patches, hardening, G4-G8) must
                # not feed this run: a stale wrong patch was graded as new and failed G6.
                shutil.rmtree(evidence_dir / task_id, ignore_errors=True)
                cid = card["id"]
                written = spec.write_spec(runner, config, adapter, card, files)
                if not written["ok"]:
                    card_ledger.rejected(cid, "spec", written["problems"])
                    return False
                card_ledger.passed(cid, "spec")
                changed = any(r["tag"] == "CHANGED" for r in written["requirements"])
                solved = solve.solve(
                    runner,
                    config,
                    adapter,
                    written["instruction"],
                    card,
                    files,
                    image,
                    stable,
                    max_superseded=config["solve"]["max_superseded"] if changed else 0,
                )
                if not solved["ok"]:
                    last = solved["attempts"][-1] if solved["attempts"] else {}
                    reason = (
                        last.get("edit_error")
                        or last.get("error")
                        or (
                            f"regressions failed: {sorted(last.get('regressions_failed', {}))[:10]}"
                        )
                    )
                    card_ledger.rejected(cid, "solved", [reason])
                    return False
                card_ledger.passed(cid, "solved", superseded=len(solved["superseded"]))
                tests = testgen.write_tests(
                    runner, config, adapter, written, card, files, known, image
                )
                if not tests["ok"]:
                    card_ledger.rejected(cid, "tests", tests["attempts"][-1]["problems"])
                    return False
                card_ledger.passed(cid, "tests")

                state = {
                    "instruction": written["instruction"],
                    "requirements": written["requirements"],
                    "src": solved["changed"],
                    "tests": tests["files"],
                    "patch": solved["patch"],
                }
                patch, f2p, p2p = solved["patch"], tests["fail_to_pass"], tests["pass_to_pass"]
                superseded = {
                    test: f"{SUPERSEDED_REASON}: {message}"[:500]
                    for test, message in solved["superseded"].items()
                }
                for round_no in range(repair.MAX_ROUNDS + 1):
                    task_spec = packager.TaskSpec(
                        task_id=task_id,
                        description=card["title"],
                        instruction=state["instruction"],
                        solution_patch=patch,
                        feature_tests=state["tests"],
                        fail_to_pass=f2p,
                        pass_to_pass=[t for t in stable if t not in superseded] + p2p,
                        superseded=superseded,
                        generated_by=runner_kind,
                        subsystem=card.get("subsystem", ""),
                        target_mistake=card.get("target_mistake", ""),
                    )
                    task = packager.package(
                        task_spec,
                        out_dir,
                        config=config,
                        adapter=adapter,
                        pristine_tests_tar=tar,
                        test_config=test_config,
                    )
                    made.add(task.name)
                    card_ledger.passed(cid, "packaged", repair_round=round_no)
                    results, stale = gates_core.validate(root, task, list(gates), evidence_dir)
                    # Only these gates' files: G4-G8 files from an earlier run are rerun later.
                    stale = _stale_for(stale, list(gates))
                    failed = _failed_checks(results) + [f"stale evidence: {s}" for s in stale]
                    if not failed:
                        regressions = [t for t in stable if t not in superseded]
                        if _upper_levels(
                            root,
                            runner,
                            config,
                            adapter,
                            card,
                            state,
                            task_spec,
                            task,
                            out_dir,
                            evidence_dir,
                            files,
                            known,
                            image,
                            regressions,
                            tar,
                            test_config,
                            card_ledger,
                            g9_repair=g9_repair,
                        ):
                            return True
                        return False
                    if round_no == repair.MAX_ROUNDS:
                        card_ledger.rejected(cid, "gates", failed, gate_report=results)
                        shutil.rmtree(task)
                        return False
                    fixed = repair.repair(
                        runner,
                        config,
                        adapter,
                        state,
                        results,
                        round_no=round_no + 1,
                        card=card,
                        base_files=files,
                        known=known,
                        image=image,
                        stable=[s for s in stable if s not in superseded],
                    )
                    if not fixed["ok"]:
                        card_ledger.rejected(
                            cid, "gates", failed + fixed["problems"], gate_report=results
                        )
                        shutil.rmtree(task)
                        return False
                    state, patch = fixed["state"], fixed["patch"]
                    f2p, p2p = fixed["fail_to_pass"], fixed["pass_to_pass"]
                return False  # not reached: every repair round returns

            # Cards run `[generate] workers` at a time, in rank-order batches whose results merge
            # in rank order, so a replay with the same worker count makes the same calls and
            # ships the same packages.
            workers = int(config.get("generate", {}).get("workers", 1))
            for start in range(0, len(ranked), workers):
                # Generate until the selector holds `tasks` mutually independent tasks, not merely
                # until `tasks` packages ship (M5 review 1).
                if finished():
                    break
                batch = [
                    (card, slug(card["title"], taken), Ledger(reports_dir, runner_kind))
                    for _, card in ranked[start : start + workers]
                ]
                seen.update(task_id for _, task_id, _ in batch)
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = [pool.submit(build, *job) for job in batch]
                error = None
                for (card, task_id, card_ledger), future in zip(batch, futures, strict=True):
                    ledger.events += card_ledger.events
                    if isinstance(future.exception(), AgentTimeout):
                        # One stalled call rejects its card, not the run.
                        done = [e["stage"] for e in card_ledger.events if e["ok"]]
                        stage = STAGES[
                            max(map(STAGES.index, done), default=STAGES.index("novel")) + 1
                        ]
                        ledger.rejected(card["id"], stage, [str(future.exception())])
                    elif future.exception() is not None:
                        error = error or future.exception()
                    elif future.result():
                        shipped.append(task_id)
                        card_of[task_id] = card["id"]
                        if len(shipped) >= tasks:
                            selection = _selection(
                                config, files, out_dir, shipped, evidence_dir, tasks, cells
                            )
                if error is not None:
                    raise error
    except KeyboardInterrupt:
        # A person stopped the run: no selection (it would grade every pair in Docker while
        # they wait), and nothing it made ships (M5 review 3, suspicion 4).
        ledger.abort("KeyboardInterrupt")
        interrupted = True
        raise
    except Exception as exc:
        ledger.abort(f"{type(exc).__name__}: {exc}")
        raise
    finally:
        # Also when the run stopped early (budget, cache miss, crash): whatever shipped is
        # selected or removed, so no unselected package is left behind (M5 review 2).
        if shipped and interrupted:
            for name in shipped:
                ledger.rejected(card_of[name], "selected", ["the run was interrupted"])
                shutil.rmtree(out_dir / name, ignore_errors=True)
            selected = []
        elif shipped:
            try:
                seen = {c["name"] for c in (selection or {}).get("candidates", [])}
                if selection is None or seen != set(shipped):
                    selection = _selection(
                        config, files, out_dir, shipped, evidence_dir, tasks, cells
                    )
                selected = _keep_selected(selection, shipped, card_of, out_dir, reports_dir, ledger)
            except Exception as exc:  # selection itself failed: ship nothing
                ledger.abort(f"selection failed: {type(exc).__name__}: {exc}")
                for name in shipped:
                    ledger.rejected(card_of[name], "selected", [f"selection failed: {exc}"])
                    shutil.rmtree(out_dir / name, ignore_errors=True)
                selected = []
        # A package still inside G4-G7 (or any other unshipped one) when the run stopped is
        # removed too (M5 review 3: 2): only what shipped and was selected stays.
        for name in made - set(shipped):
            shutil.rmtree(out_dir / name, ignore_errors=True)
        ledger.write()
        times = {"started": started, "finished": datetime.now(UTC).isoformat(timespec="seconds")}
        (reports_dir / "funnel.json").write_text(
            json.dumps(ledger.funnel() | times, indent=1, sort_keys=True) + "\n"
        )
        _write_cache_used(root, runner, reports_dir)
        try:  # quality cards and funnel page (8.1); never hides the run's own outcome
            from factory import report

            card_errors: list[str] = []
            report.write(
                out_dir, evidence_dir, reports_dir, root / "reports" / "cost.jsonl", card_errors
            )
            for problem in card_errors:
                print(f"report: error card for {problem}")
        except Exception as exc:  # noqa: BLE001
            print(f"report: not written ({type(exc).__name__}: {exc})")
    return {
        "shipped": selected,
        "built": shipped,
        "enough": bool(selection and selection["enough"]),
        "funnel": ledger.funnel(),
        "enough_cards": proposal["enough"],
    }
