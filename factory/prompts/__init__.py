from __future__ import annotations

from pathlib import Path
from types import ModuleType

DIR = Path(__file__).resolve().parent


def path(adapter: ModuleType, name: str) -> Path:
    variant = getattr(adapter, "PROMPT_VARIANT", None)
    if variant and (DIR / variant / f"{name}.md").is_file():
        return DIR / variant / f"{name}.md"
    return DIR / f"{name}.md"
