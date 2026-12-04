# AGENTS.md

Commands and pitfalls, under 80 lines (a test enforces it); decisions live in IMPLEMENTATION_PLAN.md.

## Loop
- Re-read `PROMPT.md` every iteration. Memory: this file, `IMPLEMENTATION_PLAN.md`, `BLOCKED.md`,
  `git log --oneline -15`. One plan item per iteration; commit, then push to origin when the human asks.
- Code-only mode (no key): unit-test against `FakeAgentRunner`; live-model items are `needs-key` (no
  attempts, not in BLOCKED.md); Docker/Harbor work is still proven. Deadline 6 Dec 2026, 23:55 IST.
- Commit only when `make check` is green (`make check && git commit ...`). Commit code BEFORE
  regenerating evidence: evidence made while CODE_PATHS is dirty never counts (certify, stale).

## Environment (observed 2026-12-02)
- Host Python 3.13.7; floor 3.12 (Harbor 0.25.0). Docker 29.1.3 + buildx. Pins in `constraints.txt`.
- PITFALL: Harbor pulls `click==8.5.1` into `.venv`; tasks use click from the Docker image only.

## Commands
- `make install [PYTHON=python3.12]` creates `.venv` (stamp `.venv/.installed`); `make lock` after
  changing pyproject dependencies. `make check` = ruff, ruff format --check, pytest (~110 s, Docker).
- `factory` walks up to `factory.toml` (zod, plan 9.1: run in `targets/zod/`); `cli.UsageError` = exit 2.
- `factory doctor` -> `reports/env.json` (gitignored). `factory mechanics` (~2 min) regenerates the
  Harbor facts below -> `reports/harbor_mechanics.json`.
- `factory image` (~1 min) -> `reports/image.json`; `factory probe` (~1.5 min) -> `reports/probe.json`.
- `factory package <spec_dir> <out>` (needs probe) -> package. `factory validate <pkg> --gates
  G1,G2,G3 [--evidence-dir d]` (~3 min) -> gate + trial JSON with `provenance`; stale evidence fails.
- Golden: `tests/fixtures/golden_task` -> `build/golden` -> `reports/golden/` (G1-G7 ~4 min).
  Stale after ANY code change. Hardening demo: `generate --scripted <hardening_replies>`.
  `factory calibrate <pkg> --agent nop --agent oracle` (~4 min): Harbor proof; G11 needs real agents.
- `factory mine` (no model, <1 s) -> `reports/mine.json`; `factory propose` -> `reports/cards.json`.
  Prompts live in `factory/prompts/*.md` (package data). Mark live-model items `- [ ] 3.x needs-key: ...`.
- `factory novelty [--seeds]` -> `reports/novelty/`; remote sources cached (committed) in
  `cache/upstream/`; delete those files to refetch. The prompt says CHANGES.rst; click has CHANGES.md.

## Agents (`factory/agents/runner.py`)
- `AgentRunner(root, config).run(role, messages)`: OpenAI-compatible; cache `cache/llm/<sha>.json`
  (COMMITTED: reproduce/verify replay it); paid calls only -> `reports/cost.jsonl`; budget
  `FACTORY_BUDGET_USD`; `FACTORY_REPLAY=1` = cache only. Tests: `FakeAgentRunner(root, config,
  fixtures)` + `record_fixture(...)`. Model IDs are empty until a human sets them (HUMAN_TODO.md).

## Config
- `factory.toml`: `[providers.*]` base URLs, API key env-var NAMES (never values), `[roles.*]` models;
  `[repo]`, `[environment]` repo, base commit, image digest. Repo specifics: `factory/adapters/click.py`.
- A unit test fails if pipeline code outside `factory/adapters/` names the target. Runner hooks: `testrun.py`.

## Harbor 0.25.0 (R = live run, S = read in installed source)
- R: guide commands work as written (`-p -a -k -o --no-delete -y`; agents `nop`, `oracle`).
- PITFALL R: `harbor run` exits 0 even when the trial raised; read `<out>/<ts>/<task>__<id>/result.json`
  (`exception_info`, `verifier_result`). No `verifier_result` = null reward.
- R: `harbor lint`/`check` exist; `tasks check` was removed. Reward: `/logs/verifier/reward.txt`
  (host `<trial>/verifier/`); S: `reward.json` wins. Oracle runs `/solution/solve.sh`; root, cwd WORKDIR.
- Tasks use `environment_mode = "separate"` + `no-network` (plan 2.0). Separate mode builds a second
  image `<trial>__verifier__trial-main`; `run_trial` removes both images.
- R: `no-network` needs docker buildx. PITFALL R: under no-network a raw TCP connect SUCCEEDS
  (sidecar proxy); prove "no network" with an HTTP reply.
- R: top-level `base_commit` fails lint; `[metadata]` is clean. Tag 8.5.1 is annotated (57292a9…).

## Target repo and image
- click tests install from uv.lock (`tests` group, pytest 9.0.2), editable (tox uses a wheel; agent
  edits must be what tests import). Image Python 3.12.16, uv COPY'd from a pinned image, plus `less`.
- Image tags are content-addressed (`factory-env-click:<sha12>-<dockerfile sha8>`); the validation
  image `factory-validate-click:...` adds `tests-random`.
- Base suite: 2459 collected (31000 stress deselected), 2372 stable, 25 skip/xfail, 0 flaky, 62
  quarantined (61 collection-dependent, 1 fails at COLUMNS=40). Probe also runs the G4 variants.
- PITFALL: slim images have only C/POSIX locales; LANG variants need `environment.LOCALE_STEP`.
- PITFALL: `test_echo_via_pager.py` uses `click._termui_impl` without importing it: it is
  COLLECTION-dependent (fails alone, passes with `test_echo.py`). Random seeds never catch it.

## Verifier (`factory/packager.py`, `reward.py`, `patch_guard.py`)
- test.sh: trap -> grader/list/config/tar SHA-256 checks -> grader root-only -> patch guard -> apply
  agent.patch (no venv/__pycache__/.pyc) -> restore tests -> drop new hook files -> feature tests ->
  /tests root-only -> pytest as nobody (`-P`, os._exit runner) -> kill leftovers -> rm reward -> grade.
- Collect hook diffs against the pinned base commit (`git add -A -f`), so committed work counts.
- CEILING: obfuscated in-process tampering can still forge results (TECHNICAL.md, G10).
- tests/test_packager.py runs test.sh as root in the real image (tiny repo at /work keeps the image's
  /app/.venv visible). Every defence has an exploit test that only it stops; exploits spell guard
  words in pieces. Check by disabling each defence in turn.
- PITFALL: one module failing to import stops pytest's session; test.sh passes
  `--continue-on-collection-errors`.
- G2 also runs each feature test alone, without and with the reference patch (`G2_alone.json`).
