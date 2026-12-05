"""How the pipeline invokes a repository's test runner.

pytest unless the adapter overrides a hook (plan 9.1: a second ecosystem). Every hook returns
argv words; callers that build shell text pass values already quoted for the shell (`"$OUT"`).
The image, probe, packager, gates G1-G7, testgen and solve go through here (plan 9.3).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from fnmatch import fnmatch
from types import ModuleType


def run_args(
    adapter: ModuleType,
    junit: str,
    targets: Sequence[str] = (),
    config: str | None = None,
    rootdir: str | None = None,
) -> list[str]:
    """Words after the test command: write JUnit XML to junit, run targets (default: all).
    config/rootdir: the pristine config copy the verifier uses (None: the checkout's own)."""
    if hasattr(adapter, "run_args"):
        return adapter.run_args(junit, targets, config, rootdir)
    cfg = ["-c", config, "--rootdir", rootdir] if config else []
    return [*cfg, "--continue-on-collection-errors", f"--junitxml={junit}", *targets]


def collect_cmd(
    adapter: ModuleType,
    targets: Sequence[str] = (),
    config: str | None = None,
    rootdir: str | None = None,
) -> list[str]:
    """A command whose stdout parse_collected turns into test IDs."""
    if hasattr(adapter, "collect_cmd"):
        return adapter.collect_cmd(targets, config, rootdir)
    cfg = ["-c", config, "--rootdir", rootdir] if config else []
    return [*adapter.TEST_CMD, *cfg, "--collect-only", "-q", *targets]


def parse_collected(adapter: ModuleType, stdout: str, workdir: str) -> list[str]:
    if hasattr(adapter, "parse_collected"):
        return adapter.parse_collected(stdout, workdir)
    return [line for line in stdout.splitlines() if "::" in line]


def select_args(adapter: ModuleType, nodeid: str) -> list[str]:
    """Words that make the test command run only this test."""
    if hasattr(adapter, "select_args"):
        return adapter.select_args(nodeid)
    return [nodeid]


def python(adapter: ModuleType) -> str:
    """The interpreter in the image that runs the grader (reward.py, patch_guard.py)."""
    return getattr(adapter, "PYTHON", "python")


def feature_suffix(adapter: ModuleType) -> str:
    return getattr(adapter, "FEATURE_SUFFIX", ".py")


def source_suffix(adapter: ModuleType) -> str:
    return getattr(adapter, "SOURCE_SUFFIX", ".py")


def module_files(adapter: ModuleType, paths: Iterable[str]) -> list[str]:
    if hasattr(adapter, "module_files"):
        return adapter.module_files(paths)
    prefix = adapter.SOURCE_DIR.rstrip("/") + "/"
    suffix = source_suffix(adapter)
    return [p for p in paths if p.startswith(prefix) and p.endswith(suffix)]


def code_fence(adapter: ModuleType) -> str:
    return getattr(adapter, "CODE_FENCE", "python")


def source_limit(adapter: ModuleType) -> int:
    return getattr(adapter, "SOURCE_LIMIT", 60_000)


def doc_suffixes(adapter: ModuleType) -> tuple[str, ...]:
    return tuple(getattr(adapter, "DOC_SUFFIXES", (".md", ".rst", ".txt", ".py")))


def text_suffixes(adapter: ModuleType) -> tuple[str, ...]:
    default = (".py", ".md", ".rst", ".txt", ".toml", ".cfg")
    return tuple(getattr(adapter, "TEXT_SUFFIXES", default))


def solve_targets(adapter: ModuleType) -> tuple[str, ...]:
    return tuple(getattr(adapter, "SOLVE_TARGETS", ()))


def pristine_extra(adapter: ModuleType) -> tuple[str, ...]:
    """Files outside TESTS_DIR the verifier restores too (runner config the tests load)."""
    return tuple(getattr(adapter, "PRISTINE_EXTRA", ()))


def protected(adapter: ModuleType) -> tuple[str, ...]:
    """Paths the agent's patch never carries (installed dependencies): a directory, or a
    pattern ending in /* for directories at any depth."""
    return tuple(getattr(adapter, "PROTECTED", (adapter.VENV_BIN.split("/", 1)[0],)))


def is_protected(protected: Sequence[str], path: str) -> bool:
    """path (relative to the workdir) lies under one of protected()'s entries."""
    return any(
        fnmatch(path, p) if p.endswith("/*") else path == p or path.startswith(p + "/")
        for p in protected
    )


def order_env(adapter: ModuleType, seed: int) -> dict[str, str]:
    """Environment that makes the graded run (the package's own test.sh, unchanged) use random
    order with this seed and record the G4 effects; only the validation image honours it.
    pytest: the order flags and the effects plugin through PYTEST_ADDOPTS."""
    if hasattr(adapter, "order_env"):
        return adapter.order_env(seed)
    order = " ".join(a.format(seed=seed) for a in adapter.RANDOM_ORDER_ARGS)
    return {"PYTEST_ADDOPTS": f"{order} -p factory_g4_effects"}
