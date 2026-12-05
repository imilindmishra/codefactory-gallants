# Handoff: finish the live run on a bigger machine

You are taking over the Click Task Factory (read `PROMPT.md` for the full rules, `AGENTS.md` for
commands and pitfalls). All code is written and unit-tested. The only work left is a **live
generation run** that ships five tasks, then proving and committing it. Time is short: do only the
steps below, in order, and do not refactor, explore or "improve" anything.

## What is already true (do not redo)

- Every gate (G1-G12), the pipeline, the docs and 800+ unit tests exist and pass.
- `cache/llm/` holds every model reply already paid for (about 52 USD of them). A run replays
  them for free; only new calls cost money. Never delete `cache/`.
- `reports/cost.jsonl` is the spend log; the budget counts it. Total so far: see
  `python -c "from factory.evidence import spend; from pathlib import Path; print(spend.total(Path('reports')))"`.
- The five tasks in `output/tasks/` (run 3, committed in 4f7849a) pass `make verify` at L5
  (STATUS.md). The run below rebuilds everything; that is expected.

## Hard rules (from PROMPT.md, unchanged)

- Never edit anything under `output/tasks/` by hand. Never weaken, skip or special-case a gate.
- Never fake evidence or a number. A doc number must come from an evidence file.
- Commit code **before** generating: evidence made while `factory/`, `factory.toml`,
  `cache/llm` (edits), `tests/fixtures` etc. are uncommitted counts as stale.
- Secrets only from `.env` (gitignored). Never print or commit the key.
- Do not change factory code. If the run crashes on a real bug, fix it minimally with a unit
  test, `make check`, commit, and rerun (cached replies make the rerun cheap).

## Steps

### 1. Setup (about 20 min)

1. Docker Desktop running; Settings -> Resources -> Memory: give Docker about 75% of the Mac's RAM.
   `docker buildx version` must work.
2. Python 3.12 or 3.13 (`brew install python@3.12` if missing).
3. In the repo: `make install PYTHON=python3.12` (or `python3.13`).
4. Put the key the human gives you into `.env` at the repo root:
   `ANTHROPIC_API_KEY=...` (file is gitignored).
5. `.venv/bin/factory doctor` must exit 0.
6. `.venv/bin/factory image && .venv/bin/factory probe` (about 3 min). This builds the image for
   this machine. If `git status` then shows `reports/` changes that are tracked, commit them.
7. `make check` must exit 0 (about 2-3 min). If it fails only on something machine-specific,
   report it to the human before going further.

### 2. Use the machine's size (one config line)

In `factory.toml`, `[generate] workers` is 2 (a 7 GB laptop). Set it by RAM given to Docker:
8-12 GB -> 2, 16 GB -> 3, 24 GB or more -> 4. Then `make check && git commit -am "generate: N
workers on this host"`. More workers = more ideas checked at once = proportionally faster.

### 3. The live run (the long part)

Pick two numbers with the human:

- `BUDGET` = current total spend (command above) + the dollars left on the key - 2.
- `STOP_AT` = Unix time at which paid calls must stop: the deadline minus at least 1.5 hours
  (verify and commit come after). Example: `date -j -f "%Y-%m-%d %H:%M" "2026-12-06 20:00" +%s`.

Run it detached so a closed terminal or agent session does not kill it:

```bash
set -a; . ./.env; set +a
FACTORY_STOP_AT=<STOP_AT> FACTORY_BUDGET_USD=<BUDGET> nohup .venv/bin/factory generate --tasks 5 > build/generate.log 2>&1 &
```

- It ends on its own: five tasks selected, or the budget, or `STOP_AT`. In every case the tasks
  that passed are selected and shipped to `output/tasks/`. Exit code 2 with `BudgetExceeded` in the
  log is a normal stop, not a failure.
- Do **not** Ctrl-C or kill it: an interrupted run ships nothing.
- Do not poll it every minute; check `tail build/generate.log` and `ls output/tasks` every 20-30 min.
- Most ideas get rejected by the gates; that is by design. Do not intervene.

### 4. Commit the run (5 min)

```bash
.venv/bin/python scripts/cost_table.py     # refresh TECHNICAL.md's cost table from the log
.venv/bin/python scripts/results_table.py  # refresh README's results tables from the evidence
git add -A                                  # output/, reports/, cache/llm/, TECHNICAL.md, README.md
make check && git commit -m "Live run: <N> tasks shipped (<names>); funnel, evidence, cache and cost"
```

### 5. Prove it (about 30-40 min)

```bash
env -u ANTHROPIC_API_KEY FACTORY_REPLAY=1 make verify
```

It must print `FACTORY_VERIFY: PASS tasks=<N> min_level=L<k>` with k at least 4 (the five shipped
tasks give L5) and exit 0. If it fails, read the reason; never ship a failing verify (fall back to
fewer tasks only by rerunning generate, never by deleting files by hand).

Optional, only if at least as much time is left as the generate run took:
`rm -rf build/reproduce; env -u ANTHROPIC_API_KEY FACTORY_REPLAY=1 make reproduce` must print
`REPRODUCE: OK <N> packages identical (replay)`.

### 6. Record and finish (15 min)

- `IMPLEMENTATION_PLAN.md`: if N = 5, tick 5.2 and 7.1a with the verify line as proof; tick 6.2
  only if a fresh clone in a new directory also passes `make verify`. Leave 7.3, 7.4, 7.6
  `blocked` (live G9/G10/G11 skipped for time and budget).
- `BLOCKED.md`: update the "Budget reached" section to the real numbers and what is still open.
- `README.md` "Current state": state what shipped. Avoid bare numbers (`scripts/check_docs.py`
  rejects a number without evidence); name the tasks instead.
- `make check` (must exit 0), `git status --porcelain` (must be empty after commit), commit, push:
  `git push origin main`.

Report to the human: tasks shipped, the verify line, total spend, and anything left open.
