# Click Task Factory

Generates Harbor task packages from [pallets/click](https://github.com/pallets/click) at a pinned
commit and checks each package with executable gates (G1–G12). LLMs propose, deterministic code
decides: every model output is a candidate that must pass the gates, and every gate writes JSON
evidence. A task ships at level L4 or higher; the shipped tasks pass G1–G8 (level L5). Design,
models used and limits: `TECHNICAL.md`; results and open items: `STATUS.md`; the build brief:
`PROMPT.md`; the build log, with the proof for each item: `IMPLEMENTATION_PLAN.md`.

## Check it

From a fresh clone, with Docker running and no API key:

```bash
make verify
```

It installs the factory into `.venv` on first use (see Requirements), re-runs gates G1-G7 and the
selection on the committed packages in `output/tasks`, and prints a single line:

```
FACTORY_VERIFY: PASS tasks=5 min_level=L5
```

It builds the task images and runs each package's tests many times (do-nothing and reference
runs, test-order variants, wrong implementations, mutants), so it takes a while. `STATUS.md` records
the same command run in a fresh clone, with its time.

## Results

Read from `reports/selection.json`, `reports/funnel.json` and each task's package and evidence
(`output/tasks/<task>/`, `output/evidence/<task>/`). `scripts/results_table.py` writes the tables
below, and `tests/test_readme.py` fails when they no longer match the evidence.

| Task | Target mistake | Feature tests | Mutation score (G7) | G8 (independent solver) | Level |
| --- | --- | --- | --- | --- | --- |
| [callable-help-text-evaluated-lazily](output/tasks/callable-help-text-evaluated-lazily/instruction.md) | Calling the function once in \_\_init\_\_ and caching it, so the second render shows stale text. | 29 | 91% (58/64) | pass on attempt 1 | L5 |
| [clirunner-can-hide-the-host-environment](output/tasks/clirunner-can-hide-the-host-environment/instruction.md) | Clearing os.environ but restoring by `update`, which leaves keys the command added. | 19 | 94% (30/32) | pass on attempt 1 | L5 |
| [duplicate-command-name-detection-in-group](output/tasks/duplicate-command-name-detection-in-group/instruction.md) | Checking only in `add_command` and missing registration via the `commands=` constructor argument or the decorators, or raising when the same object is re-added. | 35 | 97% (34/35) | pass on attempt 1 | L5 |
| [result-output-lines-and-stderr-lines-helpers](output/tasks/result-output-lines-and-stderr-lines-helpers/instruction.md) | Using `str.split('\n')` and keeping a trailing '', or `splitlines()`, which also splits on form-feed and other separators. | 61 | 100% (27/27) | pass on attempt 1 | L5 |
| [show-full-help-page-on-usage-errors](output/tasks/show-full-help-page-on-usage-errors/instruction.md) | Writing the help to stdout instead of stderr. | 29 | 92% (23/25) | pass on attempt 1 | L5 |

| Generation | From the evidence |
| --- | --- |
| Funnel | 165 proposed → 161 valid cards → 63 novel → 63 specs → 58 solved → 55 with tests → 55 packaged → 7 passed the gates → 5 selected |
| Yield | 5 shipped of 165 proposed (3.0%) |

The selector takes tasks only from different subsystems, with different target mistakes, whose
reference patches score 0.0 on each other's tests and touch functions at least
`[select] min_jaccard_distance` apart (`TECHNICAL.md`, "Variation strategy"). The variation map:

| Task | Subsystem | Code its patch touches | Nearest other task (Jaccard distance) | Cross matrix: own tests; the others' |
| --- | --- | --- | --- | --- |
| callable-help-text-evaluated-lazily | `click.core.Option` | `core.py`: `<module>`, `Command`, `_ParameterHelp`, `_has_help`, `_param_init_subclass` | 1.0 | 1.0; 0.0, 0.0, 0.0, 0.0 |
| clirunner-can-hide-the-host-environment | `click.testing.CliRunner` | `testing.py`: `CliRunner` | 1.0 | 1.0; 0.0, 0.0, 0.0, 0.0 |
| duplicate-command-name-detection-in-group | `click.core.Group` | `core.py`: `Group` | 1.0 | 1.0; 0.0, 0.0, 0.0, 0.0 |
| result-output-lines-and-stderr-lines-helpers | `click.testing.Result` | `testing.py`: `Result` | 1.0 | 1.0; 0.0, 0.0, 0.0, 0.0 |
| show-full-help-page-on-usage-errors | `click.exceptions.UsageError` | `core.py`: `Context`; `exceptions.py`: `UsageError` | 1.0 | 1.0; 0.0, 0.0, 0.0, 0.0 |

`TECHNICAL.md` explains each gate and level; `STATUS.md` lists what is still open.

## What is where

- `factory/`: the pipeline: stages, gates, the verifier and the adapters for click and zod.
- `output/tasks/`: the shipped packages. `output/evidence/`: gate evidence for every packaged
  candidate, shipped or rejected (`reports/selection.json`, `reports/rejections.json`).
