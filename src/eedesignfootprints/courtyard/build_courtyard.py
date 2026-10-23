"""
build_courtyard.py

Builds the candidate courtyard geometries for a footprint.
Decides whether the existing "courtyard_old" outline (Altium's Courtyard
layer, default User.15) is "auto-valid" or needs human review.

courtyard_old is auto-valid if:
- Its outline is a rectangle / square
- It encloses every copper pad
- It encloses the assembly outline (when present)
- It encloses the 2D projection (when present)

Auto-valid: return only courtyard_old (used as-is, no outset).
Otherwise: return all available candidates for user review.
"""

from dataclasses import dataclass

from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from eedesignfootprints.courtyard.calculate_cu_pad import calculate_cu_pad_union
from eedesignfootprints.courtyard.calculate_layers import get_assembly, get_courtyard_old
from eedesignfootprints.courtyard.config_loader import Config
from eedesignfootprints.courtyard.copper_pad_loc import get_pad_locations

# The geometry lives in eedesignfootprints.courtyard.geometry, so
# eedesignfootprints.courtyard.generate shares it. The three aliases below keep the
# previous private names working for this module and its tests.
from eedesignfootprints.courtyard.geometry import contains as _contains
from eedesignfootprints.courtyard.geometry import is_rectangle as _is_rectangle
from eedesignfootprints.courtyard.geometry import outset as _outset


@dataclass
class CandidateSet:
    """
    Output of :func:`build_candidates`.

    When ``auto_courtyard_old`` is non-None, it is the only field populated
    and the orchestrator should write it directly.  Otherwise the named
    candidates feed the review GUI.
    """

    # Four explicit fields with type hints:
    auto_courtyard_old: BaseGeometry | None = (
        None  # Not a real candidate but rather an auto-pick geometry
    )

    # The remaining are geometry candidates for the user to choose from:
    courtyard_old: BaseGeometry | None = None
    assembly_cu: BaseGeometry | None = None
    projection: BaseGeometry | None = None

    @property
    def needs_review(self) -> bool:
        return self.auto_courtyard_old is None


def _is_courtyard_old_auto_valid(
    courtyard_old: BaseGeometry | None,
    copper_pad_union: BaseGeometry | None,
    assembly: BaseGeometry | None,
    projection: BaseGeometry | None,
) -> bool:
    if courtyard_old is None or courtyard_old.is_empty:
        return False

    if not _is_rectangle(courtyard_old):
        return False

    for required in (copper_pad_union, assembly, projection):
        if not _contains(courtyard_old, required):
            return False

    return True


def build_candidates(
    fp_node: list,
    projection: BaseGeometry | None = None,
    outset_mm: float = 0.25,
    config: Config | None = None,
) -> CandidateSet:
    """
    Build the candidate courtyards for a single footprint.

    :param fp_node: Parsed footprint s-expression.
    :param projection: Shapely silhouette, or ``None`` if no model was embedded.
    :param outset_mm: Outset distance applied to non-courtyard_old candidates.
    :param config: Optional :class:`Config` for layer-role remapping. When ``None``, the defaults
        ``User.13`` / ``User.15`` are used.
    :returns: :class:`CandidateSet`.  When ``auto_courtyard_old`` is set the orchestrator writes it
        directly;
     otherwise the named candidates feed the review GUI.
    """
    assembly_layer = config.assembly if config is not None else "User.13"
    courtyard_old_layer = config.courtyard_old if config is not None else "User.15"

    copper_pad_union = calculate_cu_pad_union(get_pad_locations(fp_node))
    assembly = get_assembly(fp_node, assembly_layer)
    courtyard_old = get_courtyard_old(fp_node, courtyard_old_layer)

    if _is_courtyard_old_auto_valid(courtyard_old, copper_pad_union, assembly, projection):
        return CandidateSet(auto_courtyard_old=courtyard_old)

    candidate_set = CandidateSet()

    if courtyard_old is not None and not courtyard_old.is_empty:
        candidate_set.courtyard_old = courtyard_old

    if assembly is not None or copper_pad_union is not None:
        src = unary_union([g for g in (assembly, copper_pad_union) if g is not None])
        candidate_set.assembly_cu = _outset(src, outset_mm)

    if projection is not None and not projection.is_empty:
        src = unary_union([g for g in (projection, copper_pad_union) if g is not None])
        candidate_set.projection = _outset(src, outset_mm)

    return candidate_set
