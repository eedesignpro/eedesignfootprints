"""
project_step_model.py

Projects a 3D STEP model into a top-down 2D silhouettes:

"""

import math
import os
import re
import tempfile
from typing import Any

from shapely.geometry import MultiPoint
from shapely.geometry.base import BaseGeometry

_TESSELLATION_TOLERANCE_MM = 0.1  # cadquery chord tolerance for STEP vertex sampling


def _load_vertices(step_bytes: bytes) -> list:
    """Return [(x, y, z), ...] from the STEP bytes via cadquery tessellation;
    falls back to a regex parse of CARTESIAN_POINT lines.
    """
    try:
        import cadquery as cq
    except ImportError:
        pass
    else:
        with tempfile.NamedTemporaryFile(suffix=".step", delete=False) as f:
            f.write(step_bytes)
            temp = f.name
        try:
            result = cq.importers.importStep(temp)
            shape: Any = result.val()  # cadquery's union type - treat as duck-typed
            try:
                vertices, _ = shape.tessellate(_TESSELLATION_TOLERANCE_MM)
                return [(v.x, v.y, v.z) for v in vertices]
            except Exception:
                vals: list[Any] = result.vertices().vals()
                return [(v.X, v.Y, v.Z) for v in vals]
        finally:
            os.unlink(temp)

    text = step_bytes.decode("ascii", errors="ignore")
    pattern = re.compile(
        r"CARTESIAN_POINT\s*\([^,]+,\s*\(\s*"
        r"([+-]?\d+\.?\d*(?:[Ee][+-]?\d+)?)\s*,\s*"
        r"([+-]?\d+\.?\d*(?:[Ee][+-]?\d+)?)\s*,\s*"
        r"([+-]?\d+\.?\d*(?:[Ee][+-]?\d+)?)"
    )
    return [(float(m[1]), float(m[2]), float(m[3])) for m in pattern.finditer(text)]


def _apply_transform(
    points: list[tuple[float, float, float]],
    offset: tuple[float, float, float],
    scale: tuple[float, float, float],
    rotate_deg: tuple[float, float, float],
) -> list[tuple[float, float, float]]:
    """Place each 3D model point in footprint coordinates, the way KiCad does.

    KiCad builds the model matrix as translate(offset), then rotate Z, Y, X by the
    NEGATIVE angles, then scale (``3d-viewer/3d_rendering/opengl/render_3d_opengl.cpp``,
    ``get3dModelsFromFootprint``). Applied to a point, that is: scale, rotate X by -rx,
    rotate Y by -ry, rotate Z by -rz, add the offset. The 3D frame has Y up and the
    footprint has Y down (the same function places the footprint at ``-pos.y``), so the
    last step negates Y. The returned X and Y are footprint coordinates. Z stays in the
    3D frame.
    """

    scale_x, scale_y, scale_z = scale
    offset_x, offset_y, offset_z = offset
    rotate_x, rotate_y, rotate_z = (math.radians(-a) for a in rotate_deg)

    cosx, sinx = math.cos(rotate_x), math.sin(rotate_x)
    cosy, siny = math.cos(rotate_y), math.sin(rotate_y)
    cosz, sinz = math.cos(rotate_z), math.sin(rotate_z)

    out = []
    for x, y, z in points:
        # Scale along each axis independently
        x *= scale_x
        y *= scale_y
        z *= scale_z

        # Right-hand rotation about X, then Y, then Z, each by the negative angle
        y, z = y * cosx - z * sinx, y * sinx + z * cosx
        x, z = x * cosy + z * siny, -x * siny + z * cosy
        x, y = x * cosz - y * sinz, x * sinz + y * cosz

        # Offset in the 3D frame, then flip Y into the footprint frame
        out.append((x + offset_x, -(y + offset_y), z + offset_z))
    return out


def project_step_model(
    step_bytes: bytes,
    offset: tuple[float, float, float] = (0, 0, 0),
    scale: tuple[float, float, float] = (1, 1, 1),
    rotate_deg: tuple[float, float, float] = (0, 0, 0),
) -> BaseGeometry | None:
    """
    Project a STEP model to its top-down and contact 2D silhouettes.

    :param step_bytes: Raw uncompressed STEP file bytes.
    :param offset: ``(x, y, z)`` from the (model (offset ...)) node.
    :param scale: ``(x, y, z)`` from the (model (scale ...)) node.
    :param rotate_deg; ``(x, y, z)`` Euler angles in degrees from the (model (rotate ...)) node.
    :returns: Shapely convex-hull geometry, or `None` if no vertices were available.
    """

    points = _load_vertices(step_bytes)
    if not points:
        return None

    points = _apply_transform(points, offset, scale, rotate_deg)
    points_2d = [(x, y) for x, y, _ in points]

    return MultiPoint(points_2d).convex_hull if points_2d else None
