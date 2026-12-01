"""`factory doctor`: check the host and write reports/env.json."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

START, END = "<!-- doctor:start -->", "<!-- doctor:end -->"


def _run(cmd: list[str]) -> tuple[int, str]:
    """Return (exit code, last output line); 127 when the tool is not installed."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]}: timed out"
    lines = (p.stdout + p.stderr).strip().splitlines()
    return p.returncode, lines[-1].strip() if lines else ""


def _harbor_exe() -> str:
    beside = Path(sys.executable).parent / "harbor"
    return str(beside) if beside.exists() else "harbor"


def collect(root: Path) -> dict:
    config = tomllib.loads((root / "factory.toml").read_text())
    want = config["doctor"]
    checks = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    py = sys.version_info
    add("python", py >= (3, 12), f"{platform.python_version()} (need >= 3.12)")

    rc, out = _run(["git", "--version"])
    add("git", rc == 0, out)

    rc, out = _run(["docker", "info", "--format", "{{.ServerVersion}}"])
    add("docker_daemon", rc == 0, out if rc == 0 else f"daemon not reachable: {out}")

    rc, out = _run(["docker", "buildx", "version"])
    add("docker_buildx", rc == 0, out if rc == 0 else "plugin missing (Harbor no-network needs it)")

    rc, out = _run([_harbor_exe(), "--version"])
    prefix = want["harbor_version_prefix"]
    version = re.search(r"\d+\.\d+\.\d+\S*", out)
    add(
        "harbor",
        rc == 0 and bool(version) and version[0].startswith(prefix),
        f"{version[0] if version else out} (need {prefix}x)",
    )

    free_gb = shutil.disk_usage(root).free / 1e9
    add(
        "disk_space",
        free_gb >= want["min_free_gb"],
        f"{free_gb:.1f} GB free (need {want['min_free_gb']})",
    )

    # Names only: the value of a key is never read into the report.
    api_keys = {
        p["api_key_env"]: bool(os.environ.get(p["api_key_env"]))
        for p in config.get("providers", {}).values()
    }
    return {
        "ok": all(c["ok"] for c in checks),
        "mode": "live" if any(api_keys.values()) else "code-only",
        "checks": checks,
        "api_keys_present": api_keys,
        "platform": platform.platform(),
    }


def update_blocked(blocked: Path, missing: list[dict]) -> None:
    """Keep exactly one doctor section in BLOCKED.md, and none when nothing is missing."""
    text = blocked.read_text() if blocked.exists() else "# BLOCKED\n"
    text = re.sub(rf"\n*{re.escape(START)}.*?{re.escape(END)}\n?", "\n", text, flags=re.S)
    if missing:
        lines = [f"- {c['name']}: {c['detail']}" for c in missing]
        section = [START, "## factory doctor: missing on this host", *lines, END]
        text = text.rstrip("\n") + "\n\n" + "\n".join(section) + "\n"
    blocked.write_text(text)


def run(root: Path) -> int:
    report = collect(root)
    (root / "reports").mkdir(exist_ok=True)
    (root / "reports" / "env.json").write_text(json.dumps(report, indent=2) + "\n")
    for c in report["checks"]:
        print(f"{'ok  ' if c['ok'] else 'FAIL'} {c['name']:<14} {c['detail']}")
    for name, present in report["api_keys_present"].items():
        print(f"{'set ' if present else 'unset'} {name}")
    print(f"mode: {report['mode']}; wrote reports/env.json")
    missing = [c for c in report["checks"] if not c["ok"]]
    update_blocked(root / "BLOCKED.md", missing)
    if missing:
        print(f"DOCTOR: FAIL, {len(missing)} missing, listed in BLOCKED.md")
        return 1
    print("DOCTOR: OK")
    return 0
