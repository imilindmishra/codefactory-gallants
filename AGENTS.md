# AGENTS.md

Operational notes for the build loop. Keep under 80 lines; not a diary.

## Loop
- The prompt is `PROMPT.md` (renamed from `prompt.mc` in iteration 1). Re-read it every iteration.
- Memory is this file, `IMPLEMENTATION_PLAN.md`, `BLOCKED.md` and `git log --oneline -15`.
- One plan item per iteration; commit locally; never push, publish or submit.

## Mode: code-only
- No model API key is set. Build and unit-test every component against `FakeAgentRunner`.
- Items whose acceptance needs a live model are marked `needs-key` in the plan
  (no attempts counted, not added to `BLOCKED.md`).
- Docker and Harbor nop/oracle runs need no key and must still be proven.

## Environment (observed 2026-12-02)
- Python 3.13.7; virtualenv at `.venv/` (self-ignoring). Use `.venv/bin/python`, `.venv/bin/harbor`.
- `harbor --version` -> 0.25.0, pinned as `harbor==0.25.0` in the `dev` extra.
- `ruff` and `pytest` are in `.venv`; `setuptools` is not (pip fetches it for the editable install).
- Docker server 29.1.3. `uv` is not installed; use `pip`.
- Deadline: 6 Dec 2026, 11:55 PM IST.

## Commands
- `make install` once (editable install, needs network for setuptools).
- `make check`: ruff check, ruff format --check, pytest. Run `.venv/bin/python -m ruff format .` before it.
- `make status`: milestone table. `probe`/`generate`/`reproduce`/`verify` fail with
  "invalid choice" until their subcommand is built; add subcommands in `factory/cli.py`.
- `.venv/bin/factory doctor`: host checks; writes `reports/env.json` (gitignored, machine-specific).
  A missing API key is not a failure (mode `code-only`). Failures go into a marked section of `BLOCKED.md`.

## Config
- `factory.toml`: provider base URLs and API key env-var NAMES (`[providers.*]`), doctor thresholds.
  Model IDs go here too (M3.1). Never put a key value in it.

## Harbor 0.25.0 mechanics (confirmed M0.3; R = live nop/oracle run, S = read in installed source)
- R: both guide commands work as written. `-p` path, `-a` agent, `-k` n-attempts, `-o` jobs-dir,
  `--no-delete`, `-y`. Agents `nop` and `oracle` exist. Throwaway task: nop 0.0, oracle 1.0.
- PITFALL R: `harbor run` exits 0 even when the trial raised. Never trust the exit code; read
  `<out>/<timestamp>/<task>__<id>/result.json` (`exception_info`, `verifier_result`) and
  `exception.txt`. A missing `verifier_result` is the "null reward" case.
- R: `harbor lint <dir>` and `harbor check <dir>` exist; `harbor tasks check` exits 1, "removed".
- R: reward read from `/logs/verifier/reward.txt`; host copy at `<trial>/verifier/reward.txt`, with
  `test-stdout.txt`. S: `reward.json` wins over `reward.txt` when both exist; stale ones are removed
  before the verifier runs. Our test.sh writes only `reward.txt`.
- R: oracle uploads `solution/` to `/solution` and runs `/solution/solve.sh`; `/solution` is absent
  under nop. Tests go to `/tests`. Both scripts run as root with cwd = image WORKDIR.
- S: verifier mode defaults to `shared` unless `[verifier.environment]` is set. `separate` mode runs
  test.sh in a fresh container that receives only declared `artifacts`, not the agent's filesystem.
- PITFALL R: default lint rule `shared-verifier` fails any shared-mode task (lint exit 1). It passes
  with `--ignore shared-verifier` or `[metadata.harbor.lint] ignore = [...]` in task.toml. Decide
  shared+ignore vs separate+artifacts in M2.0; do not silently ignore.
- S: `[environment].network_mode` defaults to `public`; values `public`, `no-network`, `allowlist`.
  `allow_internet` is deprecated.
- R: `no-network` needs the `docker buildx` plugin (Harbor builds an egress sidecar with
  `docker buildx build`). Without it the trial fails with "unknown flag: --file". Installed here
  2026-12-02 (0.30.1); a no-network run is still unproven until 0.4.
- R: top-level `base_commit` fails lint (`unknown-config-field`); under `[metadata]` it is clean.
  No guide template in `specs/`, so it goes under `[metadata]` (noted in HUMAN_TODO.md).
- R: `git ls-remote https://github.com/pallets/click 'refs/tags/8.5.1^{}'` ->
  cf19179e8e2fd54c601378cec9e0d21bb12b6fb1, equal to the base commit. Tag is annotated (57292a9).
- `harbor task init <org/name> -p <dir> --verifier-mode shared --no-pytest` scaffolds a valid task.
