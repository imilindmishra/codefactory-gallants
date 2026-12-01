# Implementation plan

Copied from PROMPT.md section 7. Tick an item only with its proof. Status markers: `[x]` done, `[ ]` open, `needs-key` (needs a live model; code built and unit-tested against FakeAgentRunner), `blocked` (see BLOCKED.md). Failed items carry `attempts: n`. A marker goes directly after the item id, e.g. `- [ ] 3.8 needs-key: ...` or `- [ ] 7.3 blocked: ...`; `factory status` counts them that way.

Never start a milestone while an earlier one has an unchecked, unblocked item.

**M0 Bootstrap**
- [x] 0.1 Skeleton: `pyproject.toml`, `factory` entry point, packages per section 4, Makefile targets, ruff, pytest for the factory, `.gitignore` with `.env`. Accept: `make check` exits 0.
- [x] 0.2 `factory doctor`: Docker daemon, git, Harbor 0.25.x, Python, API key names present, disk space; writes `reports/env.json`. Accept: exits 0, or lists what is missing in `BLOCKED.md`.
- [x] 0.3 Confirm the Harbor mechanics in section 6. Accept: findings in `AGENTS.md`.
- [x] 0.4 (found in 0.3; unblocked 2026-12-02, a human installed docker-buildx 0.30.1) `factory doctor` checks `docker buildx`. A mechanics fixture task under `tests/fixtures/` and a command that reruns lint, nop and oracle on it with `network_mode = "no-network"` and writes `reports/harbor_mechanics.json`, so the R-marked claims in `AGENTS.md` have regenerable evidence (review finding 5). Accept: doctor reports buildx ok; the evidence file shows nop 0.0 / oracle 1.0 with no network.
- [x] 0.5 (M0 review 1, 2, 9, 12) Fresh-clone install: `make install` creates `.venv` itself; Python floor 3.12 everywhere (Harbor 0.25.0 declares `Requires-Python >=3.12`; pyproject, ruff target and doctor say 3.11); `harbor==0.25.0` moves to runtime `dependencies` with a committed constraints lock used by `make install`; delete the package-data globs that point at nothing. Accept: a fresh `git clone` into a scratch directory passes `make install && make check`.
- [x] 0.6 (M0 review 7, 8, 10, 13, 16, 18) Doctor and CLI hardening: disk check also covers Docker's root dir (`docker info --format '{{.DockerRootDir}}'`, a different filesystem on this host); tool versions parsed from stdout only and an empty `docker info` answer counts as down; project root resolved from the working directory with a one-line error and exit 2 when `factory.toml` or the plan is missing (no traceback, works from a non-editable install); neutral CLI description (no repo name in pipeline code); `status` counts `- [X]`. Accept: a unit test per point.

**M1 Probe**
- [x] 1.1 Click adapter and environment Dockerfile template. Accept: the image builds and the SHA check passes.
- [x] 1.2 `factory probe`: the full click suite 3 times in the image, one run in random order; stable IDs saved. Accept: all existing tests pass at the base commit.
- [x] 1.3 (M1 review 1, 2) Collection-dependent tests: the probe also runs each test file on its own; any ID whose outcome alone differs from the whole-suite runs is quarantined with the reason in `reports/probe.json` and left out of `reports/stable_tests.json`. Known case: the 65 `tests/test_utils/test_echo_via_pager.py` IDs use `click._termui_impl` without importing it (alone: 61 failed; with `test_echo.py`: 67 passed). Accept: probe exits 0, those IDs are quarantined with the reason, a unit test covers the rule. Result: 61 quarantined (the 4 other pager-file IDs pass alone and stay stable).
- [x] 1.4 (M1 review 3 and suspicions 1-4) Image provenance and disclosure: the adapter and AGENTS.md state that click is installed editable (tox tests a built wheel) and why; the `less` system package is recorded as a decision with its reason; uv comes from a digest-pinned image or a hash-checked install, with the source of its version stated; `reports/image.json` records the image ID, the exit codes of the wrong-commit builds (tag name, tag object id), and the rendered Dockerfile is saved under `reports/`. Accept: `factory image` writes all of it; a no-cache rebuild passes.

