"""
calculate_layers.py

Extracts 2D outline geometry from the "courtyard_old" (Altium's Courtyard layer)
and "assembly" (Altium's Assembly layer) in a parsed KiCad footprint node.

The actual KiCad layer name for each role is configurable via
:class:`config_loader.Config`.
"""

import math
from collections.abc import Iterator

from shapely.geometry import LineString, MultiPoint, MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize_full, unary_union

_COURTYARD_OLD_DEFAULT = "User.15"
_ASSEMBLY_DEFAULT = "User.13"

_DETERMINANT_EPSILON = 1e-10  # collinearity threshold in _circle_through_3_points
_ARC_SAMPLE_COUNT = 32  # segments per arc when polygonizing
_CIRCLE_BUFFER_RESOLUTION = 64  # vertices per circle quadrant for fp_circle to polygon

_SNAP_GRID = 0.04  # mm - closes near-miss arc/line junctions from imported file's figures
# 0.04 mm provides the most accuracy and consistency during testing with real .kicad_mod footprints

_SNAP_TOLERANCE_FACTOR = 1.5  # to be multiplied with _SNAP_GRID to calculate unsnap tolerance
_SNAP_PRECISION = 6  # round digits after grid snap

GRAPHIC_TAGS = (
    "fp_line",
    "fp_arc",
    "fp_poly",
    "fp_rect",
    "fp_circle",
)  # KiCad's vocabulary for tagging graphic types
# using tuple instead of list because it is intended to be immutable.


def _snap_point(pt: tuple[float, float], grid: float = _SNAP_GRID) -> tuple[float, float]:
    x, y = pt
    return (
        round(round(x / grid) * grid, _SNAP_PRECISION),
        round(round(y / grid) * grid, _SNAP_PRECISION),
    )


def _circle_through_3_points(
    p1: tuple[float, float], p2: tuple[float, float], p3: tuple[float, float]
) -> tuple[float, float, float] | None:
    """Return (centre_x, centre_y, radius) of the circle passing through three points, or None if
    the points are collinear."""

    ax, ay = p1
    bx, by = p2
    cx, cy = p3
    D = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(D) < _DETERMINANT_EPSILON:
        return None

    centre_x = (
        (ax**2 + ay**2) * (by - cy) + (bx**2 + by**2) * (cy - ay) + (cx**2 + cy**2) * (ay - by)
    ) / D
    centre_y = (
        (ax**2 + ay**2) * (cx - bx) + (bx**2 + by**2) * (ax - cx) + (cx**2 + cy**2) * (bx - ax)
    ) / D

    return centre_x, centre_y, math.hypot(ax - centre_x, ay - centre_y)


def _sample_arc(
    start: tuple[float, float],
    mid: tuple[float, float],
    end: tuple[float, float],
    n: int = _ARC_SAMPLE_COUNT,
) -> list[tuple[float, float]]:
    """Sample 'n+1' points along the arc defined by `start`, a midpoint on the arc, and `end`."""

    circle = _circle_through_3_points(start, mid, end)
    if circle is None:
        return [start, mid, end]

    centre_x, centre_y, r = circle

    # Convert each input point to its angle around the circumcentre.
    a1 = math.atan2(start[1] - centre_y, start[0] - centre_x)
    am = math.atan2(mid[1] - centre_y, mid[0] - centre_x)
    a2 = math.atan2(end[1] - centre_y, end[0] - centre_x)

    # Arcs can either start and end in clockwise or counter-clockwise direction.
    # Two sweeps are used to determine the correct direction.
    # If a sweep passes through the midpoint, it is the correct direction.
    counter_clockwise_sweep = (a2 - a1) % (2 * math.pi)
    if ((am - a1) % (2 * math.pi)) <= counter_clockwise_sweep:
        angles = [a1 + counter_clockwise_sweep * i / n for i in range(n + 1)]

    else:
        clockwise_sweep = (a1 - a2) % (2 * math.pi)
        angles = [a1 - clockwise_sweep * i / n for i in range(n + 1)]

    return [(centre_x + r * math.cos(a), centre_y + r * math.sin(a)) for a in angles]


# --- helpers for _get_layer_geometry --------------------------------------


