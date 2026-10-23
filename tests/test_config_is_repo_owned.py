"""Every generator input is owned by this repository.

Operator requirement, 2026-08-31: the configuration input files must be controlled entirely
by this repository.

WHY IT MATTERS

A package description holds the dimensions a footprint is built from. If that file lives
outside the repository, then the tag that produced a footprint does not carry the numbers
that produced it, and the footprint cannot be reproduced from the tag alone. A generated
footprint is supposed to be traceable to a version, and this is the input that would break
the chain.

WHAT IS AND IS NOT CONFIGURATION

A description set and the IPC class table are configuration. They are packaged.

An output directory, a reference library to compare against, and the path to `kicad-cli` are
not configuration. They are arguments and tools, they vary per machine, and every one is
supplied on the command line.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from eedesignfootprints.descriptions.chip import (
    DescriptionError,
    load_chip_descriptions,
    packaged_descriptions,
    resolve_description,
)
from eedesignfootprints.descriptions.qfn import load_qfn_descriptions
from eedesignfootprints.generators.chip import DEFAULT_DESCRIPTIONS
from eedesignfootprints.generators.qfn import DEFAULT_CONFIG as QFN_DEFAULT_CONFIG
from eedesignfootprints.ipc.rules import load_table

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = REPO_ROOT / "src" / "eedesignfootprints"

CONFIG_SUFFIXES = (".yaml", ".yml", ".json", ".ini", ".cfg")
"""Anything that looks like configuration data."""

DRIVE_LETTER = r"(?<![A-Za-z])[A-Za-z]:[/\\]"
"""A Windows absolute path, such as ``C:\\KiCad`` or ``C:/KiCad``.

**The lookbehind is load bearing.** A drive letter is exactly one letter, so ``file://``
and ``https://`` must not match. Without it this pattern flags every URL in a datasheet
citation and every SVG namespace declaration.
"""


def _tracked_files() -> list[Path] | None:
    """Every file git tracks in this package, or ``None`` outside a git checkout.

    Tracked is the honest definition of "controlled by this repository". A gitignored tool
    cache is not controlled by anyone, and `.mypy_cache` alone would swamp the result.
    """
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=REPO_ROOT,
            capture_output=True,
            check=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    names = result.stdout.decode("utf-8").split("\0")
    return [REPO_ROOT / name for name in names if name]


class TestEveryConfigFileIsInsideThePackage:
    def test_qfn_descriptions_use_the_qfn_reader(self) -> None:
        assert QFN_DEFAULT_CONFIG.resolve().is_relative_to(PACKAGE_ROOT)
        assert load_qfn_descriptions(QFN_DEFAULT_CONFIG)
        assert QFN_DEFAULT_CONFIG.stem not in packaged_descriptions()

    def test_at_least_one_description_set_ships(self) -> None:
        assert packaged_descriptions(), "the package ships no description set"

    @pytest.mark.parametrize("name", sorted(packaged_descriptions()))
    def test_a_packaged_set_sits_under_the_package_root(self, name: str) -> None:
        assert packaged_descriptions()[name].resolve().is_relative_to(PACKAGE_ROOT)

    @pytest.mark.parametrize("name", sorted(packaged_descriptions()))
    def test_a_packaged_set_loads(self, name: str) -> None:
        assert load_chip_descriptions(packaged_descriptions()[name])

    def test_the_ipc_table_loads_from_the_package_with_no_path(self) -> None:
        """`load_table()` with no argument reads the table shipped inside the package."""
        assert load_table().classes

    def test_no_config_file_lives_outside_the_package(self) -> None:
        """A stray YAML in the repo root or in scripts would be a second source of truth.

        **Only tracked files count.** A gitignored tool cache is not something the repository
        controls, and `.mypy_cache` alone holds thousands of JSON files.
        """
        tracked = _tracked_files()
        if tracked is None:
            pytest.skip("not a git checkout, so tracked files cannot be listed")

        # These are project and editor settings, not generator inputs. None supplies a
        # dimension, a tolerance or a rule, so none can change a generated footprint.
        allowed = {"pyproject.toml", ".pre-commit-config.yaml", ".mcp.json", "project.yml"}
        # Reference data and scratch work are not generator inputs.
        skipped_dirs = {".claude", "context", "tests", "docs", "scratch"}

        strays = [
            path
            for path in tracked
            if path.suffix in CONFIG_SUFFIXES
            and not path.is_relative_to(PACKAGE_ROOT)
            and not skipped_dirs.intersection(path.relative_to(REPO_ROOT).parts)
            and path.name not in allowed
        ]
        assert not strays, f"configuration outside the package: {strays}"


class TestTheDefaultRunReadsNothingExternal:
    def test_the_default_config_names_a_packaged_set(self) -> None:
        assert DEFAULT_DESCRIPTIONS in packaged_descriptions()

    def test_the_default_resolves_as_packaged(self) -> None:
        path, packaged = resolve_description(DEFAULT_DESCRIPTIONS)
        assert packaged is True
        assert path.resolve().is_relative_to(PACKAGE_ROOT)


class TestResolution:
    def test_a_bare_name_selects_a_packaged_set(self) -> None:
        path, packaged = resolve_description("chip_resistors")
        assert packaged is True
        assert path.name == "chip_resistors.yaml"

    def test_a_path_to_a_packaged_file_still_reports_packaged(self) -> None:
        """Selecting the shipped file by path is the same input, so it is not flagged."""
        packaged_path = packaged_descriptions()["chip_resistors"]
        _, packaged = resolve_description(packaged_path)
        assert packaged is True

    def test_an_outside_path_is_allowed_and_flagged(self, tmp_path: Path) -> None:
        """A one-off is supported. It is never silently treated as a versioned input."""
        one_off = tmp_path / "one_off.yaml"
        one_off.write_text("{}", encoding="utf-8")

        path, packaged = resolve_description(one_off)

        assert packaged is False
        assert path == one_off.resolve()

    def test_an_unknown_name_is_refused_and_lists_what_exists(self) -> None:
        with pytest.raises(DescriptionError) as caught:
            resolve_description("no_such_set")

        message = str(caught.value)
        assert "no_such_set" in message
        for name in packaged_descriptions():
            assert name in message


class TestNoExternalPathIsAConfigDefault:
    """An absolute path in the source must be an output, a reference, or a tool.

    A hard-coded absolute path that feeds a *dimension* would put a generated footprint's
    provenance outside the repository. These are the ones that exist, and each is named.
    """

    ALLOWED = {
        "svg_export.py": "the kicad-cli executable, a tool and not an input",
        "render3d.py": "the kicad-cli executable, a tool and not an input",
        "chip.py": "the rerun example in the docstring, an output directory",
        "fiducial.py": "the rerun example in the docstring, an output directory",
    }

    def test_every_absolute_path_in_the_package_is_accounted_for(self) -> None:
        pattern = re.compile(DRIVE_LETTER)
        offenders: list[str] = []

        for path in PACKAGE_ROOT.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(line) and path.name not in self.ALLOWED:
                    offenders.append(f"{path.name}:{number}: {line.strip()}")

        assert not offenders, (
            "an absolute path appears in a module with no recorded reason. "
            "If it is a tool or an example, record it in ALLOWED. If it is a dimension "
            f"source, it must move into the package instead: {offenders}"
        )

    def test_no_description_yaml_references_an_absolute_path(self) -> None:
        """A description names a datasheet URL. It must never name a local file."""
        pattern = re.compile(DRIVE_LETTER)
        for name, path in packaged_descriptions().items():
            text = path.read_text(encoding="utf-8")
            assert not pattern.search(text), f"{name} references a local path"
