# Accept a callable for `help=` on `Option` and `Argument`

Today `help=` on `click.Option` (and via the decorators, `click.option`) and on `click.Argument` must be a `str` or `None`. A callable is treated as text, so help that is translatable or computed at runtime has to be evaluated when the decorator runs. The change lets `help` be a zero-argument callable returning `str`, evaluated lazily each time help is produced.

`Parameter.__init__` currently cleans the help string and appends the deprecated label at construction time. That cannot work for a callable, because the callable must not be called then. The deprecated label and the `[default: ...]`-style suffixes must be applied to the callable's result when help is rendered.

## Requirements

- **R1 (NEW).** `Option(help=<callable>)` does not call the callable during construction or decoration. This holds even when `deprecated` is set. The callable is called once per `Option.get_help_record(ctx)` call. Two successive `--help` invocations call it twice, and each output shows that invocation's return value.
  Example: a callable returning `f"call {n}"` with an incrementing counter gives `call 1`, then `call 2`.

- **R2 (NEW).** If the callable returns `None`, the option is treated as having no help. `get_help_record` uses an empty description, or only the bracketed extras such as `[default: 3]` if there are any. It must not raise, and it must not render the text `None`.

- **R3 (NEW).** For an `Option` with a callable `help`, the extras that `Option.get_help_record` appends to plain-string help are appended to the callable's returned text in the same format. These are the default, env var, range and required items.
  Example: a callable returning `"Count"` with `default=3` and `show_default=True` yields `Count  [default: 3]`.

- **R4 (NEW).** When `deprecated` is truthy and `help` is a callable, the deprecated label is appended to the callable's result at render time, in the same format used for plain strings (the existing label for `deprecated=True` or a custom message). If the callable returns `None`, the label alone is the help text.

- **R5 (NEW).** `Option.to_info_dict()` and `Argument.to_info_dict()` report in their `"help"` entry the callable's current return value, with the deprecated label appended as in R4 when applicable. The callable is invoked on each `to_info_dict` call, and `None` is reported as `None`.

- **R6 (NEW).** `Argument(help=<callable>)` is accepted. The callable is not called at construction. `Argument.get_help_record(ctx)` still returns a `(metavar, text)` tuple, calls the callable on each invocation, and uses `""` as the text when the callable returns `None`.

- **R7 (PRESERVED).** When `help` is a plain `str` or `None`, behaviour is unchanged. The string is dedented and cleaned as before, and the deprecated label is appended as before. `get_help_record` output and `to_info_dict()["help"]` are the same as before, and `Argument.get_help_record` returns `""` for no help.