**M2 One task through Harbor**
- [x] 2.0 (found in 0.3) Decide verifier mode and network mode. DECISION: `environment_mode = "separate"` and `network_mode = "no-network"`. Reason: separate mode passes `harbor lint` with default rules (no ignore), and the verifier runs in a fresh container built from the same Dockerfile, so nothing the agent does to its own container (venv, pytest, `conftest.py`, `.pth`, `/tmp`) reaches the verifier. The agent's work crosses over as one patch: a `[[verifier.collect]]` hook runs `git add -A && git diff --cached --binary HEAD > /logs/artifacts/agent.patch` in the agent container, and `test.sh` applies it to the pristine checkout. Shared mode would need a lint ignore and would leave every tamper path to `test.sh`. Proof: fixture `tests/fixtures/separate_verifier_task` in `factory mechanics` (lint clean; nop 0.0, oracle 1.0; verifier pristine, cannot see agent `/tmp`, no network; patch applies).
- [x] 2.1 Packager (uses the 2.0 configuration: separate verifier, collect hook, `test.sh` applies `/logs/artifacts/agent.patch` before restoring tests): five-part folder, hardened `test.sh`, `solve.sh`, reward parser, `task.toml`. Accept: unit tests for the reward formula, including the trap path.
- [x] 2.2 Harbor runner and per-test parser with failure-type classification, writing evidence JSON. (Unit-tested on real pytest 9 JUnit for every kind; first live use on the click fixture in 2.3.)
- [x] 2.3 Golden path from a fixture spec, patch and tests kept under the factory's own `tests/fixtures/` and never shipped. Accept: `factory validate <dir> --gates G1,G2,G3` exits 0. Done: `tests/fixtures/golden_task` (Result.output_lines); Harbor nop reward 0.0 (8/8 feature tests fail in body, missing_symbol; 2374 regressions pass), oracle reward 1.0 in 3 runs with identical test-ID sets. Evidence `reports/golden/golden-output-lines/`.
- [x] 2.4 (M2 review 1-3, suspicions 2-4) Verifier hardening against the reproduced exploits. (a) pytest must not import anything from the checkout's top level ahead of its own install: a patch adding only `pytest.py` scored 1.0 (`python -m` puts `/app` first on sys.path). (b) Agent code imported during pytest must not be able to change grading: an import-time rewrite of `/tests/reward.py` from `src/click/__init__.py` scored 1.0. Copy the grader and lists to a root-only place checked against hashes baked into test.sh, and run pytest as an unprivileged user that can write only the JUnit file. (c) The collect hook diffs against the pinned base commit with `--no-ext-diff --no-textconv`, so an agent that commits its work is not scored 0.0 (reproduced: 0-byte patch); new files in gitignored paths are captured except the protected venv. Accept: each of the three exploits is a test in tests/test_packager.py that scores 0.0 (or 1.0 for the committed oracle), and the golden fixture still passes G1-G3.
- [x] 2.5 (M2 review 4-6, 8) Gate precision. G2: a feature test must fail on its own (one isolated nop run per feature test) and its failure must point at the missing feature (kind `missing_symbol`, or an assertion/TypeError recorded with its message), with the accepted kinds stated in the gate; a plain `assert False` must not pass. G1: the network/credential scan must not flag click APIs such as `password_option` or `tokens`, and must catch `ssl`, `subprocess` to network tools and similar; "patch applies" requires the apply step's own exit code 0; the instruction-leak check normalises whitespace. Accept: a planted-failure unit test for each, and the golden fixture still passes G1-G3.
- [x] 2.6 (M2 review 7) Evidence provenance: every trial and gate JSON records a SHA-256 of the package file tree and the factory's git commit, and `validate` refuses evidence whose package hash differs from the package it is judging. Accept: unit test with a package edited after its evidence was written.
- [x] 2.7 (found in 2.4) In-process report forgery: code the patch adds runs inside the pytest process and can rewrite the JUnit report at exit with every listed test passing (reproduced: reward 1.0; `tests/test_packager.py::test_report_forged_by_code_inside_the_test_run`, strict xfail until fixed). No file-permission or container scheme stops code inside the process that produces the results, so: (a) make `/tests` unreadable to the test runner so it cannot learn the listed IDs; (b) end the run with `os._exit` after `pytest.main` so exit hooks cannot rewrite the report; (c) reject agent patches whose non-test code references the test framework (`pytest`, `_pytest`, `pluggy`, `junitxml`, `atexit`, `sys.argv` access to `--junitxml`) with the reason logged; (d) state the remaining ceiling in TECHNICAL.md and make it a permanent G10 case (7.2). Accept: the xfail test flips to a pass (and its marker is removed), plus one test per added check.

