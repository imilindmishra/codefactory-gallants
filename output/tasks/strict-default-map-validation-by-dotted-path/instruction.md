# Strict `default_map` validation by dotted path

Today, any key in `Context.default_map` that matches neither a parameter nor a subcommand is silently ignored. A typo in a default map built from a config file, such as `colour` instead of `color`, never surfaces. Add an opt-in strict mode to `click.core.Context` that reports such keys as usage errors.

The mode is a new `Context` constructor argument, so it can also be set through `context_settings` on a command or group. Validation runs per context, once that context's parameters have been processed. A nested subcommand's map is therefore checked only when that subcommand's own context is created, so lazily loaded groups keep working.

## Requirements

- **R1 (NEW).** `Context.__init__` accepts a keyword argument `strict_default_map: bool = False`, stored as a public attribute `Context.strict_default_map`. It is also accepted through `context_settings`, and through `make_context` and `main` keyword arguments (for example `CliRunner().invoke(cmd, ..., strict_default_map=True)`).

- **R2 (NEW).** When `strict_default_map` is true and a command's parameters have been processed, any key in that context's `default_map` that is not the `name` of one of the command's parameters raises `click.UsageError`. For a `Group`, a key that is the name of one of its subcommands is also valid. The error is reported like other usage errors: usage text and message on stderr, exit code 2.

- **R3 (NEW).** The error message names the offending key by its dotted path from the root `default_map`. The path is built from the subcommand names leading to the context, and the root command's own name is not included. For example, an unknown key `colour` in the map for subcommand `sub` of the root group gives `Unknown default_map key 'sub.colour'`. An unknown key directly in the root map gives `Unknown default_map key 'colour'`.

- **R4 (NEW).** A child context inherits `strict_default_map` from its parent when it is not given explicitly. Strictness set on the root group therefore applies to the subcommand contexts created during invocation. For example, invoking the group with `['sub']`, `default_map={'sub': {'colour': 'x'}}` and `strict_default_map=True` exits with code 2 because of `sub.colour`.

- **R5 (NEW).** Nested subcommand maps are not validated eagerly when the root context is finished. Unknown keys inside `default_map['sub']` are detected only when the context for `sub` is created and its parameters are processed. If `sub` is never invoked, its inner keys are never checked, and no subcommand beyond the ones being invoked has to be loaded or resolved for validation to work. The root's key `sub` itself counts as valid because it names a subcommand.

- **R6 (PRESERVED).** With `strict_default_map` false, which is the default, unknown keys in `default_map` are silently ignored at every level, as they are today.

- **R7 (PRESERVED).** Existing `default_map` behaviour is unchanged. Keys that match parameters still supply their default values, and a subcommand's map is still looked up from the parent's map by the subcommand's `info_name`. This holds whether or not strict mode is on, as long as there are no unknown keys.
