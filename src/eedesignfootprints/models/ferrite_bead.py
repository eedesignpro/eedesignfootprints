"""Build a generic multilayer ferrite-bead envelope with metal end caps.

The clearance model does not show windings or manufacturer orientation marks.
The shared recessed shape represents the envelope, not internal ferrite layers.
Gray colors are schematic appearance choices, not manufacturer color measurements.
"""

from eedesignfootprints.models.chip import ChipBody
from eedesignfootprints.models.recessed_chip import build_recessed_chip_body

FERRITE_BEAD_BODY_COLOR = (0.273, 0.273, 0.273)
FERRITE_BEAD_TERMINATION_COLOR = (0.824, 0.820, 0.781)


def build_ferrite_bead_body(
    *,
    body_length_mm: float,
    body_width_mm: float,
    body_height_mm: float,
    terminal_band_mm: float,
) -> ChipBody:
    """Derive the center and metal ends from the complete body dimensions."""
    return build_recessed_chip_body(
        body_length_mm=body_length_mm,
        body_width_mm=body_width_mm,
        body_height_mm=body_height_mm,
        terminal_band_mm=terminal_band_mm,
        body_color=FERRITE_BEAD_BODY_COLOR,
        termination_color=FERRITE_BEAD_TERMINATION_COLOR,
        assembly_name="smd_chip_ferrite_bead",
        center_name="core",
    )
