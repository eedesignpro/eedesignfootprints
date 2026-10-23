"""
courtyard_generator.py

Turns Shapely courtyard geometries into KiCad ``fp_poly`` nodes.
"""

import uuid

from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry, BaseMultipartGeometry

from eedesignfootprints.courtyard.parser import QuotedStr

_WRITE_SNAP_GRID_MM = 0.005  # snap output coords to 0.005 mm before writing
_WRITE_SNAP_PRECISION = 6  # round digits after grid snap (matches calculator)
_DEFAULT_STROKE_WIDTH_MM = 0.05  # KiCad's standard courtyard stroke width
_DEFAULT_COURTYARD_LAYER = "F.CrtYd"  # KiCad's name for Front Courtyard layer


def _snap(v: float, grid: float = _WRITE_SNAP_GRID_MM) -> float:
    return round(round(v / grid) * grid, _WRITE_SNAP_PRECISION)


def _polygon_to_fp_poly(polygon: Polygon, layer: str, width: float) -> list:
    coords = list(polygon.exterior.coords)
    if coords[0] == coords[-1]:
        coords = coords[:-1]

    pts: list[str | list] = ["pts"]
    for x, y in coords:
        pts.append(["xy", _snap(x), _snap(y)])

    return [
        "fp_poly",
        pts,
        ["stroke", ["width", width], ["type", "default"]],
        ["fill", "no"],
        ["layer", QuotedStr(layer)],
        ["uuid", QuotedStr(str(uuid.uuid4()))],
    ]


def geometry_to_fp_poly_nodes(
    geometry: BaseGeometry,
    layer: str = _DEFAULT_COURTYARD_LAYER,
    width: float = _DEFAULT_STROKE_WIDTH_MM,
) -> list:
    """
    Convert a Shapely geometry to a list of fp_poly nodes.

    :param geometry: Polygon, MultiPolygon, or GeometryCollection.
    :param layer: KiCad layer name written into every node.
    :param width: Stroke width in millimetres.
    :returns: List of fp_poly s-expression nodes (one per Polygon part).
    """
    if isinstance(geometry, Polygon):
        return [_polygon_to_fp_poly(geometry, layer, width)]

    if isinstance(geometry, MultiPolygon):
        return [_polygon_to_fp_poly(p, layer, width) for p in geometry.geoms]

    if isinstance(geometry, BaseMultipartGeometry):
        polys = [g for g in geometry.geoms if isinstance(g, Polygon)]
        return [_polygon_to_fp_poly(p, layer, width) for p in polys]

    return []  # not a polygonal geometry -> nothing to emit
