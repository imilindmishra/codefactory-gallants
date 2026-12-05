# BLOCKED

Items that failed three attempts, or that need something only a human can provide (an external prerequisite), with what was tried and what is needed. A missing model API key is not a blocker; those items are marked `needs-key` in `IMPLEMENTATION_PLAN.md`.

## Budget reached (FACTORY_BUDGET_USD)
- First: paid model calls stopped at 24.68 USD (budget 25.00) during `factory generate --tasks 5` (commit 6172d65), with 2 of 5 tasks shipped. PROMPT.md rule 6: stop paid calls and record it here.
- 4-5 Dec 2026: the human raised FACTORY_BUDGET_USD. The run at 4cdbbe6 (budget 150, `[propose] rounds` 10, `[generate] workers` 4) printed `GENERATE: OK 5/5 tasks`, all L5, committed in 4f7849a. With no API key, `make verify` prints `FACTORY_VERIFY: PASS tasks=5 min_level=L5`, here and in a fresh clone (IMPLEMENTATION_PLAN.md 5.2, 6.2, 7.1a).
- Live G9, G10 and G11 then ran on the five tasks (budget 200, evidence in 6251260) and all failed, so each task stays L5 (L6 needs G9 and G10; G11 is a badge).
- `reports/cost.jsonl` totals 89.58 USD plus 0.09 USD in `reports/manual_fixes.jsonl` (89.67 USD).
- Still open (`blocked` in IMPLEMENTATION_PLAN.md):
  - 7.3 G11: claude-code and terminus-2 install software in the task container during setup, and the packages set `network_mode = "no-network"`, so no agent started. Needed: a human choice of offline agent setup (a package or factory change).
  - 7.4 G9: agent C met 24 of the 28 ablated requirements without being told them. Needed: specs regenerated with G9 in the loop (a factory change and a paid run).
  - 7.6 G10 adaptive: the red team's second reply was empty on every task, and again on a rerun, so no adaptive record exists. Needed: another red-team model or prompt (a factory change).
- Also open: `determinism._run_test_sh` runs `docker run` with no timeout; during the runs, G6 wrong-patch test runs that hung for over 5 minutes above 1 GiB were stopped by a watchdog script (a stopped run grades like one the memory limit kills: no junit, no reward). `make reproduce` (optional in HANDOFF.md) was not run. The walkthrough video and the submission form are the human's.
- 5 Dec 2026, night (`SPRINT.md`, `STATUS.md`): the factory changes above were made and the five tasks rebuilt on the final factory, all still L5. 7.3: G11 now ran on all five (agent-install hosts allowed during trials only) and fails its three-tries rule after one try each. 7.4: the new G9 repair step raised one task from 1 to 2 needed requirements; G9 still fails on all five. 7.6: the red team now runs on Claude Sonnet 5 (Sonnet 5.5's cyber filter had blocked its second reply); G10 passes on one task and fails on four, each time on a reply that built the feature. Every gate container now has a time limit and a memory cap. `reports/cost.jsonl` and `reports/manual_fixes.jsonl` now total 93.68 USD; zod's own log totals 12.74 USD.
