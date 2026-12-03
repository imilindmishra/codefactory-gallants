# Optional registration-order listing for `Group` subcommands

Today `click.core.Group.list_commands` always returns `sorted(self.commands)`. The help "Commands" section and shell completion therefore list subcommands alphabetically, whatever order they were registered in. `CommandCollection.list_commands` likewise returns the sorted union of its own commands and those of its sources. Authors who want a deliberate order, such as the most common commands first, cannot get one.

Add a `sort_commands` option to `Group` that lets a group keep registration order. Alphabetical order stays the default. `CommandCollection` must respect the option when it merges commands from several sources.

## Requirements

- **R1 (NEW).** `click.Group.__init__` accepts a keyword parameter `sort_commands: bool = True`. It is also accepted through `@click.group(...)` and `Group.group(...)`, which forward keyword arguments to the class. The value is stored as the public attribute `sort_commands`.
  Example: `@click.group(sort_commands=False)` produces a group whose `.sort_commands` is `False`.

- **R2 (NEW).** When `sort_commands=False`, `Group.list_commands(ctx)` returns the command names in the order they were registered. This covers `commands=` passed to the constructor, `add_command`, and the `@group.command()` / `@group.group()` decorators, in call order. Names are not sorted.
  Example: registering `zebra` then `apple` gives `["zebra", "apple"]`.

- **R3 (NEW).** With `sort_commands=False`, the "Commands" section of `--help` output (written to stdout) lists subcommands in registration order. Hidden commands remain omitted.

- **R4 (NEW).** With `sort_commands=False`, shell completion candidates for subcommand names are produced in registration order, filtered by the incomplete prefix as before.

- **R5 (NEW).** `CommandCollection` accepts `sort_commands` like any `Group`. With `sort_commands=False`, its `list_commands(ctx)` returns the de-duplicated union of names in first-seen order. The collection's own `commands` come first. Then each entry of `sources` is visited in order, using that source's `list_commands(ctx)` order. A name that appears more than once is listed once, at its first position.
  Example: if the collection has no own commands and its sources list `["b", "a"]` and `["c", "a"]`, the result is `["b", "a", "c"]`.

- **R6 (NEW).** The collection's own `sort_commands` value decides the ordering of the merged result, whatever setting its sources have. If a source group has `sort_commands=False` but the collection uses the default `True`, the merged list is alphabetical. If the collection has `sort_commands=False` but a source has `True`, the collection's first-seen order applies.

- **R7 (PRESERVED).** When `sort_commands` is not passed, or is `True`, `Group.list_commands` returns `sorted(self.commands)`. The help "Commands" section and shell completion are alphabetical as they are today.

- **R8 (PRESERVED).** With the default setting, `CommandCollection.list_commands` returns the sorted, de-duplicated union of its own command names and those of all its sources.
