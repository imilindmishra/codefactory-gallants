"""8.2: the README names only make targets and factory commands that exist."""

import importlib.util
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "results_table", REPO / "scripts" / "results_table.py"
)
results_table = importlib.util.module_from_spec(spec)
spec.loader.exec_module(results_table)


def test_every_make_target_the_readme_names_exists():
    readme = (REPO / "README.md").read_text()
    makefile = (REPO / "Makefile").read_text()
    targets = set(re.findall(r"^([a-z][a-z-]*):", makefile, re.M))
    named = set(re.findall(r"`make ([a-z][a-z-]*)", readme))
    assert named and named <= targets, named - targets


def test_the_results_tables_match_the_evidence():
    readme = (REPO / "README.md").read_text()
    assert results_table.blocks(results_table.section(readme)) == results_table.tables(REPO)


def test_every_factory_command_the_readme_names_exists():
    readme = (REPO / "README.md").read_text()
    table = readme.split("The `factory` CLI", 1)[1]
    named = set()
    for cell in re.findall(r"^\| ([^|]+) \|", table, re.M):
        named |= set(re.findall(r"`([a-z0-9]+)", cell))
    commands = set(
        re.findall(r"add_parser\(\s*\"([a-z0-9]+)\"", (REPO / "factory" / "cli.py").read_text())
    )
    assert named and named <= commands, named - commands
