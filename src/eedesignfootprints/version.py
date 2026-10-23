"""What version of this tool is running, precise enough to rebuild an asset from.

A generated asset records the pipeline that produced it, and a release tag alone does
not identify it. The normal development case is a generator run from a source checkout
with no install, which reports no release version at all. So the version this module
returns carries a commit identifier: ``0.1.0+g4f2a1c9``.

**A modified working tree is marked.** An asset built from one is not reconstructable,
so the stamp reads ``0.1.0+g4f2a1c9.dirty``. Such a stamp is acceptable for local
iteration and must not enter a released library.

**A stamp that names no commit is refused by the same guards.** Every git failure
collapses into "no git information", and the stamp then carries neither a commit nor
the dirty marker, so :func:`is_dirty` answers False for a tree whose state nothing
determined. A write guard therefore asks :func:`identifies_the_tree`, which is a
positive question.

RESOLUTION ORDER

1. A git checkout of this project answers, and the base number comes from the
   ``VERSION`` file. An editable install whose recorded metadata has gone stale used to
   stamp ``0.0.0``, and the file cannot go stale because hatchling reads the same file to
   build the wheel.
2. No git information, so the installed package metadata answers. This is the
   installed-wheel case, where there is no checkout to describe.
3. No metadata either, so the ``VERSION`` file answers on its own.
4. Nothing is available, so :data:`UNKNOWN_VERSION`.

SAFETY OF THE GIT PROBE

Security Rules 6 and 7 apply, and this is the only subprocess in this module:

- The argument list is fixed. No caller supplies any part of it, and nothing from a
  file or an environment variable reaches it.
- ``git`` is resolved to an absolute path found on ``PATH``, and a resolution that
  comes from the process working directory is refused. See :func:`_resolve_git`.
- ``shell`` is False, stated explicitly rather than left to the default.
- A timeout is set, so a hung or network-backed git cannot stall a generator.
- Every failure is one outcome, "no git information".
- The probe runs only when this project's own ``VERSION`` file sits beside the
  package. Without that guard an installed copy inside somebody else's repository
  would report that repository's commit, a false provenance record.
- Nothing read here is logged, echoed, or interpolated into a command.
"""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed_metadata_version
from pathlib import Path

DISTRIBUTION = "eedesignfootprints"
"""The installed distribution name, as ``pyproject.toml`` declares it."""

UNKNOWN_VERSION = "0.0.0"
"""Returned only when neither git, the metadata, nor the file answers."""

COMMIT_PREFIX = "+g"
"""Opens the PEP 440 local version segment that carries the commit."""

DIRTY_MARKER = ".dirty"
"""Marks a stamp built from a working tree with uncommitted changes."""

SHORT_SHA_LENGTH = 7

GIT_TIMEOUT_SECONDS = 10.0
"""Ceiling on the git probe. A generator must not hang on a provenance stamp."""

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent.parent
"""The tool directory, which holds ``VERSION``, ``pyproject.toml`` and ``src``."""

VERSION_FILE = PROJECT_ROOT / "VERSION"

_VERSION_TEXT = re.compile(r"\A[0-9][0-9A-Za-z.+!-]{0,63}\Z")
"""What the ``VERSION`` file may hold. Validated because it is read input."""

_SHORT_SHA = re.compile(r"\A[0-9a-f]{4,40}\Z")
"""What ``git rev-parse --short`` may return. Validated for the same reason."""


def declared_version() -> str | None:
    """Return the number in the ``VERSION`` file, or None when it does not answer.

    Hatchling builds the wheel version from this same file, so it is the number this
    tree would release as. Validated rather than trusted: it becomes part of a field
    value written into a library asset.
    """
    try:
        text = VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text if _VERSION_TEXT.match(text) else None


def installed_version() -> str | None:
    """Return the installed distribution version, or None when it is not installed."""
    try:
        return installed_metadata_version(DISTRIBUTION)
    except PackageNotFoundError:
        return None


