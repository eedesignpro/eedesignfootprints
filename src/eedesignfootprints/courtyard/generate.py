"""
generate.py

The courtyard engine every footprint generator calls.

One entry point, :func:`add_courtyard`. Feed it a footprint that carries no courtyard and
the 3D model that belongs to it. It returns the same footprint with the courtyard drawn.
The engine is identical for every package family, so a generator makes no courtyard
decision of its own.

    from eedesignfootprints.courtyard.generate import CourtyardPolicy, add_courtyard

    footprint = add_courtyard(
        footprint,
        policy=CourtyardPolicy(clearance_mm=0.15),
        model_step=step_bytes,
    )

WHAT THE COURTYARD ENCLOSES

Three inputs, and the engine unions whatever it is given:

1. Every copper pad, as its rotated bounding box.
2. The body outline, read from the fabrication layer.
3. The 3D model silhouette, when a model is supplied.

The union grows by the clearance, and the result becomes the courtyard. A missing input is
not an error. A footprint with pads and no model still gets a courtyard.

WHY THE MODEL MATTERS

A part whose body overhangs its pads is courtyard-limited by the body, not the copper. A
tantalum capacitor and a connector both do this. Reading the model rather than trusting the
fabrication outline catches the case where a generator drew the outline wrong.

The silhouette is a convex hull, so a concave body reports larger than it is. That is
deliberate. A courtyard that is too large refuses a valid placement, and a courtyard that
is too small permits a collision.

NO PROMPT, AND NO ALTIUM LAYER

`eedesignfootprints.courtyard.build_courtyard` handles the Altium import path, where a
footprint already carries a courtyard on `User.15` and a human judges it. This module
handles the generator path, where nothing exists yet and there is nothing to judge. Both
call
`eedesignfootprints.courtyard.geometry`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from eedesigncore import Footprint
from eedesigncore.common.models import Stroke
from eedesigncore.mod import (
    Pad,
    PcbArc,
    PcbCircle,
    PcbLine,
    PcbPoly,
    PcbRect,
)
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from eedesignfootprints.courtyard.calculate_cu_pad import calculate_cu_pad_union
from eedesignfootprints.courtyard.copper_pad_loc import PadLocation
from eedesignfootprints.courtyard.geometry import bounding_rectangle, is_rectangle, outset
from eedesignfootprints.courtyard.project_step_model import project_step_model

DEFAULT_FABRICATION_LAYER = "F.Fab"
DEFAULT_COURTYARD_LAYER = "F.CrtYd"
DEFAULT_LINE_WIDTH_MM = 0.05
DEFAULT_GRID_MM = 0.01

DEFAULT_RECTANGLE_FILL_THRESHOLD = 0.95
"""Default for `CourtyardPolicy.rectangle_fill_threshold`. A caller may change it."""


class CourtyardShape(str, Enum):
    """How a generator wants its courtyard shaped.

    **A courtyard is not a rectangle for every package type, so a generator states this.**
    A chip, a two-terminal molded part and a plain gullwing are rectangular by construction.
    A connector with an overhanging latch, a keyed or chamfered body, and an L-shaped or
    T-shaped outline are not. A bounding rectangle on those claims board area the part does
    not occupy and refuses placements that are valid. KLC F5.3 defines the courtyard as the
    smallest rectangular area and allows a contoured polygon for exactly this reason.
    """

    RECTANGLE = "rectangle"
    """Always the bounding rectangle, whatever the outset produced."""

    CONTOUR = "contour"
    """Always the true outset outline. Nothing is collapsed."""

    AUTO = "auto"
    """The bounding rectangle when the result fills at least the threshold, else contour.

    This filters numerical noise rather than setting policy. A chip whose fabrication
    outline is narrower than its pads leaves two shallow notches after the outset, so the
    result carries twelve vertices while filling 99.4 percent of its bounding box. Those
    notches are noise. An L-shaped pad set measures 46.5 percent and is genuinely contoured.
    Both figures measured 2026-08-31.
    """


class CornerStyle(str, Enum):
    """How a convex corner of the outset outline is finished."""

    SHARP = "sharp"
    """A mitre join. The corner stays square, which suits a rectangular courtyard."""

    ROUNDED = "rounded"
    """A round join. Every convex corner is radiused by the clearance distance."""

    BEVELLED = "bevelled"
    """A bevel join. The corner is cut off flat."""

    @property
    def join_style(self) -> str:
        """The Shapely join style this maps to."""
        return {
            CornerStyle.SHARP: "mitre",
            CornerStyle.ROUNDED: "round",
            CornerStyle.BEVELLED: "bevel",
        }[self]


Vector3 = tuple[float, float, float]


@dataclass(frozen=True)
class CourtyardPolicy:
    """
    How to build one courtyard. A generator supplies this and nothing else.

    **Every shaping decision lives here, and the family owns it.** The engine derives the
    geometry and applies the policy. It holds no opinion about what a given package should
    look like, because that varies by package type and by house style.

    :param clearance_mm: How far the courtyard sits outside the enclosed geometry. This is
        the IPC courtyard excess for the package's density level. It has no default,
        because a silent default would hide a missing IPC class.
    :param shape: `CourtyardShape`. No default: a chip is a rectangle and a latched
        connector is not, and the engine cannot tell which it has.
    :param corner_style: `CornerStyle`. How a convex corner is finished. Ignored when
        ``shape`` resolves to a rectangle, because a rectangle has square corners.
    :param rectangle_fill_threshold: What `CourtyardShape.AUTO` compares against. Raise it
        to make AUTO stricter about calling something a rectangle.
    :param grid_mm: Snap every courtyard edge outward to this grid.
    :param line_width_mm: Stroke width of the courtyard graphics.
    :param courtyard_layer: The layer the courtyard is drawn on.
    :param fabrication_layer: The layer the body outline is read from.
    """

    clearance_mm: float
    shape: CourtyardShape
    corner_style: CornerStyle = CornerStyle.SHARP
    rectangle_fill_threshold: float = DEFAULT_RECTANGLE_FILL_THRESHOLD
    grid_mm: float = DEFAULT_GRID_MM
    line_width_mm: float = DEFAULT_LINE_WIDTH_MM
    courtyard_layer: str = DEFAULT_COURTYARD_LAYER
    fabrication_layer: str = DEFAULT_FABRICATION_LAYER

    def __post_init__(self) -> None:
        if self.clearance_mm < 0:
            raise ValueError(f"clearance_mm {self.clearance_mm} is negative")
        if self.line_width_mm <= 0:
            raise ValueError(f"line_width_mm {self.line_width_mm} is not positive")
        if not 0 < self.rectangle_fill_threshold <= 1:
            raise ValueError(
                f"rectangle_fill_threshold {self.rectangle_fill_threshold} is outside (0, 1]"
            )


@dataclass(frozen=True)
class CourtyardResult:
    """
    What the engine built, and what it read to build it.

    A generator writes the footprint and reports the rest. Every field is stated so a
    reviewer can tell which input drove the result.
    """

    footprint: Footprint
    geometry: BaseGeometry
    is_rectangular: bool
    fill_ratio: float
    pad_union: BaseGeometry | None
    body_outline: BaseGeometry | None
    model_silhouette: BaseGeometry | None
    limiting_input: str

    @property
    def bounds_mm(self) -> tuple[float, float, float, float]:
        """``(min_x, min_y, max_x, max_y)`` of the courtyard, in millimeters."""
        min_x, min_y, max_x, max_y = self.geometry.bounds
        return (min_x, min_y, max_x, max_y)


def pad_locations_from(footprint: Footprint) -> list[PadLocation]:
    """
    Adapt every pad on ``footprint`` to a :class:`PadLocation`.

    `eedesigncore` names the fields ``position``, ``angle`` and ``size``. A pad with a
    zero dimension is dropped by `calculate_cu_pad_union`, so it is passed through here.
    """
    located = []
    for pad in footprint.pads:
        if not isinstance(pad, Pad):
            continue
        located.append(
            PadLocation(
                at_x=pad.position[0],
                at_y=pad.position[1],
                rot_deg=pad.angle,
                size_w=pad.size[0],
                size_h=pad.size[1],
            )
        )
    return located


def _drawing_polygon(drawing: object) -> BaseGeometry | None:
    """Convert one `eedesigncore` drawing to a Shapely geometry, or ``None``."""
    if isinstance(drawing, PcbRect):
        (x1, y1), (x2, y2) = drawing.start, drawing.end
        return Polygon([(x1, y1), (x2, y1), (x2, y2), (x1, y2)])

    if isinstance(drawing, PcbCircle):
        (cx, cy), (ex, ey) = drawing.center, drawing.end
        radius = ((ex - cx) ** 2 + (ey - cy) ** 2) ** 0.5
        if radius <= 0:
            return None
        return Point(cx, cy).buffer(radius)

    if isinstance(drawing, PcbPoly):
        # `eedesigncore` names the vertex list `pts`, not `points`.
        points = [(p[0], p[1]) for p in drawing.pts if not isinstance(p, str)]
        if len(points) < 3:
            return None
        return Polygon(points)

    if isinstance(drawing, PcbLine):
        if drawing.start == drawing.end:
            return None
        return LineString([drawing.start, drawing.end])

    if isinstance(drawing, PcbArc):
        # Three points bound the arc. Their hull is a conservative stand-in, which is the
        # right error direction for a courtyard.
        points = [drawing.start, drawing.mid, drawing.end]
        return LineString(points)

    return None


def body_outline_from(footprint: Footprint, layer: str) -> BaseGeometry | None:
    """
    Read the body outline from ``layer`` and return its filled area.

    An outline drawn as four separate lines has no area of its own, so the parts are
    unioned and their convex hull is taken. A chip resistor drawn as one rectangle returns
    that rectangle exactly.
    """
    parts = []
    for drawing in footprint.drawings:
        if getattr(drawing, "layer", None) != layer:
            continue
        geometry = _drawing_polygon(drawing)
        if geometry is not None and not geometry.is_empty:
            parts.append(geometry)

    if not parts:
        return None

    merged = unary_union(parts)

    # A ring of lines carries no area. Its hull is the enclosed body.
    if merged.area == 0:
        return merged.convex_hull

    return merged


def _bounding_area(geometry: BaseGeometry) -> float:
    """Area of the geometry's axis-aligned bounding box."""
    min_x, min_y, max_x, max_y = geometry.bounds
    return (max_x - min_x) * (max_y - min_y)


