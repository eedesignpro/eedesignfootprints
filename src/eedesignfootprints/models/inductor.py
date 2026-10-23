"""Build KiCad's generic chip inductor shape with a recessed gray center.

The clearance model does not show windings or manufacturer orientation marks.
The source audit records the shape and colors. No community code is used.
"""

from eedesignfootprints.models.chip import ChipBody
from eedesignfootprints.models.recessed_chip import build_recessed_chip_body

INDUCTOR_BODY_COLOR = (0.273, 0.273, 0.273)
INDUCTOR_TERMINATION_COLOR = (0.824, 0.820, 0.781)


def build_inductor_body(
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
        body_color=INDUCTOR_BODY_COLOR,
        termination_color=INDUCTOR_TERMINATION_COLOR,
        assembly_name="smd_chip_inductor",
        center_name="core",
    )
