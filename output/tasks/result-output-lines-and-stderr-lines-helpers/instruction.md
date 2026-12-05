# Add line-list helpers to `click.testing.Result`

`click.testing.Result` currently exposes the captured text only as whole strings through `output`, `stdout` and `stderr`. Callers have to do their own line splitting, and newline differences can leak into their assertions. This change adds read-only convenience properties on `Result` that return captured text as lists of lines.

## Requirements

- **R1 (NEW).** `Result.output_lines` is a property returning `list[str]`: the text of `Result.output` split into lines on `"\n"`.
  Example: output `"a\nb"` gives `["a", "b"]`.
- **R2 (NEW).** `Result.stdout_lines` is a property returning `list[str]`, built from the text of `Result.stdout`.
- **R3 (NEW).** `Result.stderr_lines` is a property returning `list[str]`, built from the text of `Result.stderr`.
- **R4 (NEW).** When the text ends with a newline, the empty final element that this produces is dropped. Only one such element is dropped, however many newlines end the text.
  Example: text `"a\n\n"` gives `["a", ""]`, and text `"\n"` gives `[""]`.
- **R5 (NEW).** Empty text gives an empty list `[]`, not `[""]`.
- **R6 (NEW).** Blank lines in the interior of the text are preserved as empty strings.
  Example: a command that does `click.echo('a\n\nb')` gives `output_lines == ["a", "", "b"]`.
- **R7 (NEW).** Line endings are normalised, so `"\r\n"` never leaves a stray `"\r"` at the end of any returned element.
  Example: raw output bytes `b"a\r\nb\r\n"` give `["a", "b"]`.
- **R8 (NEW).** If accessing `Result.stderr` raises an error because stderr was not captured, accessing `Result.stderr_lines` raises the same exception type (`ValueError`) with the same message. It must not return an empty list or swallow the error.
- **R9 (PRESERVED).** The existing `Result.output`, `Result.stdout` and `Result.stderr` properties keep returning whole `str` values with the same content and `"\r\n"` → `"\n"` normalisation as before. The same applies to `output_bytes`, `stdout_bytes` and `stderr_bytes`.
