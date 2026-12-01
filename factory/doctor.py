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

from factory import harbor

START, END = "<!-- doctor:start -->", "<!-- doctor:end -->"


def _run(cmd: list[str]) -> tuple[int, str]:
    """Return (exit code, last line); 127 when the tool is not installed.

    The line comes from stdout on success, so a stray stderr warning never stands in for a
    version; on failure it comes from stderr, which is where the reason is.
    """
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]}: timed out"
    text = p.stdout if p.returncode == 0 else (p.stderr or p.stdout)
    lines = text.strip().splitlines()
    return p.returncode, lines[-1].strip() if lines else ""


def _free_gb(path: Path) -> float:
    """Free space on the filesystem holding path, from its nearest existing ancestor."""
    for candidate in (path, *path.parents):
        try:
            return shutil.disk_usage(candidate).free / 1e9
        except OSError:
            continue
    raise OSError(f"no readable ancestor of {path}")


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
    # Older clients exit 0 with an empty answer when the daemon is down.
    daemon_up = rc == 0 and bool(out)
    add("docker_daemon", daemon_up, out if daemon_up else f"daemon not reachable: {out or 'empty'}")

    rc, out = _run(["docker", "buildx", "version"])
    add("docker_buildx", rc == 0, out if rc == 0 else "plugin missing (Harbor no-network needs it)")

    rc, out = _run([harbor.harbor_exe(), "--version"])
    prefix = want["harbor_version_prefix"]
    version = re.search(r"\d+\.\d+\.\d+\S*", out)
    add(
        "harbor",
        rc == 0 and bool(version) and version[0].startswith(prefix),
        f"{version[0] if version else out} (need {prefix}x)",
    )

    # Images and build cache land under Docker's root dir, often a different filesystem.
    disks = {"disk_space": root}
    if daemon_up:
        rc, docker_root = _run(["docker", "info", "--format", "{{.DockerRootDir}}"])
        if rc == 0 and docker_root:
            disks["docker_disk_space"] = Path(docker_root)
    for name, path in disks.items():
        free_gb = _free_gb(path)
        need = want["min_free_gb"]
        add(name, free_gb >= need, f"{free_gb:.1f} GB free at {path} (need {need})")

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
