# BLOCKED

Items that failed three attempts, or that need something only a human can provide (an external prerequisite), with what was tried and what is needed. A missing model API key is not a blocker; those items are marked `needs-key` in `IMPLEMENTATION_PLAN.md`.

## Budget reached (FACTORY_BUDGET_USD)
- Paid model calls stopped at 24.68 USD (budget 25.00) during the final `factory generate --tasks 5` (commit f981b44); `reports/cost.jsonl` totals 24.58 USD plus 0.09 USD in `reports/manual_fixes.jsonl`. PROMPT.md rule 6: stop paid calls and record it here. No further paid call was made.
- Shipped: 2 of 5 tasks, both L5 (group-command-listing-order, strict-default-map-validation-by-dotted-path).
- Blocked by it (`blocked` in IMPLEMENTATION_PLAN.md): 5.2 (three more tasks), 6.2 (the verify PASS line for five tasks), 7.1a (G8 on the three missing tasks; it passed on both shipped), 7.3 (G11 with real agents), 7.4 (G9 with agent C), 7.6 (G10 adaptive red team).
- Needed: a human raises FACTORY_BUDGET_USD (about 15-20 USD more at this run's yield) and reruns `factory generate --tasks 5`, then the live gates on the shipped tasks.
