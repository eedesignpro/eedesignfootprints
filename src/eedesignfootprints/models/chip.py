"""Build the 3D body of a two-terminal chip package, and write it as STEP.

Every generated footprint names a model, and the model file stem equals the footprint
name. So a generator builds both in one run and this module builds the model half.

**The model sits on the board plane.** Z zero is the seating plane and the body grows
upward, which is what KiCad expects from a `.step` a footprint names. The footprint origin
is the body center in X and Y.

THE CONSTRUCTION, AND WHY IT IS THIS ONE

Three solids, and no two of them share any volume:

1. **The terminations.** A full-height block at each end, ``pin_band`` long, filleted on the
   edges that run along Y. The ceramic is then cut out of them, so a termination is a cap
   that wraps the end rather than a block sitting inside the body.
2. **The ceramic.** Inset by one pin thickness in X and in Z, so the termination metal shows
   on the end, the top and the bottom.
3. **The resistive film.** A slab across the top, between the two terminations.

**No solid overlaps another, and that is the point.** An earlier version made each
termination wider and taller than the ceramic and left the two interpenetrating. Coincident
interior faces render as artifacts, and the overlap is not a real shape. Operator finding,
2026-08-31. `pins.cut(case)` removes it, which is what the community generator does at
`src/generators/resistor/SMD/model.py:113`.

**The outer envelope is exactly the nominal body.** Nothing stands proud, so the model
silhouette a courtyard is derived from equals the body dimensions.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cadquery as cq

CERAMIC_COLOR = (0.90, 0.90, 0.88)
TERMINATION_COLOR = (0.75, 0.75, 0.78)
FILM_COLOR = (0.15, 0.15, 0.16)

PIN_THICKNESS_RATIO = 0.1
"""Termination metal thickness, as a fraction of body height.

`src/generators/resistor/SMD/model.py:80` uses ``height / 10.0`` for its ``auto`` value.
"""


@dataclass(frozen=True)
class ChipBody:
    """The built model, and the measurements a caller checks it against."""

    assembly: Any
    length_mm: float
    width_mm: float
    height_mm: float
    overall_width_mm: float
    overall_height_mm: float
    terminal_band_mm: float
    pin_thickness_mm: float
    edge_fillet_mm: float

    def to_step(self, path: Path | str) -> Path:
        """Write the model as STEP, in millimeters. Returns the path written."""
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.assembly.export(str(out), exportType="STEP", unit="MM")
        return out

    def to_step_bytes(self, scratch_dir: Path | str) -> bytes:
        """Return the STEP payload, writing through ``scratch_dir``.

        `eedesignfootprints.courtyard.generate` takes STEP bytes. CadQuery writes a file, so a
        caller that wants the bytes needs somewhere to put it. The caller owns the directory,
        because a generator already has a scratch area and a second temporary directory
        would hide the artifact when an export goes wrong.
        """
        target = Path(scratch_dir) / "body.step"
        self.to_step(target)
        return target.read_bytes()


def build_chip_body(
    *,
    body_length_mm: float,
    body_width_mm: float,
    body_height_mm: float,
    terminal_band_mm: float,
    pin_thickness_mm: float | None = None,
    edge_fillet_mm: float | None = None,
) -> ChipBody:
    """Build a two-terminal chip body centered on the origin, sitting on Z zero.

    Args:
        body_length_mm: Nominal body length, along X. The outer envelope.
        body_width_mm: Nominal body width, along Y. The outer envelope.
        body_height_mm: Nominal body height, along Z. The outer envelope.
        terminal_band_mm: How far one termination reaches along X from the body end.
        pin_thickness_mm: Termination metal thickness. Defaults to a tenth of the height.
        edge_fillet_mm: Fillet on the termination edges running along Y. Defaults to the
            pin thickness, which is what the community generator does.

    Raises:
        ValueError: A dimension is not positive, or the two terminations meet, or the metal
            is too thick for the body.
    """
    for name, value in (
        ("body_length_mm", body_length_mm),
        ("body_width_mm", body_width_mm),
        ("body_height_mm", body_height_mm),
        ("terminal_band_mm", terminal_band_mm),
    ):
        if value <= 0:
            raise ValueError(f"{name} {value} is not positive")

    if terminal_band_mm * 2 >= body_length_mm:
        raise ValueError(
            f"two terminal bands of {terminal_band_mm} mm meet inside a body "
            f"{body_length_mm} mm long"
        )

    pin_thickness = (
        body_height_mm * PIN_THICKNESS_RATIO if pin_thickness_mm is None else pin_thickness_mm
    )
    fillet = pin_thickness if edge_fillet_mm is None else edge_fillet_mm

    if pin_thickness <= 0:
        raise ValueError(f"pin_thickness_mm {pin_thickness} is not positive")
    if pin_thickness * 2 >= body_height_mm:
        raise ValueError(
            f"termination metal {pin_thickness} mm a side leaves no ceramic inside a "
            f"{body_height_mm} mm tall body"
        )
    if pin_thickness * 2 >= body_length_mm:
        raise ValueError(
            f"termination metal {pin_thickness} mm a side leaves no ceramic inside a "
            f"{body_length_mm} mm long body"
        )

    # The ceramic, inset so the termination metal shows on the end, top and bottom.
    case = (
        cq.Workplane("XY")
        .workplane(offset=pin_thickness)
        .box(
            body_length_mm - 2 * pin_thickness,
            body_width_mm,
            body_height_mm - 2 * pin_thickness,
            centered=(True, True, False),
        )
    )

    # The resistive film, between the two terminations. It butts the ceramic and overlaps
    # nothing: the ceramic top sits at exactly this slab's underside.
    film = (
        cq.Workplane("XY")
        .workplane(offset=body_height_mm - pin_thickness)
        .box(
            body_length_mm - 2 * terminal_band_mm,
            body_width_mm,
            pin_thickness,
            centered=(True, True, False),
        )
    )

    # Full-height end blocks, then the ceramic is removed from them. Without the cut the
    # two solids interpenetrate and the render shows artifacts.
    pins = None
    for sign in (-1, 1):
        block = cq.Workplane("XY").box(terminal_band_mm, body_width_mm, body_height_mm)
        if fillet > 0:
            block = block.edges("|Y").fillet(fillet)
        block = block.translate(
            (sign * (body_length_mm - terminal_band_mm) / 2, 0, body_height_mm / 2)
        )
        pins = block if pins is None else pins.union(block)

    assert pins is not None
    pins = pins.cut(case)

    assembly = cq.Assembly()
    assembly.add(case, name="ceramic", color=cq.Color(*CERAMIC_COLOR))
    assembly.add(film, name="film", color=cq.Color(*FILM_COLOR))
    assembly.add(pins, name="terminations", color=cq.Color(*TERMINATION_COLOR))

    bounds = assembly.toCompound().BoundingBox()
    return ChipBody(
        assembly=assembly,
        length_mm=body_length_mm,
        width_mm=body_width_mm,
        height_mm=body_height_mm,
        overall_width_mm=bounds.ylen,
        overall_height_mm=bounds.zlen,
        terminal_band_mm=terminal_band_mm,
        pin_thickness_mm=pin_thickness,
        edge_fillet_mm=fillet,
    )
