# Add line-list helpers to `click.testing.Result`

`click.testing.Result` currently exposes the captured text only as whole strings through `output`, `stdout` and `stderr`. Callers have to do their own `.splitlines()`, and newline differences (`\r\n` on Windows) can leak into their assertions. This change adds three read-only convenience properties that return the captured text as a list of lines.

## Requirements

- **R1 (NEW).** `Result.output_lines` is a property returning `list[str]`: the text of `Result.output` split into lines on `"\n"`.
  Example: output `"a\nb\n"` gives `["a", "b"]`.
- **R2 (NEW).** `Result.stdout_lines` is a property returning `list[str]`: the text of `Result.stdout` split into lines in the same way as R1.
- **R3 (NEW).** `Result.stderr_lines` is a property returning `list[str]`: the text of `Result.stderr` split into lines in the same way as R1.
- **R4 (NEW).** Exactly one trailing empty element, which comes from a final newline, is dropped. Only one is dropped.
  Example: text `"a\n\n"` gives `["a", ""]`, and text `"\n"` gives `[""]`.
- **R5 (NEW).** Empty text gives an empty list `[]` for all three properties, not `[""]`.
- **R6 (NEW).** Interior blank lines are preserved.
  Example: a command that does `click.echo('a\n\nb')` gives `output_lines == ["a", "", "b"]`.
- **R7 (NEW).** Line endings are normalised, so `"\r\n"` never leaves a stray `"\r"` at the end of any returned element.
  Example: raw output bytes `b"a\r\nb\r\n"` give `["a", "b"]`.
- **R8 (NEW).** If accessing `Result.stderr` raises an error because stderr was not captured, `Result.stderr_lines` raises the same exception type (`ValueError`) with the same message. It must not return an empty list or swallow the error.
- **R9 (PRESERVED).** The existing `Result.output`, `Result.stdout` and `Result.stderr` properties keep returning whole `str` values with the same content and `"\r\n"` → `"\n"` normalisation as before. The same applies to `output_bytes`, `stdout_bytes` and `stderr_bytes`.
