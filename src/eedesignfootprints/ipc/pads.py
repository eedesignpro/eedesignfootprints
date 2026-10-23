"""Compute an IPC-7351B land pattern from a toleranced body.

The three formulas are IPC-7351B. They are restated here from the standard, and no
implementation was copied.

    Zmax = Lmin + 2*JT + sqrt(CL^2 + F^2 + P^2)     outer span of the land pattern
    Gmin = Smax - 2*JH - sqrt(CS^2 + F^2 + P^2)     inner gap between the lands
    Xmax = Wmin + 2*JS + sqrt(CW^2 + F^2 + P^2)     land width across the body

L is the lead-outside span, S the lead-inside gap, W the lead width. C is the tolerance
range of the dimension it subscripts. F and P are the fabricator's manufacturing and
placement tolerances, and they live in the table's `fabrication` block rather than in a
class.

**The square-root term is a root-sum-square, not a sum.** Three independent tolerances
combine as an RMS. Adding them would oversize every pad, and the difference is large
enough to change a courtyard.

**Every dimension carries a unit in its name.** A bare float that means a length is a
defect. See `CLAUDE.md`, section "Coding Conventions".
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from eedesignfootprints.ipc.rules import IpcClass, IpcTable, LandProtrusion


@dataclass(frozen=True)
class TolerancedSize:
    """A dimension with a minimum and a maximum, in millimeters.

    ``nominal`` is carried because a package name uses it and the land pattern does not.
    Given no nominal, the midpoint is used, which is what a two-sided tolerance means.
    """

    minimum_mm: float
    maximum_mm: float
    nominal_mm: float | None = None
    tolerance_rms_mm: float | None = None
    """The root-sum-square tolerance, when this dimension was derived from others.

    **A directly measured dimension leaves this None and its RMS range equals its real
    range.** It is set only when a dimension is computed from two or more independent
    dimensions, where the worst case cannot occur in practice because every contributor
    would have to hit its extreme at once.

    IPC-7351B narrows such a dimension symmetrically about its midpoint before using it:

        Smax(RMS) = Smax - (Stol - Stol_RMS) / 2
        Smin(RMS) = Smin + (Stol - Stol_RMS) / 2

    The narrowing is **centred, not anchored at the minimum**. An earlier version of this
    package used ``Smax = Smin + Stol_RMS``, which is the stale comment carried in the
    community generator's own source. It shrinks the gap on every chip resistor. The
    community's executable code narrows about the midpoint, and so does the standard.
    """

    def __post_init__(self) -> None:
        if self.maximum_mm < self.minimum_mm:
            raise ValueError(f"maximum {self.maximum_mm} is below minimum {self.minimum_mm}")
        if self.tolerance_rms_mm is not None:
            if self.tolerance_rms_mm < 0:
                raise ValueError(f"RMS tolerance {self.tolerance_rms_mm} is negative")
            if self.tolerance_rms_mm > self.range_mm + 1e-9:
                raise ValueError(
                    f"RMS tolerance {self.tolerance_rms_mm} exceeds the real range "
                    f"{self.range_mm}. A root-sum-square is never wider than a worst case, "
                    f"so a contributing tolerance is wrong."
                )

    @classmethod
    def from_tolerance(cls, nominal_mm: float, tolerance_mm: float) -> TolerancedSize:
        """Build from a nominal and a symmetric plus-or-minus tolerance."""
        if tolerance_mm < 0:
            raise ValueError(f"tolerance {tolerance_mm} is negative")
        return cls(nominal_mm - tolerance_mm, nominal_mm + tolerance_mm, nominal_mm)

    @property
    def range_mm(self) -> float:
        """The tolerance range, the C term in the formulas above."""
        return self.maximum_mm - self.minimum_mm

    @property
    def effective_range_mm(self) -> float:
        """The RMS range when this dimension was derived, the real range otherwise.

        This is the C term in the three IPC formulas.
        """
        return self.range_mm if self.tolerance_rms_mm is None else self.tolerance_rms_mm

    @property
    def _rms_inset_mm(self) -> float:
        """Half the difference between the real range and the RMS range."""
        return (self.range_mm - self.effective_range_mm) / 2

    @property
    def maximum_rms_mm(self) -> float:
        """The maximum, narrowed toward the midpoint by the RMS inset."""
        return self.maximum_mm - self._rms_inset_mm

    @property
    def minimum_rms_mm(self) -> float:
        """The minimum, narrowed toward the midpoint by the RMS inset."""
        return self.minimum_mm + self._rms_inset_mm

    @property
    def midpoint_mm(self) -> float:
        return (self.minimum_mm + self.maximum_mm) / 2

    @property
    def effective_nominal_mm(self) -> float:
        """``nominal_mm`` when it was given, the midpoint otherwise."""
        return self.midpoint_mm if self.nominal_mm is None else self.nominal_mm


@dataclass(frozen=True)
class LandPattern:
    """One computed two-terminal land pattern. Every value is in millimeters."""

    pad_centre_x_mm: float
    pad_width_mm: float
    pad_height_mm: float
    courtyard_half_x_mm: float
    courtyard_half_y_mm: float
    z_max_mm: float
    g_min_mm: float
    x_max_mm: float
    level: LandProtrusion
    ipc_class_name: str

    # The inputs, carried so a reviewer can check the output against them without
    # reopening the table. Provenance, not decoration.
    lead_span: TolerancedSize
    lead_gap: TolerancedSize
    lead_width: TolerancedSize
    toe_mm: float
    heel_mm: float
    side_mm: float
    courtyard_excess_mm: float
    manufacturing_tolerance_mm: float
    placement_tolerance_mm: float

    @property
    def pad_outer_x_mm(self) -> float:
        """The outer edge of a pad, measured from the footprint origin."""
        return self.pad_centre_x_mm + self.pad_width_mm / 2


def round_to_base(value_mm: float, base_mm: float) -> float:
    """Round ``value_mm`` to the nearest multiple of ``base_mm``.

    A base of zero returns the value untouched, so a class may opt out of rounding for a
    dimension without a special case at every call site.
    """
    if base_mm == 0:
        return value_mm
    return round(value_mm / base_mm) * base_mm


def _rms(*terms_mm: float) -> float:
    return math.sqrt(sum(term * term for term in terms_mm))


def two_terminal_land_pattern(
    *,
    table: IpcTable,
    ipc_class: IpcClass,
    level: LandProtrusion,
    lead_span: TolerancedSize,
    lead_gap: TolerancedSize,
    lead_width: TolerancedSize,
    body_width: TolerancedSize,
) -> LandPattern:
    """Compute the land pattern for a two-terminal package.

    Args:
        table: The loaded class table. Supplies F and P.
        ipc_class: The class the package description named.
        level: The land protrusion level. Named by the caller, never defaulted.
        lead_span: L, the outer span across both terminations. For a chip this is the
            body length, because the terminations wrap the body ends.
        lead_gap: S, the gap between the inner edges of the two terminations.
        lead_width: W, the width of one termination across the body.
        body_width: The body width. Used only for the courtyard, which must enclose the
            body as well as the pads.

    Returns:
        A `LandPattern` with the pad geometry and the courtyard half-extents.
    """
    offsets = ipc_class.offsets(level)
    base = ipc_class.round_base
    f_mm = table.fabrication.manufacturing_tolerance
    p_mm = table.fabrication.placement_tolerance

    # Each formula takes the RMS-narrowed extreme and the RMS range. For a dimension read
    # straight off a datasheet those equal the plain minimum, maximum and range, so only a
    # derived dimension, such as the gap S from the termination length T, is affected.
    z_max = round_to_base(
        lead_span.minimum_rms_mm
        + 2 * offsets.toe
        + _rms(lead_span.effective_range_mm, f_mm, p_mm),
        base.toe,
    )
    g_min = round_to_base(
        lead_gap.maximum_rms_mm - 2 * offsets.heel - _rms(lead_gap.effective_range_mm, f_mm, p_mm),
        base.heel,
    )
    x_max = round_to_base(
        lead_width.minimum_rms_mm
        + 2 * offsets.side
        + _rms(lead_width.effective_range_mm, f_mm, p_mm),
        base.side,
    )

    if g_min >= z_max:
        raise ValueError(
            f"Gmin {g_min:.4f} is not inside Zmax {z_max:.4f}, so the two lands overlap. "
            f"Check the lead gap and the lead span for class {ipc_class.name!r}."
        )

    pad_centre_x = (z_max + g_min) / 4
    pad_width = (z_max - g_min) / 2

    # The courtyard encloses the pads and the body. A wide body with small pads is
    # courtyard-limited by the body, and a chip resistor is limited by its pads.
    half_x = max(pad_centre_x + pad_width / 2, lead_span.maximum_mm / 2)
    half_y = max(x_max, body_width.maximum_mm) / 2

    return LandPattern(
        pad_centre_x_mm=pad_centre_x,
        pad_width_mm=pad_width,
        pad_height_mm=x_max,
        courtyard_half_x_mm=round_to_base(half_x + offsets.courtyard, 0.01),
        courtyard_half_y_mm=round_to_base(half_y + offsets.courtyard, 0.01),
        z_max_mm=z_max,
        g_min_mm=g_min,
        x_max_mm=x_max,
        level=level,
        ipc_class_name=ipc_class.name,
        lead_span=lead_span,
        lead_gap=lead_gap,
        lead_width=lead_width,
        toe_mm=offsets.toe,
        heel_mm=offsets.heel,
        side_mm=offsets.side,
        courtyard_excess_mm=offsets.courtyard,
        manufacturing_tolerance_mm=f_mm,
        placement_tolerance_mm=p_mm,
    )
