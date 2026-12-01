# Line-by-line access to `CliRunner` output

`click.testing.Result` gives a command's captured terminal output as one string,
`Result.output`. Tests that check several lines of output end up splitting it
themselves. Add a property that does it.

## Requirements

- **R1 (NEW).** `Result.output_lines` is a read-only property returning the
  terminal output (the same text as `Result.output`) as a list of lines, each
  without its line ending. For example, if a command echoes `first` and then
  `second`, `result.output_lines == ["first", "second"]`.
- **R2 (NEW).** A newline at the very end of the output does not produce an
  empty last item, and a command that prints nothing gives `[]`. Empty lines in
  the middle of the output are kept as `""`.
- **R3 (PRESERVED).** `Result.output` is unchanged: same type, same text.
