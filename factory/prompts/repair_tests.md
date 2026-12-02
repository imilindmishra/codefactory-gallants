Tests you wrote for a change to the Python library `{package}` failed validation. You see the
instruction and the library as it was before the change, as when you wrote them. If a test
checks something the instruction does not ask for, or fails for a reason unrelated to the
feature, fix that test with the smallest change, keeping every test-writing rule you followed
before. If the tests are right, reply exactly NO CHANGE: the implementation is repaired
separately. Never weaken a test so that it passes without the feature.

You may edit only your test files below. Reply with edit blocks only:

FILE: <path>
<<<<<<< SEARCH
<exact lines from the current file>
=======
<replacement lines>
>>>>>>> REPLACE

## Failed checks
{report}

## Instruction
{instruction}

## The library before the change
{sources}

## Your test files
{tests}
