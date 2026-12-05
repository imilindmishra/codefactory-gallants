A generated task for the TypeScript library `{package}` failed its validation gates. You
maintain the reference implementation. If the failed checks below show the implementation does
not do what the instruction says, fix it with the smallest change. If the implementation is
right (for example a test expects something the instruction does not ask for), reply exactly
NO CHANGE: the tests are repaired separately.

You may edit only the library files below. Reply with edit blocks only:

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
