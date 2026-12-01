# Implementation plan

Copied from PROMPT.md section 7. Tick an item only with its proof. Status markers: `[x]` done, `[ ]` open, `needs-key` (needs a live model; code built and unit-tested against FakeAgentRunner), `blocked` (see BLOCKED.md). Failed items carry `attempts: n`. A marker goes directly after the item id, e.g. `- [ ] 3.8 needs-key: ...` or `- [ ] 7.3 blocked: ...`; `factory status` counts them that way.

Never start a milestone while an earlier one has an unchecked, unblocked item.

**M0 Bootstrap**
- [x] 0.1 Skeleton: `pyproject.toml`, `factory` entry point, packages per section 4, Makefile targets, ruff, pytest for the factory, `.gitignore` with `.env`. Accept: `make check` exits 0.
- [x] 0.2 `factory doctor`: Docker daemon, git, Harbor 0.25.x, Python, API key names present, disk space; writes `reports/env.json`. Accept: exits 0, or lists what is missing in `BLOCKED.md`.
- [x] 0.3 Confirm the Harbor mechanics in section 6. Accept: findings in `AGENTS.md`.
- [ ] 0.4 blocked: (found in 0.3) `factory doctor` checks `docker buildx`, and a Harbor nop/oracle run with `network_mode = "no-network"` works on this host. Needs a human to install the buildx plugin; see BLOCKED.md. Accept: doctor reports buildx ok and a no-network throwaway task gives nop 0.0 / oracle 1.0.

**M1 Probe**
- [ ] 1.1 Click adapter and environment Dockerfile template. Accept: the image builds and the SHA check passes.
- [ ] 1.2 `factory probe`: the full click suite 3 times in the image, one run in random order; stable IDs saved. Accept: all existing tests pass at the base commit.

**M2 One task through Harbor**
- [ ] 2.0 (found in 0.3) Decide verifier mode and record the reason here: `shared` with an explicit `[metadata.harbor.lint] ignore = ["shared-verifier"]` and tamper checks, or `separate` with declared artifacts. Decide network mode while 0.4 is blocked (`no-network` cannot run on this host yet). Accept: a throwaway task in the chosen configuration passes `harbor lint` and gives nop 0.0 / oracle 1.0.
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
- [ ] 4.1 G4.
- [ ] 4.2 G5.
- [ ] 4.3 G6.
- [ ] 4.4 G7 with the hardening loop.
- [ ] 4.5 Level computation and `certificate.json`.
  Accept for each of the above: a unit test with a planted failure the gate must catch, and a pass on the M3.8 task.

**M5 Five tasks**
- [ ] 5.1 Selector: five subsystems, distinct mistake labels, a 5×5 cross matrix (solution i scores 1.0 on its own tests and 0.0 on every other task's), Jaccard distance of touched functions.
- [ ] 5.2 Accept: `factory generate --tasks 5` ends with five packages at L4 or higher and a recorded funnel.
- [ ] 5.3 `make verify`. Accept: prints `FACTORY_VERIFY: PASS tasks=5 min_level=L4` with the API keys unset.

**M6 Repeatability**
- [ ] 6.1 `make reproduce` rebuilds the shipped packages byte for byte from cache.
- [ ] 6.2 Clean-clone rerun: a fresh clone in a new directory passes `make verify` using only the README steps. Provide a pipeline Dockerfile that uses the host Docker socket, with a documented virtualenv fallback.
- [ ] 6.3 Fresh-run delta: run generation a second time and report what differed. State plainly that gates on shipped packages are repeatable and LLM generations are not.

**M7 Differentiators, in this order**
- [ ] 7.1 G8 on all five tasks.
- [ ] 7.2 G10 static exploit suite.
- [ ] 7.3 G11 calibration.
- [ ] 7.4 G9 ablation.
- [ ] 7.5 LLM-written semantic mutants with two-model equivalence triage.
- [ ] 7.6 G10 adaptive red-team agent.
- [ ] 7.7 G12.

**M8 Evidence and documents**
- [ ] 8.1 Quality card per task and a funnel page, generated from the JSON.
- [ ] 8.2 `README.md`: setup, the one command, verify, expected output.
- [ ] 8.3 `TECHNICAL.md`: design, assumptions, reused components, exact models and agents from the logs, variation strategy, limits, manual fixes.
- [ ] 8.4 `docs/BRIEF.txt` and `docs/STACK.txt`, each at most 1,024 characters. A script asserts the length and that every number matches an evidence file.
- [ ] 8.5 `docs/DEMO_SCRIPT.md`, `docs/DECK_OUTLINE.md` and `HUMAN_TODO.md` (video, deck PDF, submission form, anything a human must confirm).

**M9 Stretch**
- [ ] 9.1 A second adapter producing one L1 task on zod or jsoncpp.
- [ ] 9.2 `factory break <task>`: apply a one-line change supplied by the user to the reference patch and name the requirement-tagged test that catches it.
