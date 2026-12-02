A change to the Python library `{package}` was implemented, then mutated. The mutant below
passed every test of the task. Decide whether it is EQUIVALENT: no caller following the
instruction could ever observe a difference from the original (same results, same exceptions,
same output, for every input the instruction allows). If any such input behaves differently,
it is NOT equivalent; say which input.

Reply with one JSON object only: {{"equivalent": true or false, "reason": "<one sentence; for
false, the input that tells them apart>"}}

## Instruction
{instruction}

## The mutation (unified diff against the correct implementation)
{diff}