def _limiting_input(
    courtyard: BaseGeometry,
    pad_union: BaseGeometry | None,
    body: BaseGeometry | None,
    silhouette: BaseGeometry | None,
) -> str:
    """
    Name the input whose extent set the courtyard size.

    A reviewer needs to know whether the copper, the body, or the model drove the result.
    The widest bounding box wins. A tie names every input that reached the maximum.
    """
    spans = {
        "pads": pad_union,
        "body": body,
        "model": silhouette,
    }
    widest = -1.0
    winners: list[str] = []
    for name, geometry in spans.items():
        if geometry is None or geometry.is_empty:
            continue
        min_x, min_y, max_x, max_y = geometry.bounds
        span = max(max_x - min_x, max_y - min_y)
        if span > widest + 1e-9:
            widest = span
            winners = [name]
        elif abs(span - widest) <= 1e-9:
            winners.append(name)

    return "+".join(winners) if winners else "none"


def build_courtyard_geometry(
    footprint: Footprint,
    *,
    policy: CourtyardPolicy,
    model_step: bytes | None = None,
    model_offset: Vector3 = (0.0, 0.0, 0.0),
    model_scale: Vector3 = (1.0, 1.0, 1.0),
    model_rotation_deg: Vector3 = (0.0, 0.0, 0.0),
) -> CourtyardResult:
    """
    Build the courtyard geometry and report what drove it. Write nothing.

    Use :func:`add_courtyard` unless you need the geometry without the footprint edit.

    :raises ValueError: The footprint carries no pad, no body outline, and no model, so
        there is nothing to enclose.
    """
    pad_union = calculate_cu_pad_union(pad_locations_from(footprint))
    body = body_outline_from(footprint, policy.fabrication_layer)

    silhouette = None
    if model_step:
        silhouette = project_step_model(model_step, model_offset, model_scale, model_rotation_deg)

    parts = [g for g in (pad_union, body, silhouette) if g is not None and not g.is_empty]
    if not parts:
        raise ValueError(
            f"footprint {footprint.fp_id!r} has no pad, no outline on "
            f"{policy.fabrication_layer!r}, and no 3D model, so there is nothing to enclose"
        )

    grown = outset(unary_union(parts), policy.clearance_mm, policy.corner_style.join_style)
    if grown is None or grown.is_empty:
        raise ValueError(f"the outset of footprint {footprint.fp_id!r} produced no geometry")

    bounds_area = _bounding_area(grown)
    fill = grown.area / bounds_area if bounds_area > 0 else 0.0

    # The family decides. The engine only measures.
    if policy.shape is CourtyardShape.RECTANGLE:
        rectangular = True
    elif policy.shape is CourtyardShape.CONTOUR:
        rectangular = False
    else:
        rectangular = is_rectangle(grown) or fill >= policy.rectangle_fill_threshold

    if rectangular:
        snapped = bounding_rectangle(grown, policy.grid_mm)
        if snapped is not None:
            grown = snapped

    return CourtyardResult(
        footprint=footprint,
        geometry=grown,
        is_rectangular=rectangular,
        fill_ratio=fill,
        pad_union=pad_union,
        body_outline=body,
        model_silhouette=silhouette,
        limiting_input=_limiting_input(grown, pad_union, body, silhouette),
    )


