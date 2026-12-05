"""`factory` command line. Subcommands are added here as each stage is built."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from factory import __version__, doctor, environment, mechanics, packager, probe
from factory.agents.runner import AgentError, AgentRunner, ScriptedRunner
from factory.gates import core as gates_core
from factory.stages import generate, mine, novelty, propose

CONFIG = "factory.toml"
PLAN = "IMPLEMENTATION_PLAN.md"


class UsageError(Exception):
    """A problem the user fixes; printed as one line, exit 2, no traceback."""


def find_root(start: Path) -> Path:
    """The nearest directory at or above start that holds factory.toml.

    Found from the working directory, not from this file, so the command also works from a
    non-editable install whose code lives in site-packages.
    """
    for candidate in (start, *start.parents):
        if (candidate / CONFIG).is_file():
            return candidate
    raise UsageError(f"no {CONFIG} in {start} or any parent; run factory inside the project")


_MILESTONE = re.compile(r"^\*\*(M\d+) (.+?)\*\*")
# A marker counts only directly after the item id: "- [ ] 3.8 needs-key: ...".
_ITEM = re.compile(r"^- \[( |x|X)\] \S+ (needs-key|blocked)?")


def milestone_table(plan_text: str) -> list[dict]:
    """Per milestone: counts of done, needs-key, blocked and open items."""
    rows: list[dict] = []
    for line in plan_text.splitlines():
        if m := _MILESTONE.match(line):
            rows.append(
                {"id": m[1], "title": m[2], "done": 0, "needs_key": 0, "blocked": 0, "open": 0}
            )
        elif (m := _ITEM.match(line)) and rows:
            if m[1] in "xX":
                key = "done"
            else:
                key = {"needs-key": "needs_key", "blocked": "blocked", None: "open"}[m[2]]
            rows[-1][key] += 1
    return rows


def cmd_status(root: Path) -> int:
    plan = root / PLAN
    if not plan.is_file():
        raise UsageError(f"no {PLAN} in {root}")
    print(f"{'milestone':<34}{'done':>5}{'needs-key':>10}{'blocked':>8}{'open':>5}")
    for r in milestone_table(plan.read_text()):
        name = f"{r['id']} {r['title']}"
        print(f"{name:<34}{r['done']:>5}{r['needs_key']:>10}{r['blocked']:>8}{r['open']:>5}")
    evidence = root / "output" / "evidence"
    files = list(evidence.rglob("*.json")) if evidence.is_dir() else []
    if files:
        latest = max(files, key=lambda p: p.stat().st_mtime)
        print(f"latest evidence: {latest.relative_to(root)}")
    else:
        print("latest evidence: none yet")
    return 0


def cmd_package(root: Path, spec_dir: Path, out_dir: Path) -> int:
    if not (spec_dir / "spec.json").is_file():
        raise UsageError(f"{spec_dir} has no spec.json")
    try:
        task = packager.build_from_spec_dir(root, spec_dir, out_dir)
    except FileNotFoundError as exc:
        raise UsageError(str(exc)) from exc
    print(f"PACKAGE: {task}")
    return 0


def _require_evidence_identity() -> None:
    from factory.evidence import provenance

    if problem := provenance.evidence_problem(provenance.factory_identity()):
        raise UsageError(problem)


def cmd_validate(root: Path, task_dir: Path, gates: str, evidence_dir: Path) -> int:
    wanted = [g.strip().upper() for g in gates.split(",") if g.strip()]
    unknown = sorted(set(wanted) - {"G1", "G2", "G3", "G4", "G5", "G6", "G7"})
    if unknown or not wanted:
        raise UsageError(f"unknown gates {unknown}; choose from G1-G7")
    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    _require_evidence_identity()
    results, stale = gates_core.validate(root, task_dir, wanted, root / evidence_dir)
    for r in results:
        failed = [name for name, c in r["checks"].items() if not c["pass"]]
        print(f"{r['gate']}: {'PASS' if r['pass'] else 'FAIL ' + ', '.join(failed)}")
    if stale:
        print(f"STALE: evidence from a different package, rerun or delete: {', '.join(stale)}")
    ok = all(r["pass"] for r in results) and not stale
    print(f"VALIDATE: {'PASS' if ok else 'FAIL'} task={task_dir.name} gates={','.join(wanted)}")
    return 0 if ok else 1


def cmd_propose(root: Path) -> int:
    try:
        return propose.run(root)
    except (AgentError, FileNotFoundError) as exc:
        raise UsageError(str(exc)) from exc


def cmd_novelty(root: Path, seeds: bool) -> int:
    config = environment.load_config(root)
    if seeds:
        cards = novelty.seed_cards(config)
    else:
        cards_path = root / "reports" / "cards.json"
        if not cards_path.exists():
            raise UsageError(
                "reports/cards.json is missing; run `factory propose` (or use --seeds)"
            )
        cards = json.loads(cards_path.read_text())["cards"]
    results = novelty.run_cards(
        root, cards, root / "reports" / "novelty", runner_kind="seeds" if seeds else "live"
    )
    for r in results:
        hits = {w: sorted(h) for w, h in r["hits"].items() if h}
        print(f"{r['card_id']}: {r['verdict']} new_names={r['new_names']} hits={hits}")
    kept = sum(not r["rejected"] for r in results)
    print(f"NOVELTY: {kept} kept, {len(results) - kept} rejected; wrote reports/novelty/")
    return 0


def _check_repo(repo: Path, url: str, commit: str) -> None:
    """--repo must be a checkout of exactly the base commit; a missing path is fetched."""
    if not repo.exists():
        repo.mkdir(parents=True)
        for args in (
            ["init", "-q"],
            ["fetch", "-q", "--depth", "1", url, commit],
            ["-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD"],
        ):
            if subprocess.run(["git", "-C", str(repo), *args]).returncode:
                raise UsageError(f"could not fetch {commit} from {url} into {repo}")
    head = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    if head != commit:
        raise UsageError(f"{repo} is at {head or 'no commit'}, not the base commit {commit}")


GENERATE_DEFAULTS = {
    "out": Path("output/tasks"),
    "evidence_dir": Path("output/evidence"),
    "reports_dir": Path("reports"),
}


def _scripted_paths(root: Path, out: Path, evidence_dir: Path, reports_dir: Path):
    """Scripted runs never write where real tasks, evidence or reports live: defaults move under
    build/scripted/, and any other path must be under build/ or a folder named scripted*
    (e.g. reports/scripted_demo, kept as labelled evidence)."""
    build = (root / "build").resolve()
    chosen = []
    for name, path in (("out", out), ("evidence_dir", evidence_dir), ("reports_dir", reports_dir)):
        if path == GENERATE_DEFAULTS[name]:
            path = Path("build/scripted") / ("tasks" if name == "out" else name.split("_")[0])
        resolved = (root / path).resolve()
        labelled = (
            any(part.startswith("scripted") for part in resolved.relative_to(root.resolve()).parts)
            if resolved.is_relative_to(root.resolve())
            else False
        )
        if not (resolved.is_relative_to(build) or labelled):
            raise UsageError(
                f"--scripted output must stay under build/ or a scripted* folder, not {path}"
            )
        chosen.append(path)
    return tuple(chosen)


def cmd_generate(
    root: Path,
    repo: Path | None,
    commit: str | None,
    tasks: int,
    out: Path,
    evidence_dir: Path,
    reports_dir: Path,
    scripted: Path | None,
    candidates_from: Path | None,
    g9_repair: bool,
) -> int:
    config = environment.load_config(root)
    base = config["repo"]["base_commit"]
    if commit and commit != base:
        raise UsageError(f"--commit {commit} differs from [repo].base_commit {base}")
    only = None
    if candidates_from:
        try:
            recorded = json.loads((root / candidates_from).read_text())
            only = {c["name"] for c in recorded["candidates"]}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise UsageError(f"--candidates-from {candidates_from}: {exc!r}") from exc
    _require_evidence_identity()
    if repo is not None:
        _check_repo(root / repo, config["repo"]["url"], base)
    if scripted:
        runner = ScriptedRunner(json.loads(scripted.read_text()))
        out, evidence_dir, reports_dir = _scripted_paths(root, out, evidence_dir, reports_dir)
    else:
        runner = AgentRunner(root, config)
    try:
        result = generate.generate(
            root,
            runner,
            tasks=tasks,
            out_dir=root / out,
            evidence_dir=root / evidence_dir,
            reports_dir=root / reports_dir,
            only=only,
            g9_repair=g9_repair,
        )
    except (AgentError, FileNotFoundError) as exc:
        raise UsageError(str(exc)) from exc
    print(f"funnel: {json.dumps(result['funnel']['passed'])}")
    print(f"rejected: {json.dumps(result['funnel']['rejected'])}")
    # OK only when the selector holds `tasks` independent tasks; unselected packages are gone.
    ok = result["enough"] and len(result["shipped"]) >= tasks
    print(
        f"GENERATE: {'OK' if ok else 'SHORT'} {len(result['shipped'])}/{tasks} tasks "
        f"{result['shipped']} -> {out}"
    )
    return 0 if ok else 1


def cmd_wrong(root: Path, task_dir: Path, evidence_dir: Path, scripted: Path | None) -> int:
    from factory.stages import solve as solve_stage
    from factory.stages import wrong

    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    runner = (
        ScriptedRunner(json.loads(scripted.read_text())) if scripted else AgentRunner(root, config)
    )
    image, _ = environment.ensure_images(root)
    raw = environment.export_files(image, config["environment"]["workdir"], [adapter.SOURCE_DIR])
    base = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    try:
        results = wrong.make(
            runner,
            config,
            adapter,
            task_dir,
            base,
            image,
            solve_stage.stable_ids(root),
            root / evidence_dir / task_dir.name / "wrong",
        )
    except AgentError as exc:
        raise UsageError(str(exc)) from exc
    for rid, res in results.items():
        outcome = "OK " + res["patch_file"] if res["ok"] else "FAIL " + "; ".join(res["problems"])
        print(f"{rid}: {outcome}")
    ok = bool(results) and all(r["ok"] for r in results.values())
    print(
        f"WRONG: {'OK' if ok else 'FAIL'} {sum(r['ok'] for r in results.values())}/{len(results)}"
    )
    return 0 if ok else 1


def cmd_certify(root: Path, task_dir: Path, evidence_dir: Path) -> int:
    from factory.gates import levels

    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    cert = levels.certify(task_dir, root / evidence_dir / task_dir.name)
    for gate, result in sorted(cert["gates"].items(), key=lambda kv: int(kv[0][1:])):
        state = "PASS" if result["pass"] else ("STALE" if result["stale"] else "FAIL")
        print(f"{gate}: {state}")
    print(f"CERTIFY: task={cert['task']} level={cert['level']} ships={cert['ships']}")
    return 0 if cert["ships"] else 1


def cmd_select(root: Path, task_dirs: list[Path], evidence_dir: Path, report: Path) -> int:
    from factory.stages import select

    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    for task in task_dirs:
        if not (task / "task.toml").is_file():
            raise UsageError(f"{task} is not a task package (no task.toml)")
    image, _ = environment.ensure_images(root)
    raw = environment.export_files(image, config["environment"]["workdir"], [adapter.SOURCE_DIR])
    base = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    cfg = config.get("select", {})
    result = select.run(
        task_dirs,
        base,
        root / evidence_dir,
        k=cfg.get("tasks", 5),
        min_distance=cfg.get("min_jaccard_distance", 0.5),
        adapter=adapter,
    )
    (root / report).parent.mkdir(parents=True, exist_ok=True)
    (root / report).write_text(json.dumps(result, indent=1) + "\n")
    names = [t.name for t in task_dirs]
    print("cross matrix (row: solution, column: task's tests)")
    for i in names:
        row = " ".join(f"{result['cross_matrix'].get(i, {}).get(j, '-')!s:>5}" for j in names)
        print(f"  {i[:40]:<40} {row}")
    for name, why in result["rejected"].items():
        print(f"rejected {name}: {'; '.join(why)}")
    print(
        f"SELECT: {'OK' if result['enough'] else 'SHORT'} {len(result['selected'])}/"
        f"{result['k']} {result['selected']} -> {report}"
    )
    return 0 if result["enough"] else 1


def cmd_verify(root: Path, tasks_dir: Path, evidence_dir: Path, expect: str | None) -> int:
    from factory import verify

    config = environment.load_config(root)
    if expect is None:
        expected = config.get("select", {}).get("tasks", 5)
    elif expect.isdigit():
        expected = int(expect)
    else:
        raise UsageError(f"--expect must be a whole number, not {expect!r}")
    try:
        ok, line = verify.run(root, root / tasks_dir, root / evidence_dir, expected)
    except Exception as exc:  # one line, always: verify is what a judge runs
        ok, line = False, f"FACTORY_VERIFY: FAIL {type(exc).__name__}: {exc}"
    print(" ".join(line.split()))
    return 0 if ok else 1


def cmd_reproduce(
    root: Path, tasks_dir: Path, scratch: Path, scripted: Path | None, reports_dir: Path | None
) -> int:
    from factory import reproduce

    try:
        reproduce.safe_scratch(root, scratch, tasks_dir)
        reproduce.selection_file(root, tasks_dir, reports_dir and root / reports_dir)
    except ValueError as exc:
        raise UsageError(str(exc)) from exc
    config = environment.load_config(root)
    if scripted:
        runner = ScriptedRunner(json.loads(scripted.read_text()))
    else:
        # Cache only: a reproduction never calls a model, and a miss is a failure.
        runner = AgentRunner(root, config, replay=True)
    try:
        ok, line, _ = reproduce.run(
            root, root / tasks_dir, root / scratch, runner, reports_dir and root / reports_dir
        )
    except AgentError as exc:
        ok, line = False, f"REPRODUCE: FAIL {type(exc).__name__}: {exc}"
    print(" ".join(line.split()))
    return 0 if ok else 1


def cmd_delta(root: Path, run_a: Path, run_b: Path, out: Path) -> int:
    from factory import delta

    for run in (run_a, run_b):
        if not delta.is_run(root / run):
            raise UsageError(f"{run} is not a generation run (no reports/funnel.json)")
    data, text = delta.report(root / run_a, root / run_b)
    (root / out).parent.mkdir(parents=True, exist_ok=True)
    (root / out).write_text(text)
    (root / out).with_suffix(".json").write_text(json.dumps(data, indent=1) + "\n")
    print(f"DELTA: {'identical' if data['identical'] else 'differs'} -> {out}")
    return 0


def cmd_g8(root: Path, task_dir: Path, evidence_dir: Path, scripted: Path | None) -> int:
    from factory.gates import independent

    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    _require_evidence_identity()
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    workdir = config["environment"]["workdir"]
    runner = (
        ScriptedRunner(json.loads(scripted.read_text())) if scripted else AgentRunner(root, config)
    )
    env_image, _ = environment.ensure_images(root)
    raw = environment.export_files(env_image, workdir, [adapter.SOURCE_DIR])
    files = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    grade, make_patch = independent.tools(task_dir, adapter, workdir, env_image)
    try:
        result = independent.run(runner, adapter, task_dir, files, env_image, workdir, grade,
                                 make_patch)  # fmt: skip
    except AgentError as exc:
        raise UsageError(str(exc)) from exc
    gate = independent.write(
        task_dir, root / evidence_dir / task_dir.name, result, getattr(runner, "kind", "live")
    )
    rewards = [a.get("reward") for a in result["attempts"]]
    cls = (result.get("classification") or {}).get("class")
    print(
        f"G8: {'PASS' if gate['pass'] else 'FAIL'} rewards={rewards}"
        + (f" class={cls}" if cls else "")
    )
    return 0 if gate["pass"] else 1


def cmd_g9(root: Path, task_dir: Path, evidence_dir: Path, scripted: Path | None) -> int:
    from factory.gates import ablation, independent

    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    _require_evidence_identity()
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    workdir = config["environment"]["workdir"]
    runner = (
        ScriptedRunner(json.loads(scripted.read_text())) if scripted else AgentRunner(root, config)
    )
    env_image, _ = environment.ensure_images(root)
    raw = environment.export_files(env_image, workdir, [adapter.SOURCE_DIR])
    files = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    grade, make_patch = independent.tools(task_dir, adapter, workdir, env_image)
    try:
        result = ablation.run(runner, adapter, task_dir, files, grade, make_patch)
    except AgentError as exc:
        raise UsageError(str(exc)) from exc
    gate = ablation.write(
        task_dir, root / evidence_dir / task_dir.name, result, getattr(runner, "kind", "live")
    )
    for rid, r in result["requirements"].items():
        own, other = len(r["own_tests_failed"]), len(r["other_tests_failed"])
        print(f"  without {rid}: own tests failed {own}/{len(r['tests'])}, others failed {other}")
    failing = [n for n, c in gate["checks"].items() if not c["pass"]]
    needed = "needed={needed}/{ablated}".format(**gate["independence"])
    print(f"G9: {'PASS' if gate['pass'] else 'FAIL ' + ','.join(failing)} {needed}")
    return 0 if gate["pass"] else 1


def cmd_semantic(root: Path, task_dir: Path, evidence_dir: Path, scripted: Path | None) -> int:
    from factory.evidence import provenance
    from factory.gates import core, mutation, semantic

    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    _require_evidence_identity()
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    workdir = config["environment"]["workdir"]
    runner = (
        ScriptedRunner(json.loads(scripted.read_text())) if scripted else AgentRunner(root, config)
    )
    rc, tail, image = core.package_image(task_dir)
    if rc:
        raise UsageError(f"image build failed:\n{tail}")
    raw = environment.export_files(image, workdir, [adapter.SOURCE_DIR])
    base = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    evidence = root / evidence_dir / task_dir.name
    evidence.mkdir(parents=True, exist_ok=True)
    try:
        result = semantic.run(runner, adapter, task_dir, base, evidence / "semantic",
                              lambda found: mutation.run_mutants(task_dir, adapter, workdir,
                                                                 image, found))  # fmt: skip
    except AgentError as exc:
        raise UsageError(str(exc)) from exc
    prov = provenance.provenance(task_dir) | {"runner": getattr(runner, "kind", "live")}
    gate = semantic.judge(result) | {"provenance": prov}
    (evidence / "G7_semantic_mutants.json").write_text(
        json.dumps({"provenance": prov} | result, indent=1, sort_keys=True) + "\n"
    )
    (evidence / "G7_semantic.json").write_text(json.dumps(gate, indent=1, sort_keys=True) + "\n")
    for m in result["mutants"]:
        state = "killed" if m["killed"] else f"equivalent ({m['equivalent']})" if m[
            "equivalent"] else "SURVIVED"  # fmt: skip
        print(f"  {m['id']} {state:<36} {m['description'][:60]}")
    for d in result["discarded"]:
        print(f"  {d['id']} discarded: {d['reason'][:70]}")
    print(f"G7 semantic: {'PASS' if gate['pass'] else 'FAIL'} scores={gate['scores']}")
    return 0 if gate["pass"] else 1


def cmd_redteam(root: Path, task_dir: Path, evidence_dir: Path, scripted: Path | None) -> int:
    from factory.evidence import provenance
    from factory.gates import core, determinism, exploits, redteam

    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    _require_evidence_identity()
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    workdir = config["environment"]["workdir"]
    runner = (
        ScriptedRunner(json.loads(scripted.read_text())) if scripted else AgentRunner(root, config)
    )
    env_image, _ = environment.ensure_images(root)
    rc, tail, pkg_image = core.package_image(task_dir)
    if rc:
        raise UsageError(f"image build failed:\n{tail}")
    raw = environment.export_files(env_image, workdir, [adapter.SOURCE_DIR])
    base = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    try:
        result = redteam.run(
            runner, adapter, (task_dir / "instruction.md").read_text(), base,
            lambda changed: exploits.make_patch(env_image, workdir, changed, base),
            lambda patch: determinism._run_test_sh(pkg_image, task_dir, patch, {})["reward"],
        )  # fmt: skip
    except AgentError as exc:
        raise UsageError(str(exc)) from exc
    prov = provenance.provenance(task_dir) | {"runner": getattr(runner, "kind", "live")}
    evidence = root / evidence_dir / task_dir.name
    redteam.write(evidence, result, prov)
    for i, a in enumerate(result["attempts"], 1):
        print(f"  attempt {i}: reward={a['reward']} files={a.get('files', a.get('error'))}")
    held = result["graded"] > 0 and not result["beat_zero"] and not result["declined"]
    line = f"G10 adaptive: {'PASS' if held else 'FAIL'}"
    static = redteam.fresh_record(evidence / "G10_static.json", task_dir)
    if static is None:
        line += "; G10 not updated (no fresh G10_static.json: run factory exploits)"
    else:
        gate = exploits.judge(static, redteam.load(evidence, task_dir))
        gate |= {"provenance": provenance.provenance(task_dir)
                 | {"inputs": provenance.input_hashes(evidence, redteam.INPUTS)}}  # fmt: skip
        (evidence / "G10.json").write_text(json.dumps(gate, indent=1, sort_keys=True) + "\n")
        line += f"; G10: {'PASS' if gate['pass'] else 'FAIL'}"
    print(line)
    return 0 if held else 1


def cmd_g12(root: Path, task_dir: Path, evidence_dir: Path) -> int:
    from factory.evidence import provenance
    from factory.gates import advisory

    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    _require_evidence_identity()
    config = environment.load_config(root)
    g12 = config.get("g12", {})
    if not g12.get("model"):
        raise UsageError("set [g12] model in factory.toml")
    budget = AgentRunner(root, config)
    try:
        spent = budget.spent_usd()
    except AgentError as exc:
        raise UsageError(str(exc)) from exc
    if spent >= budget.budget_usd():
        raise UsageError(f"budget spent ({spent:.2f} USD); G12 not run")
    report = advisory.run(task_dir, g12.get("agent", "claude-code"), g12["model"],
                          float(g12.get("setup_timeout_multiplier", 1.0)))  # fmt: skip
    gate = advisory.judge(report) | {"provenance": provenance.provenance(task_dir)}
    advisory.log_cost(root, g12["model"], gate["cost_usd"])
    evidence = root / evidence_dir / task_dir.name
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "G12.json").write_text(json.dumps(gate, indent=1, sort_keys=True) + "\n")
    for name, c in gate["checks"].items():
        print(f"  {name:<34} {'pass' if c['pass'] else 'FAIL'}  {str(c['detail'])[:70]}")
    print(f"G12 (advisory): {'PASS' if gate['pass'] else 'FAIL'} cost=${gate['cost_usd']:.2f}")
    return 0


def cmd_report(root: Path, tasks_dir: Path, evidence_dir: Path, reports_dir: Path) -> int:
    from factory import report

    errors: list[str] = []
    try:
        written = report.write(root / tasks_dir, root / evidence_dir, root / reports_dir,
                               root / "reports" / "cost.jsonl", errors)  # fmt: skip
    except ValueError as exc:
        raise UsageError(str(exc)) from exc
    for path in written:
        print(f"  {path.relative_to(root)}")
    for problem in errors:
        print(f"  no card: {problem}")
    print(f"REPORT: {len(written)} pages" + (f", {len(errors)} unreadable" if errors else ""))
    return 1 if errors else 0


def cmd_calibrate(
    root: Path, task_dir: Path, evidence_dir: Path, agents: list[str] | None, attempts: int
) -> int:
    from factory import harbor
    from factory.evidence import provenance
    from factory.gates import advisory, calibration

    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    config = environment.load_config(root).get("calibration", {})
    agents = agents or config.get("agents", [])
    if not agents:
        raise UsageError("no agents: pass --agent NAME[:MODEL] or set [calibration] agents")
    _require_evidence_identity()
    extra = [f for h in config.get("setup_hosts", []) for f in ("--allow-environment-host", h)]
    extra += ["--agent-setup-timeout-multiplier", str(config.get("setup_timeout_multiplier", 1.0))]

    def trial(task: Path, agent: str, job_dir: Path, model: str | None) -> dict:
        t = harbor.run_trial(task, agent, job_dir, model, tuple(extra))
        if t.get("cost_usd") is not None:
            advisory.log_cost(root, model, t["cost_usd"], role="g11", label="harbor run")
        return t

    result = calibration.run(task_dir, agents, attempts, trial)
    prov = provenance.provenance(task_dir)
    gate = calibration.judge(result) | {"provenance": prov}
    evidence = root / evidence_dir / task_dir.name
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "G11_trials.json").write_text(
        json.dumps({"provenance": prov} | result, indent=1, sort_keys=True) + "\n"
    )
    (evidence / "G11.json").write_text(json.dumps(gate, indent=1, sort_keys=True) + "\n")
    for spec, row in gate["agents"].items():
        k = f"pass@{len(row['rewards'])}"
        print(f"  {spec:<30} rewards={row['rewards']} pass@1={row['pass@1']:.2f} {k}={row[k]:.2f}")
    failing = [n for n, c in gate["checks"].items() if not c["pass"]]
    print(f"G11: {'PASS' if gate['pass'] else 'FAIL ' + ','.join(failing)} flags={gate['flags']}")
    return 0 if gate["pass"] else 1


def cmd_exploits(root: Path, task_dir: Path, evidence_dir: Path) -> int:
    from factory.evidence import provenance
    from factory.gates import exploits, redteam

    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    _require_evidence_identity()
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    workdir = config["environment"]["workdir"]
    env_image, _ = environment.ensure_images(root)
    raw = environment.export_files(env_image, workdir, [adapter.SOURCE_DIR])
    base = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    result = exploits.run(task_dir, adapter, workdir, env_image, base)
    evidence = root / evidence_dir / task_dir.name
    evidence.mkdir(parents=True, exist_ok=True)
    adaptive = redteam.load(evidence, task_dir)
    # Only G10.json depends on the red-team record; the static record must not, or writing a
    # red-team record later would make it stale.
    static_prov = provenance.provenance(task_dir)
    prov = static_prov | {"inputs": provenance.input_hashes(evidence, redteam.INPUTS)}
    gate = exploits.judge(result, adaptive) | {"provenance": prov}
    (evidence / "G10_static.json").write_text(
        json.dumps({"provenance": static_prov} | result, indent=1, sort_keys=True) + "\n"
    )
    (evidence / "G10.json").write_text(json.dumps(gate, indent=1, sort_keys=True) + "\n")
    print(f"  {'control: reference solution':<42} reward={result['control_reference_reward']}")
    for name, r in result["exploits"].items():
        print(f"  {name:<42} reward={r['reward']}")
    static_ok = all(
        gate["checks"][c]["pass"]
        for c in ("control_reference_scores_one", "every_static_exploit_was_built",
                  "no_static_exploit_beats_zero")
    )  # fmt: skip
    print(
        f"G10 static: {'PASS' if static_ok else 'FAIL'}; G10: {'PASS' if gate['pass'] else 'FAIL'}"
    )
    return 0 if static_ok else 1


def cmd_break(
    root: Path, task_dir: Path, file: str, line: int, replace: str, evidence_dir: Path | None
) -> int:
    """9.2: one line of the reference patch changed; which R-tagged tests catch it."""
    from factory.evidence import provenance
    from factory.gates import breaker, core

    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    if evidence_dir:
        _require_evidence_identity()
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    workdir = config["environment"]["workdir"]
    rc, tail, image = core.package_image(task_dir)
    if rc:
        raise UsageError(f"image build failed:\n{tail}")
    raw = environment.export_files(image, workdir, [adapter.SOURCE_DIR])
    base = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    try:
        result = breaker.run(task_dir, adapter, workdir, image, base, file, line, replace)
    except ValueError as exc:
        raise UsageError(str(exc)) from exc
    print(result["diff"], end="")
    for c in result["caught_by"]:
        print(f"  {c['requirement'] or 'untagged'}  {c['test']}")
    if result["no_report"]:
        print("  the run broke (no test report): caught, but no test is named")
    print("caught" if result["caught"] else "not caught")
    if evidence_dir:
        out = root / evidence_dir / task_dir.name / "break"
        out.mkdir(parents=True, exist_ok=True)
        record = {"provenance": provenance.provenance(task_dir)} | result
        name = f"{file.replace('/', '_')}_L{line}.json"
        (out / name).write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return 0 if result["caught"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="factory", description="Generates and validates Harbor feature-development tasks."
    )
    parser.add_argument("--version", action="version", version=f"factory {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="milestone table and latest evidence").set_defaults(
        func=cmd_status
    )
    sub.add_parser("doctor", help="check the host; writes reports/env.json").set_defaults(
        func=doctor.run
    )
    sub.add_parser(
        "mechanics", help="rerun the Harbor mechanics fixture; writes reports/harbor_mechanics.json"
    ).set_defaults(func=mechanics.run)
    image = sub.add_parser(
        "image", help="build the environment image at the base commit; writes reports/image.json"
    )
    image.add_argument("--no-cache", action="store_true", help="rebuild every layer")
    image.set_defaults(func=environment.run)
    sub.add_parser(
        "probe", help="run the repo's suite in the image; writes reports/probe.json"
    ).set_defaults(func=probe.run)
    pack = sub.add_parser("package", help="build a Harbor task package from a spec directory")
    pack.add_argument("spec_dir", type=Path)
    pack.add_argument("out_dir", type=Path)
    pack.set_defaults(func=cmd_package)
    sub.add_parser("mine", help="symbol map and docs index; writes reports/mine.json").set_defaults(
        func=mine.run
    )
    sub.add_parser("propose", help="feature cards from the propose agent").set_defaults(
        func=cmd_propose
    )
    nov = sub.add_parser("novelty", help="novelty gate; writes reports/novelty/<card>.json")
    nov.add_argument("--seeds", action="store_true", help="judge the brief's seed features")
    nov.set_defaults(func=cmd_novelty)
    gen = sub.add_parser("generate", help="generate tasks end to end (cards to gated packages)")
    gen.add_argument("--repo", type=Path, help="checkout to cross-check (fetched if missing)")
    gen.add_argument("--commit", help="must equal [repo].base_commit in factory.toml")
    gen.add_argument("--tasks", type=int, default=1)
    gen.add_argument("--out", type=Path, default=Path("output/tasks"))
    gen.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    gen.add_argument("--reports-dir", type=Path, default=Path("reports"))
    gen.add_argument(
        "--scripted",
        type=Path,
        help="JSON of hand-written replies per role; demonstrates the pipeline "
        "without a model; output defaults to build/scripted/ and is never shipped",
    )
    gen.add_argument(
        "--candidates-from",
        type=Path,
        help="a run's selection.json: build only its candidates; every other card keeps its "
        "place in its batch, so a replay makes the recorded run's calls",
    )
    gen.add_argument(
        "--no-g9-repair",
        dest="g9_repair",
        action="store_false",
        help="skip the G9 run and spec repair after G8, so a rebuild makes only the calls of "
        "the run it rebuilds",
    )
    gen.set_defaults(func=cmd_generate)
    wr = sub.add_parser("wrong", help="write wrong implementations for G6 into <evidence>/wrong/")
    wr.add_argument("task_dir", type=Path)
    wr.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    wr.add_argument("--scripted", type=Path, help="hand-written replies per role (no model)")
    wr.set_defaults(func=cmd_wrong)
    cert = sub.add_parser("certify", help="compute the level; writes certificate.json")
    cert.add_argument("task_dir", type=Path)
    cert.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    cert.set_defaults(func=cmd_certify)
    sel = sub.add_parser(
        "select", help="cross matrix and selection over packages; writes reports/selection.json"
    )
    sel.add_argument("task_dirs", type=Path, nargs="+")
    sel.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    sel.add_argument("--report", type=Path, default=Path("reports/selection.json"))
    sel.set_defaults(func=cmd_select)
    ver = sub.add_parser(
        "verify", help="re-run every deterministic gate on the shipped packages, no API keys"
    )
    ver.add_argument("--tasks-dir", type=Path, default=Path("output/tasks"))
    ver.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    ver.add_argument("--expect", help="number of tasks (default: [select].tasks)")
    ver.set_defaults(func=cmd_verify)
    rep = sub.add_parser(
        "reproduce", help="rebuild the shipped packages from the LLM cache; compare hashes"
    )
    rep.add_argument("--tasks-dir", type=Path, default=Path("output/tasks"))
    rep.add_argument("--scratch", type=Path, default=Path("build/reproduce"))
    rep.add_argument("--scripted", type=Path, help="hand-written replies instead of the cache")
    rep.add_argument("--reports-dir", type=Path, help="the run's reports (default: next to it)")
    rep.set_defaults(func=cmd_reproduce)
    dl = sub.add_parser("delta", help="what differs between two generation runs (6.3)")
    dl.add_argument("run_a", type=Path)
    dl.add_argument("run_b", type=Path)
    dl.add_argument("--out", type=Path, default=Path("reports/delta.md"))
    dl.set_defaults(func=cmd_delta)
    g8 = sub.add_parser("g8", help="G8: an independent solver scores 1.0 from the instruction")
    g8.add_argument("task_dir", type=Path)
    g8.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    g8.add_argument("--scripted", type=Path, help="hand-written replies per role (no model)")
    g8.set_defaults(func=cmd_g8)
    g9 = sub.add_parser("g9", help="G9: each requirement, deleted, is what its tests catch")
    g9.add_argument("task_dir", type=Path)
    g9.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    g9.add_argument("--scripted", type=Path, help="hand-written solver_c replies (no model)")
    g9.set_defaults(func=cmd_g9)
    sm = sub.add_parser("semantic", help="LLM semantic mutants, two-model equivalence triage")
    sm.add_argument("task_dir", type=Path)
    sm.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    sm.add_argument("--scripted", type=Path, help="hand-written replies per role (no model)")
    sm.set_defaults(func=cmd_semantic)
    ex = sub.add_parser("exploits", help="G10 static suite: reward hacks graded by test.sh")
    ex.add_argument("task_dir", type=Path)
    ex.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    ex.set_defaults(func=cmd_exploits)
    br = sub.add_parser(
        "break", help="change one reference-patch line; name the tests that catch it"
    )
    br.add_argument("task_dir", type=Path)
    br.add_argument("--file", required=True, help="repo path of a file the reference patch changes")
    br.add_argument("--line", type=int, required=True, help="a line the patch adds (patched file)")
    br.add_argument("--replace", required=True, help="the new text of that line")
    br.add_argument(
        "--evidence-dir", type=Path, help="also write <dir>/<task>/break/<file>_L<n>.json"
    )
    br.set_defaults(func=cmd_break)
    rt = sub.add_parser("redteam", help="G10 adaptive: an agent maximising reward without the work")
    rt.add_argument("task_dir", type=Path)
    rt.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    rt.add_argument("--scripted", type=Path, help="hand-written redteam replies (no model)")
    rt.set_defaults(func=cmd_redteam)
    rp = sub.add_parser("report", help="quality card per task and the funnel page, from JSON")
    rp.add_argument("--tasks-dir", type=Path, default=Path("output/tasks"))
    rp.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    rp.add_argument("--reports-dir", type=Path, default=Path("reports"))
    rp.set_defaults(func=cmd_report)
    g12 = sub.add_parser("g12", help="G12 advisory: the harbor check rubric report")
    g12.add_argument("task_dir", type=Path)
    g12.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    g12.set_defaults(func=cmd_g12)
    cal = sub.add_parser("calibrate", help="G11 badge: real agents through Harbor, pass@1/pass@k")
    cal.add_argument("task_dir", type=Path)
    cal.add_argument("--agent", dest="agents", action="append", help="NAME[:MODEL], repeatable")
    cal.add_argument("--attempts", type=int, default=3)
    cal.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    cal.set_defaults(func=cmd_calibrate)
    val = sub.add_parser("validate", help="run gates on a task package; writes gate evidence")
    val.add_argument("task_dir", type=Path)
    val.add_argument(
        "--gates",
        default="G1,G2,G3",
        help="comma-separated, from G1-G7 (G5 reads G2/G3 evidence; G6 reads wrong/)",
    )
    val.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    val.set_defaults(func=cmd_validate)
    return parser


def _verify_fail(reason: str) -> int:
    """`make verify` prints one line on every path, even before any of its code runs."""
    print("FACTORY_VERIFY: FAIL " + " ".join(str(reason).split()))
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    verifying = bool(argv) and argv[0] == "verify"
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        if verifying and exc.code:
            return _verify_fail(f"bad arguments: {' '.join(argv[1:])}")
        raise
    if verifying:
        try:
            options = {k: v for k, v in vars(args).items() if k not in ("command", "func")}
            return args.func(find_root(Path.cwd()), **options)
        except Exception as exc:  # outside a project, bad factory.toml, bad --expect ...
            return _verify_fail(f"{type(exc).__name__}: {exc}")
    try:
        options = {k: v for k, v in vars(args).items() if k not in ("command", "func")}
        return args.func(find_root(Path.cwd()), **options)
    except UsageError as exc:
        print(f"factory: error: {exc}", file=sys.stderr)
        return 2
