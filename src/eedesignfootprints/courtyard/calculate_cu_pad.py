"""
calculate_cu_pad.py

Converts copper pad locations into a Shapely union polygon.
"""

import math
import warnings

from shapely.errors import ShapelyError
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from eedesignfootprints.courtyard.copper_pad_loc import PadLocation


def _rotate_2d(points: list, angle_deg: float) -> list:
    """Rotate each point about the origin, the way KiCad rotates a pad.

    KiCad's ``RotatePoint`` (``libs/kimath/src/trigo.cpp``) computes
    ``x' = x*cos + y*sin`` and ``y' = y*cos - x*sin``. The footprint Y axis points
    down, so this turns a pad counter-clockwise on screen for a positive angle.
    The ordinary math formula turns it the other way and mirrors a rectangular pad
    at any angle that is not a multiple of 90 degrees.
    """
    if angle_deg == 0:
        return points

    r = math.radians(angle_deg)
    c, s = math.cos(r), math.sin(r)

    return [(x * c + y * s, y * c - x * s) for x, y in points]


def _is_valid_pad(pad: PadLocation) -> bool:
    """Return True when the pad's geometry can form a non-degenerate polygon."""
    # Size must be strictly positive. A non-positive width or height collapses the Polygon to a
    # line or point.
    if pad.size_w <= 0 or pad.size_h <= 0:
        return False
    return all(math.isfinite(v) for v in (pad.at_x, pad.at_y, pad.rot_deg, pad.size_w, pad.size_h))


def pad_polygon(pad: PadLocation) -> Polygon | None:
    """
    Build the bounding-box polygon for a single copper pad.

    The bounding box is computed as an axis-aligned rectangle of the pad's width and height,
    then rotated by the pad's placement angle and translated to its centre position.

    :param pad: Pad location and size data.
    :return: Shapely ``Polygon`` representing the rotated bounding box of the pad in
        footprint coordinates.
    """
    if not _is_valid_pad(pad):
        warnings.warn(f"Skipping invalid pad: {pad!r}", RuntimeWarning, stacklevel=2)
        return None

    half_width, half_height = (
        pad.size_w / 2.0,
        pad.size_h / 2.0,
    )  # divide pad's width and height by 2 to calculate half-width and half-height

    corners = [
        (-half_width, -half_height),
        (half_width, -half_height),
        (half_width, half_height),
        (-half_width, half_height),
    ]
    corners = _rotate_2d(corners, pad.rot_deg)
    corners = [(x + pad.at_x, y + pad.at_y) for x, y in corners]

    try:
        return Polygon(corners)
    except (ValueError, ShapelyError):
        return None


def calculate_cu_pad_union(pad_locations: list[PadLocation]) -> BaseGeometry | None:
    """
    Compute the union of all copper pad bounding polygons.

    :param pad_locations: List of pad locations as returned by
        :func:`~Parser.copper_pad_loc.get_pad_locations`.
    :returns: Shapely geometry representing the union of all pad bounding boxes, or ``None`` if the
        list is empty.
    """
    polys = [poly for poly in (pad_polygon(p) for p in pad_locations) if poly is not None]

    if not polys:
        return None

    try:
        return unary_union(polys)
    except (ValueError, ShapelyError):
        return None
