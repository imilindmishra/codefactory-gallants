# Walkthrough video script

Keep it short. Every command runs from the repo root; long ones are recorded ahead and cut in.
Nothing here shows a result that was not produced by the command on screen.

## 1. The problem

- Say: coding-agent benchmarks need many tasks that are new, solvable, and graded so they cannot be
  gamed. Writing them by hand does not scale; letting a model write them unchecked gives tasks
  whose tests are wrong or trivially passed.
- Show `README.md`, first paragraph: LLMs propose, deterministic code decides.

## 2. The pipeline

- Show the stage table in `TECHNICAL.md` ("Design"): propose, novelty, spec, solve (agent A),
  testgen (agent B, never sees the patch), package, gates, repair, select, report.
- Show `factory.toml`: models per role, budget, nothing hard-coded.

## 3. A task and its proof

- `.venv/bin/python -m factory package tests/fixtures/golden_task build/golden`, then
  `ls build/golden/golden-output-lines/`: the five parts of a Harbor package.
- `.venv/bin/python -m factory validate build/golden/golden-output-lines --gates G1,G2,G3` and
  explain G1 preflight, G2 nop per test, G3 oracle run `trace.ORACLE_RUNS` times.
- `.venv/bin/python -m factory calibrate build/golden/golden-output-lines --agent nop --agent oracle`:
  Harbor's own runs; read the nop and oracle rewards it prints.
- Open `card.html` for a shipped task (`output/evidence/<task>/`): level, requirements, every gate,
  mutation survivors.
- Point at G6 (a wrong implementation per NEW requirement must be caught by that requirement's tests)
  and G7 (AST and model-written mutants, two-model equivalence triage).

## 4. Can it be cheated?

- `.venv/bin/python -m factory exploits build/golden/golden-output-lines`: the static reward hacks
  (planted pytest, conftest, .pth, report forging at exit, grader rewrites) must each score 0.0,
  while the reference solution must score 1.0 through the same path; read the lines it prints.
- Mention the adaptive red team (`factory redteam`) and the stated ceiling in TECHNICAL.md "Limits".

## 5. A live run

- `(set -a; . ./.env; set +a; make generate)`; cut to the end.
- Open `reports/funnel.html`, which the run writes: how many cards were proposed, rejected as
  already upstream, solved, gated, selected, never reached, and what it cost.
- Show a rejection reason and a repair round.

## 6. Anyone can check it

- `make verify`: a single line, `FACTORY_VERIFY: PASS tasks=5 min_level=L5`, with no API key; G1-G7
  and the selection re-run on the packages in `output/tasks`.
- `make reproduce` rebuilds those packages from the cache and compares content hashes. It takes
  about as long as the generation run, so show its `REPRODUCE: OK` line only from a finished,
  recorded run; skip it otherwise.
- Close on `docs/BRIEF.txt`.