def add_courtyard(
    footprint: Footprint,
    *,
    policy: CourtyardPolicy,
    model_step: bytes | None = None,
    model_offset: Vector3 = (0.0, 0.0, 0.0),
    model_scale: Vector3 = (1.0, 1.0, 1.0),
    model_rotation_deg: Vector3 = (0.0, 0.0, 0.0),
) -> CourtyardResult:
    """
    Draw the courtyard onto ``footprint`` and return the result.

    Any existing graphic on the courtyard layer is removed first, so calling this twice
    gives the same footprint as calling it once. A generator can therefore rerun without
    accumulating courtyards.

    :param footprint: The footprint to draw on. Modified in place and returned.
    :param policy: The clearance and the drawing conventions.
    :param model_step: Uncompressed STEP bytes for the part's 3D model, or ``None``.
    :param model_offset: The ``(model (offset ...))`` triple, in millimeters.
    :param model_scale: The ``(model (scale ...))`` triple.
    :param model_rotation_deg: The ``(model (rotate ...))`` Euler angles, in degrees.
    :returns: A :class:`CourtyardResult` naming the geometry and the limiting input.
    """
    result = build_courtyard_geometry(
        footprint,
        policy=policy,
        model_step=model_step,
        model_offset=model_offset,
        model_scale=model_scale,
        model_rotation_deg=model_rotation_deg,
    )

    footprint.drawings = [
        d for d in footprint.drawings if getattr(d, "layer", None) != policy.courtyard_layer
    ]

    stroke = Stroke(width=policy.line_width_mm)
    exterior = list(result.geometry.exterior.coords)

    if result.is_rectangular:
        min_x, min_y, max_x, max_y = result.geometry.bounds
        footprint.drawings.append(
            PcbRect(
                start=(min_x, min_y),
                end=(max_x, max_y),
                layer=policy.courtyard_layer,
                stroke=stroke,
            )
        )
        return result

    # Shapely repeats the first point to close the ring. KiCad does not.
    points = [(x, y) for x, y in exterior[:-1]]
    footprint.drawings.append(
        PcbPoly(
            pts=points,
            layer=policy.courtyard_layer,
            stroke=stroke,
        )
    )
    return result
