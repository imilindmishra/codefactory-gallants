An independent coding agent was given only the instruction below and failed the task's hidden
tests three times. Decide why, from the instruction, its last patch and the failures.

- ambiguous_spec: the instruction allows the agent's behaviour; the tests demand one reading of it.
- over_strict_test: the tests check something the instruction does not ask for (formatting,
  internals, an exact message) and a correct implementation could fail them.
- solver_error: the instruction is clear and the agent's patch is simply wrong.

Reply with one JSON object only: {{"class": "<one of: {classes}>", "reason": "<one sentence>"}}

## Instruction
{instruction}

## The agent's last patch
{patch}

## What failed
{failing}
