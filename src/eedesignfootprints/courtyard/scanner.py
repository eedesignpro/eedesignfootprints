"""
eedesignfootprints.courtyard.scanner

Scans a folder for .kicad_mod files and returns their paths.
Can be imported by any pipeline that needs to discover footprint files.
"""

from pathlib import Path


def scan(folder: Path) -> list[Path]:
    """
    Return all .kicad_mod files found recursively under folder.

    :param folder: Root directory to search under.
    :returns: Sorted list of paths to every .kicad_mod file found.
    :raises FileNotFoundError: if `folder` does not exist.
    :raises NotADirectoryError: if `folder` is not a directory.
    """
    if not folder.exists():
        raise FileNotFoundError(f"Scan target does not exist: {folder}")
    if not folder.is_dir():
        raise NotADirectoryError(f"Scan target is not a directory: {folder}")

    return sorted(folder.glob("**/*.kicad_mod"))
