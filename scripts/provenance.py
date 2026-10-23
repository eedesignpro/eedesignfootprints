"""Print the version block every auditor report must carry.

    .venv\\Scripts\\python.exe scripts\\provenance.py

A report about `eedesigncore` behaviour is valid for one version only, so it carries the
pin and the installed version. This script reads both and prints one block to paste into a
report, with the version of this package and the ref this checkout sits on.

Exit code 0 when nothing needs attention. Exit code 1 when the pin and the installed
version differ.
"""

from __future__ import annotations

import importlib.metadata as md
import re
import subprocess
import sys
import tomllib
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
MONOREPO_ROOT = PACKAGE_ROOT.parent
UNKNOWN = "unknown"

#: The folder of this package, keyed by its own name so the script holds no folder name.
PACKAGE_FOLDER = PACKAGE_ROOT.name

#: One tag glob per package. A tag can be repo-wide, so a package without its own glob would
#: report a neighbor's version. This package tags as ``eedesignfootprints-v`` once it
#: releases.
TAG_GLOBS = {
    PACKAGE_FOLDER: "eedesignfootprints-v*",
}


def pinned_version(dependency: str) -> str:
    """Return the exact pin for ``dependency`` from ``pyproject.toml``.

    Returns ``"no pin"`` when the manifest names the dependency with no version specifier.
    """
    manifest = tomllib.loads((PACKAGE_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    for requirement in manifest["project"]["dependencies"]:
        match = re.fullmatch(rf"{re.escape(dependency)}==(?P<version>[^\s;]+)", requirement)
        if match:
            return match.group("version")
        if requirement.strip() == dependency:
            return "no pin"
    return UNKNOWN


def installed_version(distribution: str) -> str:
    """Return the version of ``distribution`` in this virtual environment."""
    try:
        return md.version(distribution)
    except md.PackageNotFoundError:
        return "not installed"


def _git(*args: str) -> str | None:
    """Run a git command in the monorepo. Return its output, or None on any failure."""
    try:
        completed = subprocess.run(
            ["git", "-C", str(MONOREPO_ROOT), *args],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return completed.stdout.strip()


def newest_tag(package: str) -> str | None:
    """Return the newest tag matching ``package``'s glob, or None when it has none."""
    glob = TAG_GLOBS.get(package)
    if glob is None:
        return None
    return _git("describe", "--tags", "--abbrev=0", "--match", glob) or None


def checkout_ref(package: str) -> str:
    """Return the ref ``package``'s directory sits on, with a dirty marker.

    The ref names ``package``'s own newest tag plus the distance from it. A package with no
    tag of its own reports a bare commit, so no report borrows a neighbor's version number.
    The dirty marker covers ``package``'s directory alone, not the whole monorepo.
    """
    directory = MONOREPO_ROOT / package
    if not directory.exists():
        return "absent"

    glob = TAG_GLOBS.get(package)
    described = _git("describe", "--tags", "--match", glob) if glob else None
    if described is None:
        commit = _git("rev-parse", "--short", "HEAD")
        described = f"no {glob or 'package'} tag, at {commit}" if commit else UNKNOWN

    status = _git("status", "--porcelain", "--", str(directory))
    return f"{described} (dirty)" if status else described


def main() -> int:
    """Print the version block. Return 1 when something needs attention."""
    pin = pinned_version("eedesigncore")
    installed = installed_version("eedesigncore")
    own_version = (PACKAGE_ROOT / "VERSION").read_text(encoding="utf-8").strip()

    lines = [
        "## Version block",
        "",
        "| Item | Value |",
        "|---|---|",
        f"| `eedesigncore` pin, from `pyproject.toml` | `{pin}` |",
        f"| `eedesigncore` installed, in `.venv` | `{installed}` |",
        f"| This package, `VERSION` | `{own_version}` |",
        f"| This package, checkout ref | `{checkout_ref(PACKAGE_FOLDER)}` |",
    ]

    warnings = []
    if pin != installed:
        warnings.append(
            f"**The pin and the installed version differ.** The pin reads `{pin}` and "
            f"the environment holds `{installed}`. Reinstall against the pin, or "
            "correct the pin."
        )

    if warnings:
        lines.append("")
        lines.extend(warnings)

    print("\n".join(lines))
    return 1 if warnings else 0


if __name__ == "__main__":
    sys.exit(main())
