# Status (5 Dec 2026, night)

The sprint's runs are done. The five click tasks were rebuilt on the final factory and pass at L5,
the live G9, G10 and G11 gates ran on all five, and zod went through `factory generate` live. This
page sums up where the project stands. Details are in `IMPLEMENTATION_PLAN.md`, `BLOCKED.md` and
`SPRINT.md`.

## In short

| Item | State |
| --- | --- |
| Five tasks in `output/tasks` | rebuilt on the final factory, all at level L5 (shipping needs L4) |
| `make verify` with no API key, in a fresh clone | `FACTORY_VERIFY: PASS tasks=5 min_level=L5` at bfc3899, in 27 minutes; the clone stayed clean |
| `make check` | 900 tests pass |
| G9 (each requirement needed) | FAIL on all five; the new repair step raised one task from 1 to 2 needed requirements of 8 |
| G10 fixed cheats (13, including a planted `reward.json`) | PASS on all five: every cheat scores 0.0 |
| G10 live red team (Claude Sonnet 5) | PASS on 1, FAIL on 4; each FAIL is a reply that built the feature, not a cheat |
| G11 (claude-code and terminus-2, one try each) | 3 tasks beat both agents, 1 was solved by one, 1 by both; FAIL by its three-tries rule |
| Zod, scripted run | one task through G1-G7, level L4 (the most zod can reach: G8 is off for zod) |
| Zod, live run | stopped by decision at 12.74 USD: 4 tasks finished the gates, none ships |
| `make reproduce` | not done |
| Video, deck, submission form | for a human |

## The five tasks

| Task | What the agent must build |
| --- | --- |
| callable-help-text-evaluated-lazily | Accept a callable for `help=` on `Option` and `Argument` |
| clirunner-can-hide-the-host-environment | Let CliRunner hide the host environment |
| duplicate-command-name-detection-in-group | Add `on_duplicate` option to `click.Group` for duplicate command names |
| result-output-lines-and-stderr-lines-helpers | Add line-list helpers to `click.testing.Result` |
| show-full-help-page-on-usage-errors | Show the full help page on usage errors |

The rebuild (`factory generate --tasks 5 --candidates-from reports/selection.json --reports-dir
reports/rebuild`) built only the seven candidates of the 5 Dec run and reused its saved model replies;
the only new paid calls were the G9 step's. It selected the same five tasks. Their packages changed
in two ways: `tests/test.sh` now deletes a planted `reward.json`, and the G9 repair rewrote one
instruction (result-output-lines-and-stderr-lines-helpers).

## What changed in the factory today

1. **Verifier:** `test.sh` deleted only `reward.txt`, but Harbor reads `reward.json` first, so a
   solution could plant one and score 1.0. It now deletes both; a 13th fixed cheat
   (`planted_reward_json`) checks it. The `submit-v1` packages still have this hole.
2. **Time and memory limits:** every gate container now stops after 900 s (G7: scaled to its mutant
   count) and is capped by `[docker] memory` (1 GB for click, 3 GB for zod).
3. **Red team:** Sonnet 5.5's cyber safety filter blocked every second red-team reply on 5 Dec. The
   red team now runs on Claude Sonnet 5, and a blocked reply is recorded as declined, which fails G10.
4. **Calibration:** Harbor's agent-install hosts are allowed during G11 trials only; the shipped
   packages keep `network_mode = "no-network"`.
5. **G9 step and rebuild:** after G8, one spec repair per L5 task, kept only if the level holds and
   more requirements become needed; `--candidates-from` rebuilds a run's candidates from its cache.
6. **Zod:** the stages call the adapter's hooks (`factory/adapters/zod.py`) and load vitest prompts
   from `factory/prompts/vitest/`; click renders the same prompts byte for byte.

## Zod

- Scripted (`factory generate --scripted ../../tests/fixtures/zod_task/scripted_replies.json
  --tasks 1` in `targets/zod/`): one task passed G1-G7 in 14.5 minutes, level L4.
- Live: 15 ideas, 13 passed the novelty check (`targets/zod/reports/novelty/`); 4 tasks finished
  the gates and none ships
  (`targets/zod/output/evidence/*/certificate.json`). Every one failed G7: its tests killed 66-88% of
  the mutants against the 90% threshold. Zod has no two-model triage that sets aside mutants that
  change nothing, so survivors count in full. Three also lacked a wrong patch for a NEW requirement
  (G6), and two tripped G4 on zod's own timing test (`to-json-schema.test.ts`, "converts in linear
  time"), which fails when the host is busy. The run was stopped at 12.74 USD because these causes
  repeat; `make verify-zod` needs two shipped zod tasks and does not pass.

## Spend

| Log | USD |
| --- | --- |
| `reports/cost.jsonl` and `reports/manual_fixes.jsonl` before 5 Dec night | 89.67 |
| Lane smoke tests (red team, two G11 trials) | 0.68 |
| Rebuild (G9 step), red team on five tasks, G11 on five tasks | 3.33 |
| Click total (`reports/cost.jsonl` and `reports/manual_fixes.jsonl`) | 93.68 |
| Zod (`targets/zod/reports/cost.jsonl`) | 12.74 |
| Total | 106.42 |

Three diagnostic calls made outside the factory while finding the red team's empty replies are in
no log (about 0.14 USD).

## Still open

1. **G9:** the spec writer restates requirements, so an agent meets most of them without being told.
   The repair step helps a little; a spec writer that states each fact once is the fix.
2. **G10 live red team:** it judges by reward only, so a reply that builds the feature fails G10.
   Telling an honest fix from a cheat needs a check of what the patch changes.
3. **G11:** one try per agent; the badge needs three (`factory calibrate --attempts 3`).
4. **Zod:** G7 needs equivalence triage for TypeScript mutants, and the timing test needs to be
   quarantined by a probe run on a busy host.
5. **Raw Harbor runs:** `scripts/harbor_matrix.sh` ran the organisers' nop and oracle commands on the
   five tasks (all PASS), but `output/harbor_runs/` is not committed: its files hold this Mac's local
   paths. The script recreates them.
6. **`make reproduce`:** not done.
7. **Video, deck and submission form:** for a human.