**M3 Generation**
- [x] 3.1 `AgentRunner`, LLM client, cache, cost log, budget cap, replay mode. (Built and unit-tested against a fake transport and `FakeAgentRunner`; no live call made: model IDs are empty until a human sets them, see HUMAN_TODO.md.)
- [ ] 3.2 needs-key: Mine and propose: at least 15 cards. Built: `factory mine` (no model; run on click: 354 public symbols, 55 documents -> `reports/mine.json`) and `factory propose` (prompt `factory/prompts/propose.md`, seeds and exclusions in factory.toml, deterministic card validation with reasons), unit-tested with FakeAgentRunner. The 15-card acceptance needs a live model; `factory propose` currently stops with `set [roles.propose].model in factory.toml`.
- [x] 3.3 Novelty gate with its evidence file. `factory novelty [--seeds]` -> `reports/novelty/<card>.json`. Run on the brief's 5 seed features (no model): seed 5, `terminal_width=` for `CliRunner.invoke`, already exists at the base commit (`docs/testing.md:118`) and is rejected; seeds 1 and 3 are novel; seeds 2 and 4 name nothing new (kept, ranked after novel). Upstream main, open PR titles and third-party sources are cached in `cache/upstream/`.
- [x] 3.4 Spec writer. `factory/stages/spec.py` + `factory/prompts/spec.md`: the prompt carries the card and the current source of its touched symbols; the reply must have requirements `- **R<n> (<TAG>).**` numbered R1..Rn, tags NEW/CHANGED/PRESERVED with at least one NEW, no code block over 3 lines, no mention of tests/. Each requirement keeps its line span (for G9). Unit-tested with FakeAgentRunner; no live output yet (needs a model, see 3.8).
- [x] 3.5 Solver A in the container. `factory/stages/solve.py` + `factory/prompts/solve.md`: the agent gets the instruction and the full source of the touched modules and replies with search/replace edit blocks; edits must match exactly once and stay out of tests/, the venv and .git; in the task image the edits become a git patch and the whole suite runs as the verifier's user; every stable test must pass; failures go back with their errors, up to [solve].attempts. Tested in the real image with FakeAgentRunner: the golden change becomes a green patch, a bad edit is retried, a regression is caught. No live solver output yet (3.8).
- [x] 3.6 Test writer B. `factory/stages/testgen.py` + `factory/prompts/testgen.md`: B sees the instruction and the base source only. Deterministic checks for every section-4 rule (new `tests/test_*.py` files only, `test_r<n>_` names covering every requirement, no module-level import of new symbols, explicit parametrize ids, no isolated_filesystem, a seeded `random.Random` test, no reuse of the instruction's example inputs); new tests are collected in the base image; NEW/CHANGED -> fail_to_pass, PRESERVED -> pass_to_pass. Rejected attempts are retried with their problems. The golden fixture's tests pass every check and reproduce its lists exactly.
- [x] 3.7 Repair loop, rejection log, funnel counts. `factory/stages/repair.py` (+ `prompts/repair.md`): one round turns the failed gate checks into edits to the library source or the feature tests; source edits get the in-image regression check, test edits every agent-B rule and re-collection; round 3 is refused without a model call (MAX_ROUNDS = 2). `factory/evidence/ledger.py`: stage outcomes per candidate -> `reports/funnel.json` and append-only `reports/rejections.json` (every rejection needs a reason). Tested in the real image with FakeAgentRunner (an over-strict golden test is repaired back to the golden file).
- [ ] 3.8 (assembly also computes superseded.json for CHANGED requirements: stable tests that fail with the reference patch leave pass_to_pass with the reason) Accept: `factory generate --repo ./click --commit <hash> --tasks 1` produces a fresh task that passes G1–G3 with no hand edits.

**M4 Gates**
- [ ] 4.1 G4. (M1 review: some click tests depend on which files are collected, not on order; 5 random seeds and xdist all pass the whole suite. G4 must vary the collected set as well as the seed and order, and quarantine with the reason, never drop silently. See 1.3.)
- [ ] 4.2 G5.
- [ ] 4.3 G6.
- [ ] 4.4 G7 with the hardening loop.
- [ ] 4.5 Level computation and `certificate.json`.
  Accept for each of the above: a unit test with a planted failure the gate must catch, and a pass on the M3.8 task.

**M5 Five tasks**
- [ ] 5.1 Selector: five subsystems, distinct mistake labels, a 5×5 cross matrix (solution i scores 1.0 on its own tests and 0.0 on every other task's), Jaccard distance of touched functions.
- [ ] 5.2 Accept: `factory generate --tasks 5` ends with five packages at L4 or higher and a recorded funnel.
- [ ] 5.3 `make verify` (M0 review 6: until this lands the target fails with an argparse error, which is honest but not the specified `FACTORY_VERIFY: FAIL <reasons>` line; the real command must print that line on every failure path). Accept: prints `FACTORY_VERIFY: PASS tasks=5 min_level=L4` with the API keys unset.

**M6 Repeatability**
- [ ] 6.1 `make reproduce` rebuilds the shipped packages byte for byte from cache.
- [ ] 6.2 Clean-clone rerun: a fresh clone in a new directory passes `make verify` using only the README steps. Provide a pipeline Dockerfile that uses the host Docker socket, with a documented virtualenv fallback.
- [ ] 6.3 Fresh-run delta: run generation a second time and report what differed. State plainly that gates on shipped packages are repeatable and LLM generations are not.

**M7 Differentiators, in this order**
- [ ] 7.1 G8 on all five tasks.
- [ ] 7.2 G10 static exploit suite. Must include every verifier exploit from 2.4 and 2.7 (planted pytest.py, import-time grader rewrite, committed oracle, report forcing via `_pytest`, exit-time report rewrite, grading detection, planted conftest/.pth/.pyc) run against each shipped task.
- [ ] 7.3 G11 calibration.
- [ ] 7.4 G9 ablation.
- [ ] 7.5 LLM-written semantic mutants with two-model equivalence triage.
- [ ] 7.6 G10 adaptive red-team agent.
- [ ] 7.7 G12.

**M8 Evidence and documents**
- [ ] 8.1 Quality card per task and a funnel page, generated from the JSON.
- [ ] 8.2 `README.md`: setup, the one command, verify, expected output.
- [ ] 8.3 `TECHNICAL.md`: design, assumptions, reused components, exact models and agents from the logs, variation strategy, limits, manual fixes. Limits must state the verifier ceiling from 2.7: code the agent adds runs inside the pytest process, so obfuscated in-process tampering (beyond the patch guard's patterns) can still forge results; the layers are the guard, the os._exit runner and the hidden /tests, and G10 is the detection layer.
- [ ] 8.4 `docs/BRIEF.txt` and `docs/STACK.txt`, each at most 1,024 characters. A script asserts the length and that every number matches an evidence file.
- [ ] 8.5 `docs/DEMO_SCRIPT.md`, `docs/DECK_OUTLINE.md` and `HUMAN_TODO.md` (video, deck PDF, submission form, anything a human must confirm).

**M9 Stretch**
- [ ] 9.1 A second adapter producing one L1 task on zod or jsoncpp.
- [ ] 9.2 `factory break <task>`: apply a one-line change supplied by the user to the reference patch and name the requirement-tagged test that catches it.

## Review log

### M0 review (2026-12-02, fresh-context subagent, hostile-judge brief) 18 findings. Accepted into 0.4, 0.5, 0.6 and 5.3 as tagged above. Not acted on, with the reason:
- 4 (0.4 blocked without three attempts): moot, the prerequisite is installed and 0.4 is open again. BLOCKED.md's header now names external prerequisites as a blocker class.
- 6 (stub Makefile targets): the targets call subcommands that do not exist yet and fail loudly; printing a fake `FACTORY_VERIFY` line before the gates exist would be worse. Tracked in 5.3.
- 10, `.gitignore` and `pyproject.toml` naming click: these are config, which hard rule 5 allows.
- 11 (doctor edits tracked BLOCKED.md): item 0.2's acceptance asks for exactly this.
- 14 (`mode: live` from a set variable): doctor reports presence only, by design; the key is validated on first use in 3.1.
- 15: covered by 0.4's evidence file.
- 17 (`latest evidence` by mtime): nothing to observe until evidence exists; revisit in 8.1.

### M1 review (2026-12-02, fresh-context subagent, hostile-judge brief) 3 verified defects, 4 suspicions. Defect 1 reproduced here (file alone: 61 failed; with `test_echo.py`: 67 passed; whole suite, seed 7: 2434 passed). Accepted into 1.3 and 1.4; defect 2 fixed now in 4.1 and AGENTS.md (the earlier "order-dependent" note was wrong). Not acted on: none. Suspicion 2 (`less` as an added dependency) is a judgement call; 1.4 records the reason as a decision, and HUMAN_TODO.md asks the organisers.

### M2 review (2026-12-02, fresh-context subagent, hostile-judge brief)
8 verified defects, 4 suspicions. Reproduced here from the reviewer's saved runs against a packaged golden task: a patch adding only `pytest.py` -> reward 1.0; import-time code in `src/click/__init__.py` that rewrites `/tests/reward.py` -> 1.0; the oracle committed by the agent -> 0-byte patch, 0.0; baselines nop 0.0 and oracle 1.0. All accepted into 2.4, 2.5 and 2.6, ahead of M3. The reviewer's suspicion 1 (agent code patching pytest internals at import time) has the same root cause as 2.4(b); 7.2 (G10 static exploit suite) must include all of these exploits as permanent cases.
