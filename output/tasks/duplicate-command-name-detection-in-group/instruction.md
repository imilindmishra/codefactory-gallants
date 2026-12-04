# Add `on_duplicate` option to `click.Group` for duplicate command names

Today, `Group.add_command(cmd, name=None)` registers a command under `name` (or `cmd.name`) and silently overwrites any command already registered under that name. The `Group.command()` and `Group.group()` decorators register commands through `add_command`. There is currently no way to make a group reject or ignore duplicate registrations.

Add an opt-in keyword argument to `Group.__init__` that controls what happens when a command is registered under a name that is already taken. The default must keep today's behaviour.

## Requirements

- **R1 (NEW).** `Group.__init__` accepts a new keyword argument `on_duplicate: str = "replace"`. The allowed values are `"replace"`, `"error"` and `"ignore"`. Any other value raises `ValueError` at construction time.
  Example: `click.Group(on_duplicate="bogus")` raises `ValueError`.

- **R2 (NEW).** With `on_duplicate="error"`, `add_command` raises `ValueError` with the exact message `Command 'x' is already registered` when a different command is added under a name that is already registered. `x` is the name being registered, which is the explicit `name` argument if given, otherwise `cmd.name`. The existing command stays registered.
  Example: adding `click.Command('a')` twice to `click.Group(on_duplicate='error')` raises `ValueError("Command 'a' is already registered")` on the second call.

- **R3 (NEW).** With `on_duplicate="ignore"`, `add_command` of a different command under an already-registered name does nothing and raises nothing. The first command remains registered under that name.

- **R4 (NEW).** Re-adding the exact same `Command` object (same identity) under the same name is always a no-op and never raises, for all three `on_duplicate` values. The registry is unchanged.

- **R5 (NEW).** Commands registered via the `Group.command()` and `Group.group()` decorators go through the same duplicate check. With `on_duplicate="error"`, decorating a second function that resolves to an already-used command name raises `ValueError("Command 'x' is already registered")`. With `"ignore"`, the first command is kept.

- **R6 (PRESERVED).** With the default `on_duplicate="replace"`, or when it is passed explicitly, `add_command` of a different command under an existing name replaces the earlier command, as it does today. The same applies to the decorators.

- **R7 (PRESERVED).** `add_command` still raises `TypeError("Command has no name.")` when no name can be determined, and it still performs the existing nested-chain check. Registering a command under a new, unused name works as before for every `on_duplicate` value.
