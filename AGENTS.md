# AGENTS.md

Operational notes for the build loop. Keep under 80 lines; not a diary.

## Loop
- Re-read `PROMPT.md` every iteration. Memory: this file, `IMPLEMENTATION_PLAN.md`, `BLOCKED.md`,
  `git log --oneline -15`. One plan item per iteration; commit locally; never push or publish.
- Code-only mode (no key): unit-test against `FakeAgentRunner`; live-model items are `needs-key` (no
  attempts, not in BLOCKED.md); Docker/Harbor work is still proven. Deadline 6 Dec 2026, 23:55 IST.

## Environment (observed 2026-12-02)
- Host Python 3.13.7; floor 3.12 (Harbor 0.25.0 requires it). Docker 29.1.3. Every package is pinned
  in `constraints.txt`.
- PITFALL: Harbor pulls `click==8.5.1` into `.venv`. That is the factory's own dependency, never the
  repo under test; tasks run click from the Docker image only.

## Commands
- `make install [PYTHON=python3.12]` creates `.venv`, installs with `-c constraints.txt`, writes stamp
  `.venv/.installed` (every target depends on it). `make lock` after changing pyproject dependencies.
- `make check`: ruff check, ruff format --check, pytest. Run `.venv/bin/python -m ruff format .` first.
- `factory` walks up from the working directory to `factory.toml`; outside a project: one line, exit 2.
  Raise `cli.UsageError` for user errors, never a traceback. Add subcommands in `factory/cli.py`;
  `make probe/generate/reproduce/verify` fail with "invalid choice" until theirs exist.
- `.venv/bin/factory doctor`: host checks -> `reports/env.json` (gitignored). Missing API key is not a
  failure (mode `code-only`). Failures go into a marked section of `BLOCKED.md`.

## Config (`factory.toml`)
- `[providers.*]`: base URLs and API key env-var NAMES, never values. Model IDs go here (M3.1).
- `[repo]`, `[environment]`: target repo, base commit, base image digest. Install steps: the adapter.

## Harbor 0.25.0 mechanics (R = live run, S = read in installed source)
- R claims regenerate with `.venv/bin/factory mechanics` (fixture `tests/fixtures/mechanics_task`,
  ~1 min) into `reports/harbor_mechanics.json`; exit 0 means nop 0.0, oracle 1.0, no network.
- R: both guide commands work as written (`-p -a -k -o --no-delete -y`; agents `nop`, `oracle`).
- PITFALL R: `harbor run` exits 0 even when the trial raised. Read
  `<out>/<timestamp>/<task>__<id>/result.json` (`exception_info`, `verifier_result`) and
  `exception.txt`. A missing `verifier_result` is the "null reward" case.
- R: `harbor lint <dir>` and `harbor check <dir>` exist; `harbor tasks check` exits 1, "removed".
- R: reward read from `/logs/verifier/reward.txt` (host copy `<trial>/verifier/`, with
  `test-stdout.txt`). S: `reward.json` wins over `reward.txt`; stale ones are removed first.
- R: oracle uploads `solution/` to `/solution`, runs `solve.sh`; `/solution` is absent under nop.
  Tests go to `/tests`. Both scripts run as root with cwd = image WORKDIR.
- DECIDED (2.0): `environment_mode = "separate"` (fresh verifier container, gets only artifacts) +
  `no-network`; lint clean on default rules (shared fails `shared-verifier`). Agent work crosses as
  `/logs/artifacts/agent.patch` from a `[[verifier.collect]]` hook. Fixture
  `tests/fixtures/separate_verifier_task`; a second image `<trial>__verifier__trial-main` is built.
- R: `no-network` needs the `docker buildx` plugin (doctor checks it); without it the trial fails
  "unknown flag: --file" while building Harbor's egress sidecar.
- PITFALL R: under no-network a raw TCP connect still SUCCEEDS (sidecar proxy). Prove "no network"
  with an application reply (HTTP), never with a connect.
- R: top-level `base_commit` fails lint (`unknown-config-field`); under `[metadata]` it is clean
  (noted in HUMAN_TODO.md; no guide template in `specs/`).
- R: tag 8.5.1 peels to cf19179e… (the base commit); it is annotated (tag object 57292a9…).

## Target repo and image
- click installs its tests the uv way: `tests` group in pyproject, locked in uv.lock (pytest 9.0.2);
  `tests-random` is for the validation image only. Image Python 3.12.16. uv 0.13.11 is COPY'd from
  a digest-pinned image. DEPARTURE: click is installed editable (tox tests a wheel) so agent edits
  to src/ are what tests import. `less` is a recorded decision (see adapter, HUMAN_TODO.md).
- Image tags are content-addressed (`factory-env-click:<sha12>-<dockerfile sha8>`); the validation
  image `factory-validate-click:...` adds `tests-random`. A changed Dockerfile is never served stale.
- `.venv/bin/factory image [--no-cache]` (~1 min, network) builds the shipped image, checks HEAD,
  commits, refs, remotes; builds 3 wrong commits (tag name, short SHA, tag object id), which must
  fail; writes `reports/image.json` (image ID) and the rendered `reports/*.Dockerfile`.
- `.venv/bin/factory probe` (~1 min): collect, 3 default-order runs, 1 random run (seed from the base
  commit), then each of the 43 test files alone -> `reports/probe.json`, `reports/stable_tests.json`.
  Base: 2459 collected (31000 stress deselected by click's addopts), 2373 stable, 25 skipped/xfail,
  0 flaky, 61 quarantined (pass in the suite, fail alone). Only stable IDs may go in pass_to_pass.
- PITFALL: `tests/test_utils/test_echo_via_pager.py` uses `click._termui_impl` without importing it.
  It is COLLECTION-dependent, not order-dependent: alone it fails (61 failed); collected with
  `test_echo.py` or `test_termui.py` it passes. Random seeds never catch it; subset runs do.

## Packages (`factory/packager.py`, `factory/reward.py`)
- `package(TaskSpec, ...)` writes the five parts; output bytes depend only on inputs (deterministic tar).
- test.sh order: trap -> snapshot hook files -> apply agent.patch (venv excluded) -> check tarball
  SHA -> restore tests -> delete new hook files -> copy feature tests -> pytest (explicit `-c`,
  `--rootdir`, junit) -> `tests/reward.py` (stdlib only; shipped verbatim) writes reward.txt.
- tests/test_packager.py runs the real test.sh on the host; each defence has a test that fails
  without it. PITFALL: one module failing to import stops pytest's whole session (no results at
  all), so test.sh passes `--continue-on-collection-errors`.
- `factory/evidence/trials.py`: `run_and_record(task, agent, path, label)` runs Harbor and writes per-
  test records (outcome, failure kind: assertion | missing_symbol | exception) plus a recomputed reward.
