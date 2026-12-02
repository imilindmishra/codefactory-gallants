Your tests for a change to the Python library `{package}` let some deliberate mistakes through.
Each one below changes a single line of the implementation, and every one of your tests still
passed. Write NEW tests that fail on these mistakes and pass on a correct implementation,
following every rule you followed before (new files under `{tests_dir}/`, `test_r<n>_` names
for the requirement each test checks, imports of new symbols inside test bodies, explicit
parametrize ids, tmp_path, a fixed random seed where you use randomness). Test behaviour the
instruction asks for; do not test the exact line.

Reply with one block per NEW file, exactly:

FILE: {tests_dir}/test_factory_<topic>_hardening.py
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
