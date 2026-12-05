# Technical notes

Every number below names the evidence file it was read from, or the code constant or config
key that sets it. Rules: `PROMPT.md`; the decisions behind each
piece, with its proof: `IMPLEMENTATION_PLAN.md`.

## Design

LLMs propose, deterministic code decides. A run (`factory generate`) goes:

| Stage | Kind | What decides |
| --- | --- | --- |
| mine | code | symbol map and docs index of click at the base commit (`reports/mine.json`) |
| propose | LLM (`propose`) | feature cards; a card is valid only with every field, and is rejected if its idea is on the exclusion list |
| novelty | code | each card's new names are searched for in click's source, docs and changelog at the base commit, click `main`, open pull request titles and third-party packages; an upstream hit rejects it, a third-party hit ranks it last |
| spec | LLM (`spec`) | `instruction.md` with requirements R1…Rn tagged NEW, PRESERVED or CHANGED; parsed and checked by code |
| solve | agent A (`solver_a`) | the reference patch, applied and run in the container; click's stable tests must stay green |
| testgen | agent B (`testgen_b`) | tests from the spec and the base repo only, never the patch; `testgen.check` enforces the test-writing rules of PROMPT.md 4 (new files only, imports inside test bodies, literal parametrize ids, `tmp_path`, explicit widths, no example inputs from the instruction, a seeded property test, an R-id per test); G2, G3 and G5 enforce which tests fail before and pass after |
| package | code | the Harbor folder, with a hardened `tests/test.sh` |
| gates | code | G1–G7 (below); up to `repair.MAX_ROUNDS` repair rounds (`repair`) after G1–G3, up to `generate.MAX_HARDEN_ROUNDS` hardening or weak-test rounds after G7, and a single G8 repair (`generate._g8_step`); otherwise rejection with the reason logged |
| select | code | `[select] tasks` tasks: distinct subsystems, distinct target mistakes, a cross matrix, distinct touched code |
| report | code | `certificate.json`, `card.html` per task, `reports/funnel.html` |

Gates and levels (`factory/gates/`): G1 preflight (L0); G2 nop per test and G3 oracle `trace.ORACLE_RUNS` times (L1);
G4 determinism (L2); G5 traceability (L3); G6 a wrong implementation per NEW requirement, caught
by that requirement's tests, and G7 mutation, at least `mutation.THRESHOLD` of mutants killed after
triage (L4, shipping);
G8 an independent solver from the instruction alone (L5); G9 spec ablation and G10 reward-hack
exploits (L6); G11 calibration (badge) and G12 `harbor check` (advisory). Evidence counts only if it
was made from this exact package by committed factory code (`factory/evidence/provenance.py`).

The verifier (`tests/test.sh`): a trap writes reward 0 unless something else does; the grader, test
lists, test config and pristine test tarball are checked by SHA-256; the grader is root-only; a
patch guard rejects patches that reference the test framework; click's tests are restored from the
tarball and any new hook file is dropped; `/tests` is made root-only and pytest runs as an
unprivileged user and ends with `os._exit`; leftovers are killed; then the reward is computed from
the JUnit XML (any regression failure gives 0.0, otherwise the share of feature tests passing).

## Assumptions

- Target: click at `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` (`factory.toml [repo]`).
- Environment image from `python:3.12-slim@sha256:5b5fe805…` (`reports/image.json`), with click's
  test dependencies installed from its own `uv.lock` (`tests` group), editable, so an agent's edits
  are what the tests import. Nothing is downloaded at test time; tasks run with Harbor's
  `no-network` and `environment_mode = "separate"`.
- click's suite at that commit (`reports/probe.json`): 2459 tests collected; 25 skipped or xfail;
  0 flaky over the repeated and random-order runs; 62 quarantined (at most 70 allowed), because they
  pass or fail depending on which other files are collected or on the terminal width.
- Harbor 0.25.0 (`reports/harbor_mechanics.json`, `harbor_version`); the behaviours the factory relies
  on are re-checked by `factory mechanics` into that file.

## Reused components

Harbor 0.25.0 (`harbor lint`, `harbor run` with the `nop` and `oracle` agents, `harbor check`, which
runs the `claude-code` agent); click's own test suite and lock file; pytest and its JUnit XML;
Docker with buildx. Everything else is the factory's own: the AST mutator, the selector, the
verifier, the gates, the novelty search and the runner (`factory/agents/runner.py`, a single
OpenAI-compatible interface for every model call, cached by the SHA-256 of prompt, model and
parameters).

## Models and agents used (from `reports/cost.jsonl`)

All calls so far went to Anthropic's OpenAI-compatible endpoint (`factory.toml [providers.*]`). Per
role, log entries and cost. Earlier `g12` runs that Harbor reported without their cost are not in
this log; see "Manual fixes" below, which the budget also counts.

