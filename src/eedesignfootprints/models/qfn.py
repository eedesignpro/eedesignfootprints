"""Build a parametric QFN body with underside contacts and a pin-one mark.

Chamfer, pin-one mark, colors, and metal thickness are visual approximations.
The caller supplies the package envelope and nominal contact dimensions.
"""

from __future__ import annotations

import math
from itertools import combinations

from eedesignfootprints.models.recessed_chip import RecessedChipBody
from eedesignfootprints.models.solid import (
    Assembly,
    Part,
    centered_box,
    chamfer_top_edges,
    cut,
    cylinder_z,
    translate,
)

MOLDED_BODY_COLOR = (0.025, 0.025, 0.028)
PIN_ONE_MARK_COLOR = (0.65, 0.65, 0.62)
CONTACT_COLOR = (0.75, 0.75, 0.78)
PIN_ONE_RADIUS_FRACTION = 0.04
"""Mark radius as a fraction of the smaller body side, for visual identification."""


class QfnBody(RecessedChipBody):
    """A QFN assembly that uses the shared deterministic STEP exporter."""


def build_qfn_body(
    *,
    body_x_mm: float,
    body_y_mm: float,
    height_mm: float,
    lead_length_mm: float,
    lead_width_mm: float,
    pitch_mm: float,
    pins_x: int,
    pins_y: int,
    exposed_x_mm: float,
    exposed_y_mm: float,
    standoff_mm: float = 0.02,
    metal_thickness_mm: float = 0.2,
) -> QfnBody:
    """Build disjoint solids with pin one at negative X and positive model Y.

    ``pins_x`` counts contacts on each horizontal side. ``pins_y`` counts
    contacts on each vertical side. Model Y reverses footprint Y.
    """
    dimensions = {
        "body_x_mm": body_x_mm,
        "body_y_mm": body_y_mm,
        "height_mm": height_mm,
        "lead_length_mm": lead_length_mm,
        "lead_width_mm": lead_width_mm,
        "pitch_mm": pitch_mm,
        "exposed_x_mm": exposed_x_mm,
        "exposed_y_mm": exposed_y_mm,
        "standoff_mm": standoff_mm,
        "metal_thickness_mm": metal_thickness_mm,
    }
    for name, value in dimensions.items():
        if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")
    for name, count in (("pins_x", pins_x), ("pins_y", pins_y)):
        if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
            raise ValueError(f"{name} must be a positive integer")
    if not standoff_mm < metal_thickness_mm < height_mm:
        raise ValueError("Metal thickness must exceed standoff and remain below body height")
    if lead_width_mm >= pitch_mm:
        raise ValueError("Contact width must be less than pitch")
    if 2 * lead_length_mm >= min(body_x_mm, body_y_mm):
        raise ValueError("Opposite contacts must not meet")
    if exposed_x_mm >= body_x_mm or exposed_y_mm >= body_y_mm:
        raise ValueError("The exposed pad must remain inside the body")
    for count, side_mm in ((pins_x, body_x_mm), (pins_y, body_y_mm)):
        if (count - 1) * pitch_mm + lead_width_mm >= side_mm:
            raise ValueError("The contact row must remain inside its body side")

    # Rectangles describe physical metal, not PCB pads. Check every pair before CAD.
    rectangles = []
    for index in range(pins_y):
        y_mm = ((pins_y - 1) / 2 - index) * pitch_mm
        rectangles.append((-(body_x_mm - lead_length_mm) / 2, y_mm, lead_length_mm, lead_width_mm))
    for index in range(pins_x):
        x_mm = (index - (pins_x - 1) / 2) * pitch_mm
        rectangles.append((x_mm, -(body_y_mm - lead_length_mm) / 2, lead_width_mm, lead_length_mm))
    for index in range(pins_y):
        y_mm = (index - (pins_y - 1) / 2) * pitch_mm
        rectangles.append(((body_x_mm - lead_length_mm) / 2, y_mm, lead_length_mm, lead_width_mm))
    for index in range(pins_x):
        x_mm = ((pins_x - 1) / 2 - index) * pitch_mm
        rectangles.append((x_mm, (body_y_mm - lead_length_mm) / 2, lead_width_mm, lead_length_mm))
    rectangles.append((0.0, 0.0, exposed_x_mm, exposed_y_mm))
    for first, second in combinations(rectangles, 2):
        if (
            abs(first[0] - second[0]) <= (first[2] + second[2]) / 2
            and abs(first[1] - second[1]) <= (first[3] + second[3]) / 2
        ):
            raise ValueError("Physical metal contacts must have a positive gap")

    chamfer_mm = min(body_x_mm, body_y_mm, height_mm - metal_thickness_mm) * 0.04
    case = chamfer_top_edges(
        translate(
            centered_box((body_x_mm, body_y_mm, height_mm - standoff_mm), z_base=0),
            (0, 0, standoff_mm),
        ),
        chamfer_mm,
    )
    # A shallow contrasting inlay represents the package identification mark.
    # Its top is flush. It does not change the package clearance envelope.
    radius_mm = min(body_x_mm, body_y_mm) * PIN_ONE_RADIUS_FRACTION
    depth_mm = min(height_mm - metal_thickness_mm, radius_mm) * 0.25
    pin_one_mark = translate(
        cylinder_z(radius_mm, depth_mm, (0, 0, 0)),
        (
            -body_x_mm / 2 + 3 * radius_mm + chamfer_mm,
            body_y_mm / 2 - 3 * radius_mm - chamfer_mm,
            height_mm - depth_mm,
        ),
    )
    case = cut(case, pin_one_mark)
    metals = []
    for x_mm, y_mm, length_mm, width_mm in rectangles:
        metal = translate(
            centered_box((length_mm, width_mm, metal_thickness_mm), z_base=0),
            (x_mm, y_mm, 0),
        )
        case = cut(case, metal)
        metals.append(metal)
    parts = [
        Part("molded_body", case, MOLDED_BODY_COLOR),
        Part("pin_one_mark", pin_one_mark, PIN_ONE_MARK_COLOR),
    ]
    for number, metal in enumerate(metals, start=1):
        name = "exposed_pad" if number == len(metals) else f"contact_{number}"
        parts.append(Part(name, metal, CONTACT_COLOR))
    assembly = Assembly(name="qfn", parts=tuple(parts))
    return QfnBody(
        assembly=assembly,
        length_mm=body_x_mm,
        width_mm=body_y_mm,
        height_mm=height_mm,
        overall_width_mm=body_y_mm,
        overall_height_mm=height_mm,
        terminal_band_mm=lead_length_mm,
        pin_thickness_mm=metal_thickness_mm,
        edge_fillet_mm=chamfer_mm,
    )
