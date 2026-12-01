"""Build a recessed two-terminal chip between solid metal ends.

The dimensions bound the complete part. Recess and color are visual
approximations, not manufacturing specifications. They never enlarge the envelope.
"""

from __future__ import annotations

import math

from eedesignfootprints.models.chip import ChipBody
from eedesignfootprints.models.solid import (
    Assembly,
    Part,
    centered_box,
    fillet_edges_along,
    translate,
)

CERAMIC_RECESS_FRACTION = 0.1
"""Recess and longitudinal radius as a fraction of the termination length.

The KiCad shape audit records this visual choice, not a manufacturing dimension.
See context/audit/upstream-report-capacitor-shape-2026-09-21.md.
"""


class RecessedChipBody(ChipBody):
    """A chip body with recessed ends.

    Every model writes reproducible STEP bytes through `Assembly.to_step`. This class
    adds nothing to `ChipBody` and remains for callers that name it.
    """


def build_recessed_chip_body(
    *,
    body_length_mm: float,
    body_width_mm: float,
    body_height_mm: float,
    terminal_band_mm: float,
    body_color: tuple[float, float, float],
    termination_color: tuple[float, float, float],
    assembly_name: str,
    center_name: str,
) -> ChipBody:
    """Build disjoint ceramic and metal solids within the stated outer envelope."""
    for name, value in (
        ("body_length_mm", body_length_mm),
        ("body_width_mm", body_width_mm),
        ("body_height_mm", body_height_mm),
        ("terminal_band_mm", terminal_band_mm),
    ):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")
    if 2 * terminal_band_mm >= body_length_mm:
        raise ValueError("The termination bands must not meet inside the ceramic body")

    recess_mm = CERAMIC_RECESS_FRACTION * terminal_band_mm
    # The recessed center must retain straight sides between its corner arcs.
    if 4 * recess_mm >= min(body_width_mm, body_height_mm):
        raise ValueError("The termination length leaves no room for the rounded ceramic center")
    ceramic = fillet_edges_along(
        centered_box(
            (
                body_length_mm - 2 * terminal_band_mm,
                body_width_mm - 2 * recess_mm,
                body_height_mm - 2 * recess_mm,
            ),
            z_base=recess_mm,
        ),
        recess_mm,
        (1, 0, 0),
    )
    terminations = []
    for index, sign in enumerate((-1, 1), start=1):
        end = fillet_edges_along(
            translate(
                centered_box((terminal_band_mm, body_width_mm, body_height_mm), z_base=0),
                (sign * (body_length_mm - terminal_band_mm) / 2, 0, 0),
            ),
            recess_mm,
            (1, 0, 0),
        )
        terminations.append((index, end))
    assembly = Assembly(
        name=assembly_name,
        parts=(
            Part(center_name, ceramic, body_color),
            *(
                Part(f"termination_{index}", metal, termination_color)
                for index, metal in terminations
            ),
        ),
    )
    return RecessedChipBody(
        assembly=assembly,
        length_mm=body_length_mm,
        width_mm=body_width_mm,
        height_mm=body_height_mm,
        overall_width_mm=body_width_mm,
        overall_height_mm=body_height_mm,
        terminal_band_mm=terminal_band_mm,
        pin_thickness_mm=recess_mm,
        edge_fillet_mm=recess_mm,
    )
