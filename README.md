# Click Task Factory

Generates Harbor task packages from [pallets/click](https://github.com/pallets/click) at a pinned
commit and proves each package with executable gates (G1–G12). Rules: `PROMPT.md`; progress:
`IMPLEMENTATION_PLAN.md`; design, models used and limits: `TECHNICAL.md`.

LLMs propose, deterministic code decides: every model output is a candidate that must pass the
gates, and every gate writes JSON evidence. A task ships at level L4 or higher.

## Requirements

Both routes need, on the host:

- Docker with the buildx plugin (the gates build and run task images; Harbor's no-network mode
  needs buildx), and a user allowed to use the Docker socket;
- `make`, `git`, `id` and a POSIX shell;
- network access the first time (base images, Python packages, click at the pinned commit).

Route B also needs Python ≥ 3.12 on the host.

A model API key is needed only to generate tasks (and for the live-model gates: G8–G11 agents, G12).
`make check`, `make verify` and `make reproduce` never call a model.

## Setup and the command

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
G8-G12 are not re-run, G10's static exploit suite included. It
fails unless the packages are committed factory output, all at a shipping level, and a full
selection. It prints a single line and exits accordingly:

```
FACTORY_VERIFY: PASS tasks=5 min_level=L4
FACTORY_VERIFY: FAIL <reasons>
```

**Current state** (5 Dec 2026): the live five-task generation shipped the tasks in `output/tasks`
(callable-help-text-evaluated-lazily, clirunner-can-hide-the-host-environment,
duplicate-command-name-detection-in-group, result-output-lines-and-stderr-lines-helpers,
show-full-help-page-on-usage-errors). With no API key set, `make verify` prints its PASS line for
them. The live G9, G10 and G11 runs on them failed; BLOCKED.md says why and what is still open.

## Generating tasks

Every model role, its model ID, its provider and its token limit are in `factory.toml`
(`[providers.*]`, `[roles.*]`, `[prices]`); the code names no model. The key is read from the
environment variable each provider names (`ANTHROPIC_API_KEY` today), never from a file the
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
| `make status` | milestone table |
| `make probe` | runs the base suite in the environment image; writes `reports/probe.json` |
| `make generate` | five tasks with a live model (needs a key) |
| `make verify` | the single-line verdict above (no key) |
| `make reproduce` | rebuilds the shipped packages from the LLM cache and compares content hashes |
| `make pipeline TARGET=<t>` | runs `make install <t>` inside the pipeline container |

The `factory` CLI (`.venv/bin/python -m factory <command> --help`) also runs single steps:

| Command | What it does |
| --- | --- |
| `validate <pkg> --gates G1,...,G7` | the deterministic gates on a package |
| `certify <pkg>` | level and `certificate.json` from fresh gate evidence |
| `g8`, `g9` | independent solver (agent C) and spec ablation |
| `exploits`, `redteam` | G10: the static reward-hack suite and the adaptive red team |
| `semantic` | model-written semantic mutants with two-model equivalence triage |
| `break <pkg> --file F --line N --replace TEXT` | change a line the reference patch adds; print the R-tagged tests that catch it, or `not caught` |
| `calibrate` | G11 badge: real agents through Harbor, pass@1 and pass@k |
| `g12` | the advisory `harbor check` rubric report |
| `report` | a quality card per task (`card.html`) and the funnel page (`funnel.html`) |
| `delta <run_a> <run_b>` | what differs between generation runs `run_a` and `run_b` |
