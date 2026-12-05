# Show the full help page on usage errors

Today, `click.exceptions.UsageError.show` writes the context's usage line, a `Try '<cmd> --help' for help.` hint (when the command has a help option), and `Error: <message>` to stderr. Users of CLIs with many options often want the whole help page shown when they make a mistake, instead of only a usage line and a hint.

Add an opt-in context setting named `help_on_error`, passed via `context_settings={'help_on_error': True}` or as a `Context` constructor keyword. When it is enabled, `UsageError.show` prints the full help page of the context that raised the error, followed by the error message. The setting applies to `UsageError` and its subclasses, such as `BadParameter`, `MissingParameter`, `NoSuchOption` and `BadOptionUsage`. When the setting is off, the output must not change.

## Requirements

- **R1 (NEW).** `click.Context.__init__` accepts a new keyword argument `help_on_error: bool | None = None`. The resolved value is stored on the context as the attribute `help_on_error`. A context created with no argument and no parent has `help_on_error` equal to `False`. It can also be set through `context_settings={'help_on_error': True}` on a command or group.

- **R2 (NEW).** When `ctx.help_on_error` is true and a `UsageError` that has a context is shown, `UsageError.show` writes to the target file, which is stderr by default, the following, in order:
  1. the text returned by `ctx.get_help()`,
  2. a blank line,
  3. `Error: <message>`.

  The usage line and the `Try '... --help' for help.` hint are not printed. Nothing is written to stdout.
  Example: with `--n` as an int option, invoking `['--n', 'x']` prints the help page, a blank line, then `Error: Invalid value for '--n': 'x' is not a valid integer.`

- **R3 (NEW).** `help_on_error` is inherited by child contexts. If `help_on_error` is not given for a child context, it takes the parent's value. An explicit value passed to the child, including `False`, overrides the parent's.

- **R4 (NEW).** The help text shown is the help of `UsageError.ctx`, the context that raised the error. An error raised while parsing a subcommand's arguments therefore shows the subcommand's help, with the full command path in its usage line. An error raised by the parent group shows the group's help.

- **R5 (NEW).** The behaviour in R2 applies to the subclasses of `UsageError`: `BadParameter`, `MissingParameter`, `NoSuchOption` and `BadOptionUsage`. It also applies to a `UsageError` raised directly by user code with `ctx=` given.

- **R6 (PRESERVED).** The process exit code for usage errors stays 2 when `help_on_error` is enabled. `UsageError.exit_code` is unchanged.

- **R7 (PRESERVED).** When `help_on_error` is false or unset, `UsageError.show` output is exactly as before. It prints the usage line, the `Try '<command> --help' for help.` hint when a help option exists, and `Error: <message>`, all to stderr.

- **R8 (PRESERVED).** A `UsageError` with no context (`ctx=None`) prints only `Error: <message>` to the target file. This holds regardless of any setting.
