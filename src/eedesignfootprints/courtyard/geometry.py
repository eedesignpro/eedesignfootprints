"""
geometry.py

Pure Shapely helpers shared by every courtyard caller.

Nothing here reads a file, parses an s-expression, or prompts a user. Two callers use
these functions:

- ``eedesignfootprints.courtyard.build_courtyard``, the Altium import path. It compares an
  existing Altium courtyard against the copper pads, the assembly outline, and the 3D
  projection.
- ``eedesignfootprints.courtyard.generate``, the generator path. It builds a courtyard from a
  footprint that has none.

The two paths ask different questions and share the same geometry. Keeping the geometry in
one module means a tolerance change reaches both.
"""

import math

from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

CLOSE_DIST_MM = 1.0
"""Closes sub-millimeter gaps between disconnected parts after an outset."""

OUTSET_SIMPLIFY_TOLERANCE_MM = 0.001
"""Smooths buffer artifacts left by :func:`outset`."""

RECT_SIMPLIFY_TOLERANCE_MM = 0.05
"""Collapses near-collinear vertices before a rectangle test."""

RECTANGLE_ANGLE_TOLERANCE = 0.02
"""``abs(cos(theta))`` must be at or below this for a corner to count as 90 degrees."""

CONTAINMENT_AREA_TOLERANCE_MM2 = 0.01
"""Area of inner geometry allowed to fall outside the outer geometry."""

RECTANGLE_CORNERS = 4

SNAP_EPSILON = 1e-6
"""
How close to a grid multiple counts as already on the grid, in grid units.

:func:`bounding_rectangle` snaps outward. A value that a buffer pass overshot by one
floating-point step would otherwise jump a whole grid division. The close-then-open pass in
:func:`outset` produces exactly that: two disjoint pads outset to 0.93 arrive as
0.9300000000000001, and a bare ``ceil`` on a 0.01 grid returns 0.94.

At the default 0.01 mm grid this epsilon is 1e-8 mm, which is far below any real dimension.
"""


JOIN_STYLES = ("mitre", "round", "bevel")
"""Shapely join styles a caller may pick. ``mitre`` keeps a corner square."""


def outset(
    geometry: BaseGeometry | None,
    outset_mm: float,
    join_style: str = "mitre",
) -> BaseGeometry | None:
    """
    Outset ``geometry`` by ``outset_mm`` and return a simplified single polygon.

    :param geometry: The geometry to grow. ``None`` or empty returns ``None``.
    :param outset_mm: The distance to grow by, in millimeters.
    :param join_style: ``mitre`` keeps a right-angled corner square, which suits a chip or
        any part whose courtyard is a plain rectangle. ``round`` rounds every convex corner
        by the outset distance, which some house styles prefer and which reads more clearly
        on a dense board. ``bevel`` cuts the corner off.
    :returns: One simplified polygon, or ``None``.
    :raises ValueError: ``join_style`` is not one of :data:`JOIN_STYLES`.
    """
    if join_style not in JOIN_STYLES:
        raise ValueError(f"join_style {join_style!r} is not one of {', '.join(JOIN_STYLES)}")

    if geometry is None or geometry.is_empty:
        return None

    out = geometry.buffer(outset_mm, join_style=join_style)

    if not isinstance(out, Polygon):
        out = out.buffer(CLOSE_DIST_MM, join_style=join_style).buffer(
            -CLOSE_DIST_MM, join_style=join_style
        )

    return out.simplify(OUTSET_SIMPLIFY_TOLERANCE_MM, preserve_topology=True)