- `output/harbor_runs/`: the organisers' `harbor run` command with the nop and oracle agents on
  each shipped package (`scripts/harbor_matrix.sh`); every run gives the expected reward.
- `reports/`: run evidence (funnel, selection, rejections, the base-suite probe, the image, Harbor
  mechanics, novelty searches, the fresh-run delta). `reports/rebuild/` is the final rebuild;
  `reports/golden/`, `reports/scripted_demo/` and `reports/scripted_hardening/` come from fixture
  and scripted runs.
- `cache/llm/`: the cached model replies that `make verify` and `make reproduce` replay.
- `targets/zod/`: the same factory on [colinhacks/zod](https://github.com/colinhacks/zod)
  (TypeScript, vitest); no zod task ships (`STATUS.md`, "Zod").
- `scripts/check_docs.py`: part of `make check`; it fails when a number in these docs does not
  match its evidence.

## Requirements

Both routes need, on the host:

- Docker with the buildx plugin (the gates build and run task images; Harbor's no-network mode
  needs buildx), and a user allowed to use the Docker socket;
- `make`, `git`, `id` and a POSIX shell;
- network access the first time (base images, Python packages, click at the pinned commit).

Route B also needs Python ≥ 3.12 on the host.

A model API key is needed only to generate tasks (and for the live-model gates: G8–G11 agents, G12).
`make check`, `make verify` and `make reproduce` never call a model.

## Setup

From a fresh clone, either way works:

```bash
# A. Pipeline container: the factory runs in a container that drives the host Docker daemon
#    through its socket. The container's state (venv, HOME, TMPDIR) stays in .pipeline/ in the
#    repo; the host docker CLI keeps its usual ~/.docker state. The socket is DOCKER_SOCK, else a
#    unix:// DOCKER_HOST, else /var/run/docker.sock; a tcp:// or ssh:// DOCKER_HOST is refused
#    unless DOCKER_SOCK names the socket to mount.
make pipeline TARGET=verify

# B. Fallback: a virtualenv on the host.
make install          # creates .venv (PYTHON=python3.12 if python3 is older)
make verify
```

`make verify` re-runs gates G1-G7 and the selection on the packages in `output/tasks` with no
API keys (wrong implementations and semantic mutants are replayed from the committed cache).
G8-G12 are not re-run, G10's static exploit suite included; their committed evidence counts
towards the level only while it matches these packages and this factory code. It fails unless
the packages are committed factory output, all at a shipping level, and a full selection. It
prints a single line and exits accordingly:

```
FACTORY_VERIFY: PASS tasks=5 min_level=L5
FACTORY_VERIFY: FAIL <reasons>
```

## Generating tasks

Every model role, its model ID, its provider and its token limit are in `factory.toml`
(`[providers.*]`, `[roles.*]`, `[prices]`); the code names no model. The key is read from the
environment variable each provider names (`ANTHROPIC_API_KEY`), never from a file the
factory reads. If you keep it in a git-ignored `.env`, export it for that command only:

```bash
(set -a; . ./.env; set +a; make generate)
```

Paid calls are logged to `reports/cost.jsonl` and stop at `[budget] usd` (override with
`FACTORY_BUDGET_USD`). Every reply is cached under `cache/llm/`, so a rerun or `make reproduce`
replays it for free.

## Commands

| Target | What it does |
| --- | --- |
| `make check` | lint, format check and the factory's unit tests (Docker needed, a few minutes) |
| `make probe` | runs the base suite in the environment image; writes `reports/probe.json` |
| `make generate` | five tasks with a live model (needs a key) |
| `make verify` | the single-line verdict above (no key) |
| `make reproduce` | rebuilds the shipped packages from the LLM cache and compares content hashes (not yet run end to end on the shipped tasks) |
| `make pipeline TARGET=<t>` | runs `make install <t>` inside the pipeline container |

The `factory` CLI (`.venv/bin/python -m factory <command> --help`) also runs single steps:

| Command | What it does |
| --- | --- |
| `validate <pkg> --gates G1,...,G7` | the deterministic gates on a package |
| `certify <pkg>` | level and `certificate.json` from fresh gate evidence, written into `--evidence-dir` (default `output/evidence`: certify a copy elsewhere to keep it clean) |
| `g8`, `g9` | independent solver (agent C) and spec ablation |
| `exploits`, `redteam` | G10: the static reward-hack suite and the adaptive red team |
| `semantic` | model-written semantic mutants with two-model equivalence triage |
| `break <pkg> --file F --line N --replace TEXT` | change a line the reference patch adds; print the R-tagged tests that catch it, or `not caught` |
| `calibrate` | G11 badge: real agents through Harbor, pass@1 and pass@k |
| `g12` | the advisory `harbor check` rubric report |
| `report` | a quality card per task (`card.html`) and the funnel page (`funnel.html`) |
| `delta <run_a> <run_b>` | what differs between generation runs `run_a` and `run_b` |
