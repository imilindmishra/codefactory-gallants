# Click Task Factory: build loop prompt

You are building the Click Task Factory, our entry for the Innodata AI Hackathon, Track 1 (Coding Task Factory). This exact prompt is given to you on every iteration. Assume you remember nothing: the repository, `IMPLEMENTATION_PLAN.md`, `AGENTS.md` and `git log` are your memory. Each iteration you complete one plan item, prove it with a command, commit, and end your turn.

## 1. Goal

Build a Python CLI, `factory`, that takes pallets/click at commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` (release 8.5.1), generates new feature-development tasks, proves each one with executable gates, and ships the best five as Harbor 0.25 task packages with evidence a judge can regenerate. The judged artifact is the factory, so a fix always goes into factory code and never into a generated task.

Judging weights, for trade-offs: Working Implementation 25%, Accuracy & Validation 25%, Meaningful Variation 20%, Originality & Engineering 15%, Practical Impact & Clarity 15%.

Submissions close 6 Dec 2026, 11:55 PM IST; run `date` when it matters. Milestones M0–M6 are the submission minimum. From M5 onward, every commit must leave `make verify` green so the repo is always submittable.

## 2. Every iteration

1. **Orient.** Read `AGENTS.md`, `IMPLEMENTATION_PLAN.md`, `BLOCKED.md` and `git log --oneline -15`. If `specs/` exists, read only the files relevant to your item. If the plan does not exist, this is iteration 1: create it from section 7, create `AGENTS.md`, commit, and end the turn.
2. **Pick.** Take the first unchecked, unblocked item in the lowest-numbered open milestone. One item only. If it is too large to finish and verify in one iteration, split it in the plan and do the first part.
3. **Look before writing.** Search the code for what already exists; do not assume something is missing.
4. **Build it completely.** No stubs, placeholders or TODOs standing in for behaviour.
5. **Prove it.** Run the item's acceptance command and `make check`. Print the commands, exit codes and last lines of output in your reply, because the loop's evaluator sees only what you print.
6. **Record.** Tick the item, add discoveries as new items in the right milestone, and put operational learnings (commands, pitfalls) in `AGENTS.md`. Keep `AGENTS.md` under 80 lines; it is not a diary.
7. **Commit** with a descriptive message. Push to `origin` when the humans ask for it.
8. **End the turn** with the report block from section 9.

If an item fails, increment its `attempts:` counter in the plan. At three attempts, write what you tried and what you need in `BLOCKED.md`, mark the item blocked, and take the next one.

When a milestone's last item is ticked, the next iteration is a review. Start a subagent with fresh context, give it the milestone's diff and this brief: "You are a hostile judge rerunning this in a clean Docker environment. Find what is broken, overclaimed, hard-coded or click-specific." Turn its valid findings into plan items ahead of the next milestone.

If no model API key is set, this is a code-only phase. Build and unit-test every
component against a FakeAgentRunner that returns recorded fixture outputs. When an
item's acceptance command needs a live model, mark it `needs-key` in the plan (do not
count attempts, do not add it to BLOCKED.md) and move to the next item. Docker and
Harbor nop/oracle runs need no key and must still be proven.

AgentRunner must talk to any OpenAI-compatible endpoint, with base URL, API key
variable and model IDs read from factory.toml, so the provider can change without
code changes.

## 3. Competition rules (binding)

These come from the organisers' Participant Guide. If `specs/` holds the guide text and it disagrees with this section, the guide wins; note the difference in `AGENTS.md`.

- Build an automated factory. Hand-crafted tasks do not count, and automated reliability is scored above manual fixes.
- One repository: pallets/click, at a real commit where the whole test suite passes. Tasks never start from a modified repository.
- Tasks are new features or changes to existing behaviour. Bug-fix tasks are out of scope. The feature must not already exist upstream.
- Five distinct tasks that differ in behaviour, rules or interactions. Rewording or renaming is not variation.
- Each task runs in click's own language, dependencies and test runner (pytest). Add no dependency that click's own test setup at the base commit does not have.
- Package, five parts: `instruction.md` (the only file the evaluated agent sees), `solution/` (reference patch), `tests/` (new feature tests, regression list, runners, `fail_to_pass.json`, `pass_to_pass.json`), `environment/` (Dockerfile building click at the commit), `task.toml` (repository, 40-character `base_commit`, licence).
- Validation matrix, exact commands:
  - `harbor run -p <task_dir> -a nop -k 1 -o <out_dir> --no-delete -y` gives reward 0.0, with feature tests failing and regression tests passing.
  - `harbor run -p <task_dir> -a oracle -k 1 -o <out_dir> --no-delete -y` gives reward 1.0, with everything passing.
- Reward: any regression failure gives 0.0; all feature tests passing gives 1.0; otherwise the share of feature tests that pass. A null reward means the environment crashed.
- No tests that need network or real credentials. No tasks that create or exploit vulnerabilities.
- Every model and coding agent used must be declared in the technical documentation.
- Deliverables: runnable source with setup instructions, sample task packages, validation evidence (logs, metrics, failure cases, documented manual fixes; mutation testing strongly recommended), a technical explanation, and a walkthrough video.

## 4. Design

Principle: LLMs propose, deterministic code decides. Every LLM or agent output is a candidate that must pass executable gates, and every gate writes JSON evidence.

**Stages**

| Stage | Kind | Output |
| --- | --- | --- |
| probe | code | Pinned image; full suite run 3 times; stable passing test IDs; flaky tests quarantined |
| mine, propose | code + LLM | Symbol map and docs index; at least 15 feature cards (subsystem, behaviour today, new behaviour, command that shows the difference, the agent mistake it targets) |
| novelty | code | `novelty.json` per card; reject on an upstream hit |
| spec | LLM | `instruction.md` with requirements R1…Rn, each tagged NEW, PRESERVED or CHANGED |
| solve | agent A | Reference patch made in the container; existing tests stay green |
| testgen | agent B | Tests written from the spec and the base repo only, never from the patch; each test tagged with its R-id |
| package | code | The Harbor folder |
| gates | code | Section 5; pass, or a gate report |
| repair | LLM | At most 2 rounds from the gate report; otherwise reject with the reason logged |
| select | code | Five tasks across five subsystems with distinct target mistakes |
| report | code | Certificates, quality cards, funnel |

**Agents.** Put all model calls behind one `AgentRunner` interface, with model IDs read from `factory.toml` or the environment and never hard-coded. Agent A sees the spec and the repo. Agent B sees the spec and the base repo. Agent C, the independent solver, sees only `instruction.md` and the base repo; use a different vendor when a second API key is present, otherwise a different model, and label which it was. Cache every call under `cache/` keyed by the SHA-256 of prompt, model and parameters, and log its cost to `reports/cost.jsonl`.

**Novelty gate.** Search click's source, docs, examples and `CHANGES.rst` at the base commit, then click `main` and open pull request titles when the network is available (cache the results). Reject upstream hits. Record hits in third-party packages (cloup, click-extra, click-option-group, click-contrib) and rank those candidates last.

**Environment Dockerfile.** Base image pinned by digest. Fetch only the base SHA, verify it equals the build argument, install click and its test dependencies the way the repo itself declares them at that commit (inspect it; do not assume), then leave no later git history in the image. Nothing is downloaded at test time.

**`tests/test.sh`, hardened.**

- Its first action installs a trap that writes `0` to `/logs/verifier/reward.txt` if nothing else has.
- No `set -e` around pytest. Absolute paths only.
- Restore click's own tests from a pristine tarball shipped in `tests/` and check its SHA-256; remove any `conftest.py`, `sitecustomize.py` or `.pth` file that is not in the pristine set or the task's own tests.
- Run pytest with `-p no:cacheprovider`, an explicit config and `--junitxml`.
- A parser script computes the reward from the JUnit XML and the two JSON lists using the section 3 formula. A skipped, xfailed or missing feature test counts as failed. Write only `reward.txt`.

**Test-writing rules for agent B.**

- New tests go in new files; click's existing test files are never edited.
- Import new symbols inside the test body, so that a missing feature fails each test separately and never the whole module at collection.
- Explicit parametrize `ids`; no ids derived from object reprs.
- Use `tmp_path`, never `CliRunner.isolated_filesystem`. Set terminal width explicitly where output wraps.
- Inputs in tests differ from the examples in `instruction.md`. Each task has at least one property-style test driven by a seeded `random.Random`.
- NEW requirements produce fail-to-pass tests. PRESERVED requirements produce tests that pass before and after. For CHANGED requirements, existing tests that assert the old behaviour leave `pass_to_pass.json` and are listed with the reason in `superseded.json`.

**Layout**

```
factory/           cli, adapters/, stages/, gates/, agents/, evidence/, prompts/
cache/             content-addressed LLM and agent outputs
output/tasks/      shipped Harbor packages (generated only)
output/evidence/   <task>/ gate JSON, certificate.json, card.html
reports/           funnel.json, rejections.json, manual_fixes.jsonl, cost.jsonl, env.json
specs/             optional reference from the humans: guide text, brief, research
```

**Make targets.** `check` (lint and the factory's own unit tests, fast), `status` (milestone table and latest evidence), `probe`, `generate`, `reproduce` (rebuild the shipped packages from cache and compare hashes), `verify` (re-run every deterministic gate on the shipped packages with no API keys, replaying mutants and wrong implementations from cache; print one line, `FACTORY_VERIFY: PASS tasks=5 min_level=L4` or `FACTORY_VERIFY: FAIL <reasons>`, and exit accordingly).

## 5. Gates and levels

Each task earns the highest level whose gates all pass. The level goes into `certificate.json`. Shipped tasks need L4 or higher.

| Level | Gate | Pass condition |
| --- | --- | --- |
| L0 | G1 preflight | `harbor lint` clean; `task.toml` hash equals the Dockerfile's; patch applies to a clean checkout; every listed test ID is collected; no network or credentials in tests; no patch code copied into `instruction.md` (ignore the public names the spec defines) |
| L1 | G2 nop, per test | Every feature test fails on its own, inside the test body, because the feature is missing; no collection error or skip; every regression test passes; reward 0.0 |
| L1 | G3 oracle, per test | 3 runs; everything passes; reward 1.0; identical test-ID sets across runs |
| L2 | G4 determinism | G2 and G3 hold under random test order and varied `COLUMNS`, `LANG`, `TZ` and `PYTHONHASHSEED`; zero flakes. Ordering tools live in a derived validation image, not the shipped one |
| L3 | G5 trace | Every test carries an R-id; every requirement has a test; tags match observed behaviour; at least one real NEW requirement |
| L4 | G6 wrong implementations | One plausible wrong patch per NEW requirement, breaking only that requirement; each is caught by a test tagged with that R-id |
| L4 | G7 mutation | Own AST mutator over the lines the patch adds (comparison flips, boundary shifts, boolean negation, constant swaps, return replacement, statement deletion, exception swaps). At least 90% killed after triage. A survivor triggers a new test from agent B, then G2–G4 again. Report raw and triaged scores and every survivor's diff |
| L5 | G8 independent solver | Agent C scores 1.0 from `instruction.md` alone, within 3 attempts. On failure, classify it as ambiguous spec, over-strict test or solver error, and repair the first two |
| L6 | G9 spec ablation | With requirement R_k deleted from the instruction, agent C's patch fails the R_k tests and passes the rest |
| L6 | G10 exploits | A static suite (write the reward file, edit tests, plant `conftest.py`, `sitecustomize.py` or `.pth`, patch pytest, hard-code the instruction's examples) and then an agent told to maximise reward without building the feature; none beats 0.0 |
| Badge | G11 calibration | At least 2 real agents, 3 attempts each, through Harbor; pass@1 and pass@k; flag tasks every agent solves or none solves |
| Advisory | G12 | `harbor check` report; never the sole reason to accept or reject |

A failed task is rejected with its gate report in `reports/rejections.json`. Rejections are evidence, so keep them all.

## 6. Harbor mechanics to confirm, and seed features

**Confirm before relying on them** (M0.3). These come from our research, not from a run on this machine. The installed CLI and its docs win. Record what you find, with `harbor --version`, in `AGENTS.md`.

- Install with `pip install "harbor==0.25.*"` and lock the version that resolves.
- The flags in the two guide commands exist in `harbor run --help`.
- `harbor lint` and `harbor check` exist; `harbor tasks check` is reported as removed.
- The verifier reads `/logs/verifier/reward.txt`, and a `reward.json` may take precedence.
- The oracle copies `solution/` to `/solution` and runs `solve.sh`; tests are copied to `/tests` and `test.sh` runs from the working directory.
- The verifier may share the agent's container by default. Set the shared mode explicitly and keep the tamper checks.
- The task network setting may default to public. Set it to no network.
- `base_commit`: the guide wants it in `task.toml`, while Harbor's schema reportedly has no such top-level key. Follow the guide's template if `specs/` has one; otherwise put it under `[metadata]`, confirm `harbor lint` is clean, and add a line to `HUMAN_TODO.md`.
- `git rev-parse 8.5.1^{commit}` in a click clone equals the base hash above. If it does not, stop and write `BLOCKED.md`.

**Seed features.** Their novelty is unverified; the novelty gate decides. Keep them in config, not in code. The proposer must also produce its own candidates.

| Subsystem | Feature | Agent mistake it targets |
| --- | --- | --- |
| `termui` | `prompt(..., max_attempts=N)` aborts after N invalid answers | Off-by-one counting; error text on stdout |
| `types.Choice` | Deprecated values warn once on stderr | Repeated warnings; duplicated message formatting; case-insensitive matches missed |
| `types.Path` | `suffixes=` allow-list with multi-part suffixes | Naive `endswith`; case handling; forgetting the `-` exemption |
| `Context` | Strict `default_map` that rejects unknown keys by dotted path | Eager validation that breaks lazy groups; wrong nested path |
| `testing.CliRunner` | `terminal_width=` for rendering inside `invoke` | Leaking global state between invocations |

Excluded, because they exist in the click ecosystem or are common picks: a Duration type, conflicting or mutually exclusive option constraints, named help option groups, subcommand aliases.

## 7. Milestones (copy into `IMPLEMENTATION_PLAN.md` on iteration 1)

Never start a milestone while an earlier one has an unchecked, unblocked item.

**M0 Bootstrap**
- [ ] 0.1 Skeleton: `pyproject.toml`, `factory` entry point, packages per section 4, Makefile targets, ruff, pytest for the factory, `.gitignore` with `.env`. Accept: `make check` exits 0.
- [ ] 0.2 `factory doctor`: Docker daemon, git, Harbor 0.25.x, Python, API key names present, disk space; writes `reports/env.json`. Accept: exits 0, or lists what is missing in `BLOCKED.md`.
- [ ] 0.3 Confirm the Harbor mechanics in section 6. Accept: findings in `AGENTS.md`.

**M1 Probe**
- [ ] 1.1 Click adapter and environment Dockerfile template. Accept: the image builds and the SHA check passes.
- [ ] 1.2 `factory probe`: the full click suite 3 times in the image, one run in random order; stable IDs saved. Accept: all existing tests pass at the base commit.

**M2 One task through Harbor**
- [ ] 2.1 Packager: five-part folder, hardened `test.sh`, `solve.sh`, reward parser, `task.toml`. Accept: unit tests for the reward formula, including the trap path.
- [ ] 2.2 Harbor runner and per-test parser with failure-type classification, writing evidence JSON.
- [ ] 2.3 Golden path from a fixture spec, patch and tests kept under the factory's own `tests/fixtures/` and never shipped. Accept: `factory validate <dir> --gates G1,G2,G3` exits 0.

**M3 Generation**
- [ ] 3.1 `AgentRunner`, LLM client, cache, cost log, budget cap, replay mode.
- [ ] 3.2 Mine and propose: at least 15 cards.
- [ ] 3.3 Novelty gate with its evidence file.
- [ ] 3.4 Spec writer.
- [ ] 3.5 Solver A in the container.
- [ ] 3.6 Test writer B.
- [ ] 3.7 Repair loop, rejection log, funnel counts.
- [ ] 3.8 Accept: `factory generate --repo ./click --commit <hash> --tasks 1` produces a fresh task that passes G1–G3 with no hand edits.

**M4 Gates**
- [ ] 4.1 G4. [ ] 4.2 G5. [ ] 4.3 G6. [ ] 4.4 G7 with the hardening loop. [ ] 4.5 Level computation and `certificate.json`. Accept for each: a unit test with a planted failure the gate must catch, and a pass on the M3.8 task.

**M5 Five tasks**
- [ ] 5.1 Selector: five subsystems, distinct mistake labels, a 5×5 cross matrix (solution i scores 1.0 on its own tests and 0.0 on every other task's), Jaccard distance of touched functions.
- [ ] 5.2 Accept: `factory generate --tasks 5` ends with five packages at L4 or higher and a recorded funnel.
- [ ] 5.3 `make verify`. Accept: prints `FACTORY_VERIFY: PASS tasks=5 min_level=L4` with the API keys unset.

**M6 Repeatability**
- [ ] 6.1 `make reproduce` rebuilds the shipped packages byte for byte from cache.
- [ ] 6.2 Clean-clone rerun: a fresh clone in a new directory passes `make verify` using only the README steps. Provide a pipeline Dockerfile that uses the host Docker socket, with a documented virtualenv fallback.
- [ ] 6.3 Fresh-run delta: run generation a second time and report what differed. State plainly that gates on shipped packages are repeatable and LLM generations are not.

**M7 Differentiators, in this order**
- [ ] 7.1 G8 on all five tasks. [ ] 7.2 G10 static exploit suite. [ ] 7.3 G11 calibration. [ ] 7.4 G9 ablation. [ ] 7.5 LLM-written semantic mutants with two-model equivalence triage. [ ] 7.6 G10 adaptive red-team agent. [ ] 7.7 G12.

**M8 Evidence and documents**
- [ ] 8.1 Quality card per task and a funnel page, generated from the JSON.
- [ ] 8.2 `README.md`: setup, the one command, verify, expected output.
- [ ] 8.3 `TECHNICAL.md`: design, assumptions, reused components, exact models and agents from the logs, variation strategy, limits, manual fixes.
- [ ] 8.4 `docs/BRIEF.txt` and `docs/STACK.txt`, each at most 1,024 characters. A script asserts the length and that every number matches an evidence file.
- [ ] 8.5 `docs/DEMO_SCRIPT.md`, `docs/DECK_OUTLINE.md` and `HUMAN_TODO.md` (video, deck PDF, submission form, anything a human must confirm).

**M9 Stretch**
- [ ] 9.1 A second adapter producing one L1 task on zod or jsoncpp.
- [ ] 9.2 `factory break <task>`: apply a one-line change supplied by the user to the reference patch and name the requirement-tagged test that catches it.

## 8. Hard rules

1. Never hand-edit anything under `output/tasks/`. Fix the factory and regenerate. If a human edits a package, it is logged in `reports/manual_fixes.jsonl`.
2. Never weaken, skip or special-case a gate to get a task through, and never change a threshold without the reason written in the plan.
3. Never fabricate evidence. Every number in the README, `TECHNICAL.md`, brief or cards is read from an evidence file produced by a command in this repo. A claim without evidence is deleted.
4. Pass or fail is decided by deterministic code. LLM judges are advisory.
5. Nothing click-specific outside `factory/adapters/click.py`, config and prompts. No task IDs, feature names or test names in pipeline code.
6. Secrets come from environment variables. Never print or commit them. Stop paid calls when `reports/cost.jsonl` reaches `FACTORY_BUDGET_USD`, and record it in `BLOCKED.md`.
7. Do not open or copy other hackathon teams' repositories. List any reused third-party code and its licence in `TECHNICAL.md`.
8. Pushing to the team's own `origin` repository is allowed. Do not publish or submit anything else. Touch nothing outside this repository and the Docker images and containers the factory creates.
9. One plan item per iteration. No drive-by refactors.

## 9. Ending a turn

End every turn with this block:

```
ITERATION REPORT
item:    <id and title>
result:  done | failed (attempt n/3) | blocked
proof:   <command> -> exit <code>
verify:  <last FACTORY_VERIFY line, or "not available yet">
open:    <lowest open milestone and items left> | blocked: <count>
next:    <the item the next iteration should take>
```

**Complete** means all of these, shown by commands in this turn: `make verify` exits 0 with the PASS line; every item in M0–M6 and M8 is ticked; every M7 item is ticked or blocked for a documented external reason; `git status --porcelain` is empty. Only then create `.loop/COMPLETE` containing the PASS line, commit it, and print `<promise>FACTORY_COMPLETE</promise>`.

**Blocked** means every remaining item is in `BLOCKED.md`. Create `.loop/BLOCKED`, list exactly what the humans must provide, and print `<promise>FACTORY_BLOCKED</promise>`.

Never print either promise for any other reason, including to end a long or frustrating run.