def _node_layer(node: list) -> str | None:
    """
    Return the layer name of a graphic node, or None if absent.
    """
    for sub in node:
        if isinstance(sub, list) and sub and sub[0] == "layer":
            return str(sub[1])

    return None


def _iterate_layer_nodes(fp_node: list, layer_name: str) -> Iterator[list]:
    """
    Yield each graphic primitive on layer_name from a footprint.
    """
    for node in fp_node:
        if not isinstance(node, list) or not node:
            continue

        if node[0] not in GRAPHIC_TAGS:
            continue

        if _node_layer(node) != layer_name:
            continue

        yield node


def _extract_coords(node: list) -> dict:
    """
    Pull start / end / mid / center / points keys out of a graphic node.
    """
    coords: dict = {}
    for sub in node:
        if not isinstance(sub, list) or not sub:
            continue

        key = sub[0]
        if key in ("start", "end", "mid", "center") and len(sub) >= 3:
            coords[key] = (float(sub[1]), float(sub[2]))

        elif key == "points":
            coords["points"] = [
                (float(xy[1]), float(xy[2]))
                for xy in sub[1:]
                if isinstance(xy, list) and xy and xy[0] == "xy" and len(xy) >= 3
            ]

    return coords


def _circle_area(coords: dict) -> BaseGeometry | None:
    if "center" not in coords or "end" not in coords:
        return None

    centre_x, centre_y = coords["center"]
    radius = math.hypot(coords["end"][0] - centre_x, coords["end"][1] - centre_y)

    return Point(centre_x, centre_y).buffer(radius, resolution=_CIRCLE_BUFFER_RESOLUTION)


def _rect_area(coords: dict) -> Polygon | None:
    if "start" not in coords or "end" not in coords:
        return None

    x1, y1 = coords["start"]
    x2, y2 = coords["end"]

    return Polygon([(x1, y1), (x2, y1), (x2, y2), (x1, y2)])


def _poly_area(coords: dict) -> Polygon | None:
    points = coords.get("points", [])

    if len(points) < 3:
        return None

    return Polygon(points)


def _line_segment(coords: dict) -> tuple[LineString | None, list[tuple[float, float]]]:
    if "start" not in coords or "end" not in coords:
        return None, []

    originals = [coords["start"], coords["end"]]
    start = _snap_point(coords["start"])
    end = _snap_point(coords["end"])

    return (LineString([start, end]) if start != end else None), originals


def _arc_segment(coords: dict) -> tuple[LineString | None, list[tuple[float, float]]]:
    if not all(k in coords for k in ("start", "mid", "end")):
        return None, []

    arc_points = _sample_arc(coords["start"], coords["mid"], coords["end"])
    originals = list(arc_points)

    arc_points[0] = _snap_point(coords["start"])
    arc_points[-1] = _snap_point(coords["end"])

    return LineString(arc_points), originals


_AREA_BUILDERS = {
    "fp_circle": _circle_area,
    "fp_rect": _rect_area,
    "fp_poly": _poly_area,
}

_LINE_BUILDERS = {
    "fp_line": _line_segment,
    "fp_arc": _arc_segment,
}


def _close_open_lines(
    open_lines: list[LineString],
    original_points: list[tuple[float, float]],
) -> list[BaseGeometry]:
    """
    Polygonize the accumulated open lines; fall back to a convex hull when nothing closes
    """
    if not open_lines:
        return []

    polys, dangles, cuts, _ = polygonize_full(unary_union(open_lines))
    if polys.is_empty:
        return [MultiPoint(original_points).convex_hull] if original_points else []

    result: list[BaseGeometry] = list(polys.geoms)
    leftover = [
        point
        for collection in (dangles, cuts)
        if not collection.is_empty
        for line in collection.geoms
        for point in line.coords
    ]

    if leftover:
        result.append(MultiPoint(leftover).convex_hull)

    return result


# --- helpers for _unsnap_to_originals -------------------------------------