def is_rectangle(geometry: BaseGeometry | None) -> bool:
    """
    Return True when ``geometry`` simplifies to a four-cornered polygon with right angles.

    The test runs after a simplify pass, so a polygon carrying redundant collinear vertices
    still counts as a rectangle. A rotated rectangle counts too, because the test measures
    corner angles rather than axis alignment.
    """
    if geometry is None or geometry.is_empty or not isinstance(geometry, Polygon):
        return False

    simplified = geometry.simplify(RECT_SIMPLIFY_TOLERANCE_MM, preserve_topology=True)

    if not isinstance(simplified, Polygon):
        return False

    coords = list(simplified.exterior.coords)

    # Shapely's exterior ring repeats its first point at the end to close the loop.
    # Therefore, a true rectangle has 4 corners + 1 closing duplicate = 5 entries.
    if len(coords) != RECTANGLE_CORNERS + 1:
        return False

    # At each corner 'b', build edge vectors to the previous 'a' and next 'c' corners.
    # A small tolerance absorbs floating-point drift from polygon simplification.
    for i in range(RECTANGLE_CORNERS):
        a = coords[(i - 1) % RECTANGLE_CORNERS]
        b = coords[i]
        c = coords[(i + 1) % RECTANGLE_CORNERS]

        edge_prev = (a[0] - b[0], a[1] - b[1])
        edge_next = (c[0] - b[0], c[1] - b[1])

        len_prev = math.hypot(*edge_prev)
        len_next = math.hypot(*edge_next)

        # A zero-length edge means two adjacent corners coincide and the polygon collapsed.
        if len_prev == 0 or len_next == 0:
            return False

        dot = edge_prev[0] * edge_next[0] + edge_prev[1] * edge_next[1]
        cos_theta = dot / (len_prev * len_next)

        if abs(cos_theta) > RECTANGLE_ANGLE_TOLERANCE:
            return False

    return True


def contains(outer: BaseGeometry | None, inner: BaseGeometry | None) -> bool:
    """
    Return True when ``outer`` covers ``inner`` within
    :data:`CONTAINMENT_AREA_TOLERANCE_MM2`.

    An empty or missing ``inner`` is covered by definition. An empty or missing ``outer``
    covers nothing.
    """
    if outer is None or outer.is_empty:
        return False

    if inner is None or inner.is_empty:
        return True

    return inner.difference(outer).area <= CONTAINMENT_AREA_TOLERANCE_MM2


def _snap_outward(value_mm: float, grid_mm: float, rounder) -> float:
    """
    Snap ``value_mm`` to the ``grid_mm`` grid using ``rounder``, which is floor or ceil.

    A value already on the grid within :data:`SNAP_EPSILON` stays put. Without that check a
    floating-point overshoot of one step would move the edge a whole grid division.
    """
    quotient = value_mm / grid_mm
    nearest = round(quotient)

    if abs(quotient - nearest) < SNAP_EPSILON:
        return nearest * grid_mm

    return rounder(quotient) * grid_mm


def bounding_rectangle(geometry: BaseGeometry | None, grid_mm: float = 0.0) -> Polygon | None:
    """
    Return the axis-aligned bounding rectangle of ``geometry``.

    A courtyard for a chip package is a rectangle by convention, and the outset of a pad
    union is a rectangle in all but its corner artifacts. This function states the
    rectangle exactly rather than leaving the caller to trust a simplify pass.

    :param geometry: The geometry to bound. ``None`` or empty returns ``None``.
    :param grid_mm: Snap each edge outward to this grid. Zero leaves the value untouched.
        A courtyard grows to the grid and never shrinks, so the result still encloses the
        input.
    :returns: A four-cornered ``Polygon``, or ``None``.
    """
    if geometry is None or geometry.is_empty:
        return None

    min_x, min_y, max_x, max_y = geometry.bounds

    if grid_mm > 0:
        min_x = _snap_outward(min_x, grid_mm, math.floor)
        min_y = _snap_outward(min_y, grid_mm, math.floor)
        max_x = _snap_outward(max_x, grid_mm, math.ceil)
        max_y = _snap_outward(max_y, grid_mm, math.ceil)

    return Polygon(
        [
            (min_x, min_y),
            (max_x, min_y),
            (max_x, max_y),
            (min_x, max_y),
        ]
    )
