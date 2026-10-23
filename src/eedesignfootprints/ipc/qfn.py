"""Derive QFN copper and exposed-pad paste from toleranced dimensions."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from eedesignfootprints.descriptions.chip import gap_from_terminal_length
from eedesignfootprints.descriptions.qfn import QfnDescription
from eedesignfootprints.ipc.pads import LandPattern, TolerancedSize, two_terminal_land_pattern
from eedesignfootprints.ipc.rules import IpcTable, LandProtrusion


@dataclass(frozen=True)
class QfnLand:
    """Copper rows and centered rectangular paste windows, in millimeters."""

    x: LandPattern
    y: LandPattern
    exposed_x_mm: float
    exposed_y_mm: float
    paste_width_mm: float
    paste_height_mm: float
    paste_positions_mm: tuple[tuple[float, float], ...]
    ep_clearance_limited: bool


def derive_qfn_land(
    description: QfnDescription, level: LandProtrusion, table: IpcTable
) -> QfnLand:
    """Compute four contact rows and one exposed pad without thermal vias.

    Exposed copper covers the maximum exposed contact. Peripheral heel extensions
    shorten when needed to preserve the configured exposed-pad copper clearance.
    """
    d = description
    limited = False

    def derive_axis(body: TolerancedSize, other: TolerancedSize, exposed_mm: float) -> LandPattern:
        nonlocal limited
        land = two_terminal_land_pattern(
            table=table,
            ipc_class=table.get("flat_no_lead"),
            level=level,
            lead_span=body,
            lead_gap=gap_from_terminal_length(body, d.lead_length),
            lead_width=d.lead_width,
            body_width=other,
        )
        gap_mm = max(land.g_min_mm, exposed_mm + 2 * d.minimum_copper_gap_mm)
        if gap_mm >= land.z_max_mm or land.pad_height_mm <= 0:
            raise ValueError(f"{d.key}: exposed-pad clearance leaves no peripheral pad")
        if gap_mm != land.g_min_mm:
            limited = True
            land = replace(
                land,
                g_min_mm=gap_mm,
                pad_centre_x_mm=(land.z_max_mm + gap_mm) / 4,
                pad_width_mm=(land.z_max_mm - gap_mm) / 2,
            )
        if d.pitch_mm - land.pad_height_mm < d.minimum_pad_gap_mm - 1e-9:
            raise ValueError(f"{d.key}: adjacent peripheral pads violate minimum copper gap")
        return land

    x = derive_axis(d.body_x, d.body_y, d.exposed_x.maximum_mm)
    y = derive_axis(d.body_y, d.body_x, d.exposed_y.maximum_mm)
    # The nearest horizontal and vertical pads set each corner's clearance.
    horizontal_extent_mm = (d.pins_x - 1) * d.pitch_mm / 2 + y.pad_height_mm / 2
    vertical_extent_mm = (d.pins_y - 1) * d.pitch_mm / 2 + x.pad_height_mm / 2
    corner_x_mm = max(0.0, x.g_min_mm / 2 - horizontal_extent_mm)
    corner_y_mm = max(0.0, y.g_min_mm / 2 - vertical_extent_mm)
    if math.hypot(corner_x_mm, corner_y_mm) < d.minimum_pad_gap_mm - 1e-9:
        raise ValueError(f"{d.key}: corner pads violate minimum copper gap")
    cell_x_mm = d.exposed_x.maximum_mm / d.paste_columns
    cell_y_mm = d.exposed_y.maximum_mm / d.paste_rows
    scale = math.sqrt(d.paste_fraction)
    width_mm, height_mm = cell_x_mm * scale, cell_y_mm * scale
    for count, cell_mm, window_mm in (
        (d.paste_columns, cell_x_mm, width_mm),
        (d.paste_rows, cell_y_mm, height_mm),
    ):
        if count > 1 and cell_mm - window_mm < d.minimum_paste_web_mm - 1e-9:
            raise ValueError(f"{d.key}: paste windows violate minimum paste web")
    positions = tuple(
        (
            (column - (d.paste_columns - 1) / 2) * cell_x_mm,
            (row - (d.paste_rows - 1) / 2) * cell_y_mm,
        )
        for row in range(d.paste_rows)
        for column in range(d.paste_columns)
    )
    return QfnLand(
        x,
        y,
        d.exposed_x.maximum_mm,
        d.exposed_y.maximum_mm,
        width_mm,
        height_mm,
        positions,
        limited,
    )