def _snap_to_nearest_original(
    x: float,
    y: float,
    original_points: list[tuple[float, float]],
    tolerance_square: float,
) -> tuple[float, float]:
    best: tuple[float, float] | None = None
    best_distance_squared = tolerance_square + 1.0

    for point_x, point_y in original_points:
        distance_squared = (point_x - x) ** 2 + (point_y - y) ** 2
        if distance_squared < best_distance_squared:
            best_distance_squared, best = distance_squared, (point_x, point_y)

    if best is not None and best_distance_squared <= tolerance_square:
        return best

    return (x, y)


def _fix_ring(
    coords: list[tuple[float, float]],
    original_points: list[tuple[float, float]],
    tolerance_square: float,
) -> list[tuple[float, float]]:
    return [_snap_to_nearest_original(x, y, original_points, tolerance_square) for x, y in coords]


def _unsnap_to_originals(
    geometry: BaseGeometry | None,
    original_points: list[tuple[float, float]],
    tolerance: float | None = None,
) -> BaseGeometry | None:
    """
    Replace each vertex of ``geometry`` with the nearest original (unsnapped) point within
    ``tolerance``.
    Restores precision lost to the snap-grid rounding done inside :func:`_get_layer_geometry`,
    without disturbing the topology produced by ``polygonize_full``.
    """
    if geometry is None or geometry.is_empty or not original_points:
        return geometry

    if tolerance is None:
        tolerance = _SNAP_GRID * _SNAP_TOLERANCE_FACTOR

    tolerance_square = tolerance * tolerance
    if isinstance(geometry, Polygon):
        exterior = _fix_ring(
            [(x, y) for x, y, *_ in geometry.exterior.coords], original_points, tolerance_square
        )
        interiors = [
            _fix_ring([(x, y) for x, y, *_ in ring.coords], original_points, tolerance_square)
            for ring in geometry.interiors
        ]

        return Polygon(exterior, interiors)

    if isinstance(geometry, MultiPolygon):
        unsnapped = [_unsnap_to_originals(p, original_points, tolerance) for p in geometry.geoms]
        valid = [p for p in unsnapped if isinstance(p, Polygon)]
        return MultiPolygon(valid) if valid else None

    return geometry


def _get_layer_geometry(fp_node: list, layer_name: str) -> BaseGeometry | None:
    """
    Build Shapely area geometry for every element on layer_name.

    Closed primitives (fp_circle, fp_rect, fp_poly) become area objects directly.
    Open primitives (fp_line, fp_arc) are assembled into LineStrings with snapped endpoints.
    Segments that don't close into a polygon contribute their endpoints via convex hull.
    """
    area_geometries: list[BaseGeometry] = []
    open_lines: list[LineString] = []
    original_points: list[tuple[float, float]] = []

    for node in _iterate_layer_nodes(fp_node, layer_name):
        tag = node[0]
        coords = _extract_coords(node)

        if tag in _AREA_BUILDERS:
            area = _AREA_BUILDERS[tag](coords)
            if area is not None:
                area_geometries.append(area)

        else:
            line, originals = _LINE_BUILDERS[tag](coords)
            if line is not None:
                open_lines.append(line)
            original_points.extend(originals)

    area_geometries.extend(_close_open_lines(open_lines, original_points))
    result = unary_union(area_geometries) if area_geometries else None
    return _unsnap_to_originals(result, original_points)


def get_courtyard_old(
    fp_node: list, layer_name: str = _COURTYARD_OLD_DEFAULT
) -> BaseGeometry | None:
    """
        Extract the 2D outline geometry of the "courtyard_old".
    ry.geoms]
        :param fp_node: Parsed footprint s-expression as a nested list.
        :param layer_name: KiCad layer name carrying the courtyard_old role.
        :returns: Shapely geometry representing the union of all graphic elements on that layer, or
            ``None`` if the layer is absent.
    """
    return _get_layer_geometry(fp_node, layer_name)


def get_assembly(fp_node: list, layer_name: str = _ASSEMBLY_DEFAULT) -> BaseGeometry | None:
    """
    Extract the 2D outline geometry of the "assembly" role (Altium's
    Assembly layer, default ``User.13``).

    :param fp_node: Parsed footprint s-expression as a nested list.
    :param layer_name: KiCad layer name carrying the assembly role.
    :returns: Shapely geometry representing the union of all graphic elements on that layer, or
        ``None`` if the layer is absent.
    """
    return _get_layer_geometry(fp_node, layer_name)