| Role | Model | Entries | USD |
| --- | --- | --- | --- |
| propose | claude-sonnet-5-5 | 11 | 2.63 |
| spec | claude-sonnet-5-5 | 69 | 1.28 |
| solver_a (agent A) | claude-sonnet-5-5 | 112 | 8.39 |
| testgen_b (agent B) | claude-sonnet-5-5 | 276 | 25.04 |
| repair | claude-sonnet-5-5 | 41 | 4.36 |
| wrong_impl (G6) | claude-sonnet-5-5 | 489 | 40.60 |
| mutant (G7) | claude-sonnet-5-5 | 40 | 3.43 |
| triage_a (G7) | claude-sonnet-5-5 | 309 | 2.38 |
| triage_b (G7) | claude-haiku-5-5 | 309 | 0.13 |
| solver_c (agent C, G8 and G9) | claude-haiku-5-5 | 92 | 0.50 |
| redteam (G10) | claude-sonnet-5-5 | 15 | 1.28 |
| redteam (G10) | claude-sonnet-5 | 17 | 2.30 |
| g12 (`harbor check`, claude-code agent) | claude-sonnet-5-5 | 2 | 0.06 |
| g11 (`harbor run`, claude-code agent) | claude-sonnet-5-5 | 6 | 0.31 |
| g11 (`harbor run`, terminus-2 agent) | anthropic/claude-sonnet-5-5 | 6 | 0.91 |
| total | | 1794 | 93.59 |

Agent C runs on a different model from agent A (Haiku vs Sonnet) and every result says so ("same
vendor, different model"); with a single vendor's key there is no different-vendor option. The two
triage models differ for the same reason.

## Variation strategy

Variation comes from what the five tasks ask an agent to do, not from wording. The selector
(`factory/stages/select.py`) takes tasks only if:

- each is in a different subsystem (the card's label and the code units its reference patch touches);
- each targets a different agent mistake (the card's `target_mistake`, compared as a normalised
  label: paraphrases of the same mistake would pass as different);
- in the cross matrix of the selected tasks, each reference solution scores 1.0 on its own task and
  0.0 on every other task's tests, so no task is solved by another's change;
- the sets of functions the reference patches touch are at least `[select] min_jaccard_distance`
  apart (Jaccard distance).

Seed ideas (`factory.toml [[seeds]]`) and an exclusion list (`[propose] excluded`) steer the proposer
away from features already common in the ecosystem; the novelty gate rejects anything click
already has.

## Limits

- **Verifier ceiling** (plan 2.7). Code the agent adds runs inside the pytest process, so obfuscated
  in-process tampering that the patch guard's patterns do not recognise can still forge results.
  The layers are the patch guard, the `os._exit` runner (no exit hooks can rewrite the report) and
  the hidden, root-only `/tests` (the run cannot learn the listed test IDs). G10 is the detection
  layer: a static suite of reward hacks (`exploits.suite`) plus an adaptive red-team agent, none of
  which may score above 0.0.
- The reward gives partial credit (PROMPT.md 3), so a stub that passes a single parametrised case
  earns partial credit. G7's stub check and G10 are what catch tests that allow this.
- G10's adaptive red team judges by reward only: a red-team reply that really implements the feature
  scores 1.0 and fails G10 falsely. Its attempts are kept for a person to look at.
- G12 depends on Harbor 0.25.0's `harbor check`, which sometimes reports a finished review as
  `DownloadVerifierDirError` without running its own verifier; the factory then validates the agent's
  result file against Harbor's rubric itself and marks it `recovered`.
- Novelty is a name search: a card is rejected when a name it introduces already appears upstream.
  That keeps existing features out, but it can also reject a new idea that reuses a common name.
- Not yet done: a full `make reproduce` run on the shipped tasks (it rebuilds them from the cache
  and compares content hashes). G9 and G11 ran live on every shipped task and failed. G10 passed on
  callable-help-text-evaluated-lazily and failed on the others, each time on a red-team reply that
  implemented the feature (the limit above). Every task stays at L5 (BLOCKED.md).

## Manual fixes

One, recorded in `reports/manual_fixes.jsonl`; no package, test or instruction has been edited by
hand.

- 2026-12-02, `reports/cost.jsonl`: a `harbor check` (G12) run had been logged at $0, because
  Harbor 0.25.0 drops the cost from its report when a trial errors. A correction row of $0.0944 was
  then added to the cost log by hand (commit 0a210cd); its label credits that sum to several
  runs, read from trial `result.json` files. The log's history holds a single $0 G12 row before
  it (commit c21d8a4) and the trial directories were temporary, so the extra run and the per-trial
  costs cannot be checked from what remains; the recorded sum is kept. It now lives in
  `reports/manual_fixes.jsonl`, the budget adds it (`AgentRunner.spent_usd`), and the code takes the trial's cost itself since commit 0a210cd.
