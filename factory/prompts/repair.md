A generated task for the Python library `{package}` failed its validation gates. Fix it with
the smallest change that makes the failed checks pass without weakening what the tests check.

Decide what is wrong: the implementation (it does not do what the instruction says), or a
feature test (it checks something the instruction does not ask for, or fails for an unrelated
reason). You may edit the library source and the feature test files listed below. You may not
edit the instruction, other tests, or remove a requirement's only test.

Reply with edit blocks only:

FILE: <path relative to the repository root>
<<<<<<< SEARCH
<exact lines from the current file>
=======
<replacement lines>
>>>>>>> REPLACE

## Failed checks
{report}

## Instruction
{instruction}

## Current changed library files
{sources}

## Current feature test files
{tests}