def _resolve_git() -> str | None:
    """Return an absolute path to ``git`` found on ``PATH``, or None.

    **A resolution that comes from the process working directory is refused.** Windows
    ``CreateProcess`` searches the working directory before ``PATH`` for a bare name,
    and ``shutil.which`` alone does not close that: it mirrors ``cmd.exe`` and inserts
    :data:`os.curdir` at the front of the search path on Windows.
    """
    search_path = os.environ.get("PATH")
    if not search_path:
        return None
    resolved = shutil.which("git", path=search_path)
    if resolved is None:
        return None

    candidate = Path(resolved)
    if not candidate.is_absolute():
        return None
    try:
        if candidate.parent.resolve() == Path.cwd().resolve():
            return None
    except OSError:
        return None
    return str(candidate)


def _run_git(arguments: tuple[str, ...]) -> str | None:
    """Run one git command against :data:`PROJECT_ROOT`. None on any failure."""
    if not VERSION_FILE.is_file():
        # Not this project's source tree, so any commit found here would belong to
        # something else. A missing stamp beats a wrong one.
        return None
    executable = _resolve_git()
    if executable is None:
        return None
    try:
        completed = subprocess.run(
            [executable, "-C", str(PROJECT_ROOT), *arguments],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
            shell=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout


def git_description() -> tuple[str, bool] | None:
    """Return ``(short sha, dirty)`` for this checkout, or None when git is silent.

    Dirtiness is scoped to this tool's own directory. This repository is a monorepo,
    so an edit in a sibling tool says nothing about whether this generator is
    reconstructable. An untracked file *is* counted, because a new unignored module
    can change what a generator produces. ``docs``, ``context``, ``.claude``, and ``scratch`` are
    excluded, because no generator reads them.
    """
    raw_sha = _run_git(("rev-parse", f"--short={SHORT_SHA_LENGTH}", "HEAD"))
    if raw_sha is None:
        return None
    sha = raw_sha.strip()
    if not _SHORT_SHA.match(sha):
        return None

    status = _run_git(
        (
            "status",
            "--porcelain",
            "--",
            ".",
            ":(exclude)docs",
            ":(exclude)context",
            ":(exclude).claude",
            ":(exclude)scratch",
        )
    )
    if status is None:
        # The commit is known but its cleanliness is not. Reporting a clean tree here
        # would be an assertion nothing checked, so report no git at all.
        return None
    return sha, bool(status.strip())


@functools.cache
def tree_version() -> str:
    """Return a version that identifies the exact tree this code came from.

    See "Resolution order" in the module docstring. Never raises, and never returns
    an empty string: a provenance stamp that fails is worse than one that says it
    does not know.

    **Resolved once per process, deliberately.** Every asset a single generator run
    writes then carries the same stamp, which is what a reader of the library expects
    from one run.
    """
    description = git_description()
    if description is not None:
        sha, dirty = description
        base = declared_version() or installed_version() or UNKNOWN_VERSION
        return f"{base}{COMMIT_PREFIX}{sha}{DIRTY_MARKER if dirty else ''}"
    return installed_version() or declared_version() or UNKNOWN_VERSION


def is_dirty(version: str) -> bool:
    """True when ``version`` was stamped from a working tree with uncommitted changes."""
    return version.endswith(DIRTY_MARKER)


def names_a_commit(version: str) -> bool:
    """True when ``version`` carries the commit segment that identifies its tree."""
    return COMMIT_PREFIX in version


def identifies_the_tree(version: str) -> bool:
    """True when ``version`` names a commit and no modification. The positive guard.

    One call for the two conditions a write guard states together: :func:`names_a_commit`
    and not :func:`is_dirty`.
    """
    return names_a_commit(version) and not is_dirty(version)


__all__ = [
    "COMMIT_PREFIX",
    "DIRTY_MARKER",
    "DISTRIBUTION",
    "GIT_TIMEOUT_SECONDS",
    "PROJECT_ROOT",
    "SHORT_SHA_LENGTH",
    "UNKNOWN_VERSION",
    "VERSION_FILE",
    "declared_version",
    "git_description",
    "identifies_the_tree",
    "installed_version",
    "is_dirty",
    "names_a_commit",
    "tree_version",
]
