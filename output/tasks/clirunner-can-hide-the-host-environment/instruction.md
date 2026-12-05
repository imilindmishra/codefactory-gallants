# Let CliRunner hide the host environment

`click.testing.CliRunner.invoke` and `CliRunner.isolation` currently apply `env` overrides (set at runner level and per call) on top of the real `os.environ`. Tests that depend on envvar-driven options can therefore be influenced by variables set on the developer's or CI machine. Today there is no way to run a command with an environment that contains only the variables the test supplies.

Add an opt-in switch on `CliRunner` that makes the environment seen by the command contain only the variables the runner and the call supply. The host environment must still be restored exactly once the invocation ends.

## Requirements

- **R1 (NEW).** `CliRunner.__init__` accepts a new keyword parameter `inherit_env: bool = True`. When it is `False`, then during `invoke` (and during `isolation`) `os.environ` contains no host variables. It contains only the entries from the runner's `env` and the per-call `env`. Example: with `FOO=host` set on the host, `CliRunner(inherit_env=False).invoke(c)` where `c` echoes `os.environ.get("FOO", "none")` outputs `none`.

- **R2 (NEW).** When `inherit_env=False`, per-call `env` values override runner-level `env` values for the same key. For example, with runner `env={"A": "1"}` and a call `env={"A": "2"}`, the command sees `A == "2"`.

- **R3 (NEW).** When `inherit_env=False`, any key whose value is `None` in the runner-level or per-call `env` is omitted from `os.environ`, even if the host has that variable. A per-call `None` also removes a key set by the runner-level `env`.

- **R4 (NEW).** When `inherit_env=False`, after `invoke` or `isolation` finishes, `os.environ` is restored to exactly its pre-call contents. Variables that were set before are back with their original values, and keys that the command added during the run are removed. This also holds when the command raises an exception, including when `catch_exceptions=False` lets the exception propagate out of `invoke`.

- **R5 (PRESERVED).** With the default `inherit_env=True`, `invoke` and `isolation` behave as they do now. Host variables remain visible, `env` entries are applied on top of `os.environ`, and `None` values delete the variable for the duration of the call. The prior values are restored afterwards.

- **R6 (PRESERVED).** `CliRunner.make_env(overrides)` continues to return the merged mapping of the runner's `env` and `overrides`, with the overrides taking precedence, for callers that use it directly.
