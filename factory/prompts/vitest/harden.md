Your tests for a change to the TypeScript library `{package}` let some deliberate mistakes
through. Each one below changes a single line of the implementation, and every one of your
tests still passed. Write NEW tests that fail on these mistakes and pass on a correct
implementation, following every rule you followed before (new files under `{tests_dir}/`,
top-level `test(...)` calls with unique literal titles starting `r<n> ` for the requirement
each test checks, new API reached through a value typed `any`, no `.each`, a seeded generator
where you use randomness, no console output and no snapshots). Test behaviour the instruction
asks for; do not test the exact line.

Reply with one block per NEW file, exactly:

FILE: {tests_dir}/factory-<topic>-hardening.test.ts
<<<<<<< CONTENT
<the whole file>
>>>>>>> END

## Mistakes your tests missed
{survivors}

## Instruction
{instruction}

## The library before the change
{sources}

## Your current test files
{tests}
