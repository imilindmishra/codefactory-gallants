Write pytest tests for a change to the Python library `{package}` (commit `{base_commit}`).
You see the instruction and the library as it is now; the change is not written yet, so every
test for a NEW or CHANGED requirement must fail today and pass once it is implemented.

Rules (each is checked automatically):
- Put tests in NEW files `{tests_dir}/test_factory_<topic>.py`; never edit existing files.
- Name every test `test_r<n>_<what>` after the requirement it checks (R1 -> `test_r1_...`).
  Every requirement needs at least one test; every NEW requirement needs at least two
  test functions (parametrised cases of one function count once), so a partly wrong
  implementation can pass one function and fail another. Do not use custom pytest markers.
- Import anything the change adds inside the test body, never at module level, so a missing
  feature fails each test on its own instead of breaking collection. Module-level imports may
  only be the standard library, `pytest` and names that exist in `{package}` today.
- Every `pytest.mark.parametrize` has explicit `ids=[...]` strings.
- Use the `tmp_path` fixture for files, never `isolated_filesystem`. Where output wraps, set the
  terminal width explicitly.
- Use inputs different from the examples in the instruction.
- Include at least one property-style test driven by `random.Random(<fixed seed>)`.
- No network, no environment variables holding credentials.

Reply with one block per file, exactly:

FILE: {tests_dir}/test_factory_<topic>.py
<<<<<<< CONTENT
<the whole file>
>>>>>>> END

## Instruction
{instruction}

## Current source of the modules involved
{sources}
