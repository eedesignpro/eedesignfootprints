"""Build the ceramic capacitor with the shared recessed chip shape."""

from eedesignfootprints.models.chip import TERMINATION_COLOR, ChipBody
from eedesignfootprints.models.recessed_chip import (
    CERAMIC_RECESS_FRACTION as CERAMIC_RECESS_FRACTION,
)
from eedesignfootprints.models.recessed_chip import RecessedChipBody as CapacitorBody
from eedesignfootprints.models.recessed_chip import build_recessed_chip_body

CERAMIC_COLOR = (0.76, 0.59, 0.38)

__all__ = ["CapacitorBody", "build_capacitor_body"]


def build_capacitor_body(
    *,
    body_length_mm: float,
    body_width_mm: float,
    body_height_mm: float,
    terminal_band_mm: float,
) -> ChipBody:
    """Keep capacitor geometry, colors, and STEP identity unchanged."""
    return build_recessed_chip_body(
        body_length_mm=body_length_mm,
        body_width_mm=body_width_mm,
        body_height_mm=body_height_mm,
        terminal_band_mm=terminal_band_mm,
        body_color=CERAMIC_COLOR,
        termination_color=TERMINATION_COLOR,
        assembly_name="ceramic_chip_capacitor",
        center_name="ceramic",
    )
