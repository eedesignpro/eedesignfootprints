"""
courtyard_review.py

Selects the courtyard geometry to write back to a .kicad_mod file.

- If the CandidateSet flags an auto-valid courtyard_old (Altium's Courtyard layer),
it is returned immediately with no user attention.
- Otherwise, the user is shown the available candidates and chooses which one to commit.
"""

from enum import Enum
from pathlib import Path

from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from eedesignfootprints.courtyard.build_courtyard import CandidateSet


class CandidateKind(str, Enum):
    COURTYARD_OLD = "courtyard_old"
    ASSEMBLY_CU = "assembly_cu"
    PROJECTION = "projection"


def select_courtyard(candidates: CandidateSet, fp_path: Path) -> BaseGeometry | None:
    """
    Return the Shapely geometry that should be written to ``fp_path``.

    :param candidates: candidates produced by
        :func:`Calculator.calculate_courtyard.build_candidates`.
    :param fp_path: Path of the footprint being processed (used only for prompts/logging).
    :returns: A Shapely geometry, or ``None`` if the user opted to skip.
    """
    if candidates.auto_courtyard_old is not None:
        return candidates.auto_courtyard_old

    return _review_gui(candidates, fp_path)


def _review_gui(candidates: CandidateSet, fp_path: Path) -> BaseGeometry | None:
    """
    Placeholder GUI. Current implementation only produces text prompt on the terminal.
    """
    options = []
    for kind in CandidateKind:
        geometry = getattr(candidates, kind.value)

        if geometry is not None and not geometry.is_empty:
            options.append((kind.value, geometry))

    if not options:
        return None

    print(f"\n--- Review courtyard for {fp_path.name} ---")

    for i, (name, geometry) in enumerate(options, 1):
        vertices = len(geometry.exterior.coords) - 1 if isinstance(geometry, Polygon) else "—"
        print(f"  [{i}] {name:12s}  area={geometry.area:7.2f} mm²  vertices={vertices}")

    while True:
        choice = input(f'Pick [1-{len(options)}] or "s" to skip: ').strip().lower()
        if choice == "s":
            return None

        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(options):
                return options[idx][1]

        print("Invalid choice.")
