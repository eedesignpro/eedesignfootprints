"""
exporter.py

Writes the chosen courtyard back into a .kicad_mod file.

The file is read and written with `eedesigncore`, which writes the same text KiCad writes.
Every number outside the courtyard keeps its original text. Existing courtyard graphics are
removed first, then the new courtyard polygons are added.

The new file goes to a temporary file in the same folder. It must load again before it
replaces the original in one step, so a failed write leaves the original file as it was.
"""

import os
import tempfile
from pathlib import Path

from eedesigncore import Footprint
from eedesigncore.common.models import Stroke
from eedesigncore.mod import PcbArc, PcbCircle, PcbLine, PcbPoly, PcbRect

# Fixed collections of unique valid keys for Kicad's courtyard
# frozensets are used over enums as they better fit the purpose and provide cleaner expressions.
_FRONT_COURTYARD_LAYERS = frozenset({"F.Courtyard", "F.CrtYd"})
_BACK_COURTYARD_LAYERS = frozenset({"B.Courtyard", "B.CrtYd"})
_ALL_COURTYARD_LAYERS = _FRONT_COURTYARD_LAYERS | _BACK_COURTYARD_LAYERS

# The graphic types the old parser path matched by tag: fp_line, fp_arc, fp_poly, fp_rect,
# fp_circle.
_GRAPHIC_TYPES = (PcbLine, PcbArc, PcbPoly, PcbRect, PcbCircle)


def _is_courtyard(drawing: object, layers: frozenset[str] = _ALL_COURTYARD_LAYERS) -> bool:
    return isinstance(drawing, _GRAPHIC_TYPES) and getattr(drawing, "layer", None) in layers


def strip_existing_courtyard(
    footprint: Footprint, layers: frozenset[str] = _ALL_COURTYARD_LAYERS
) -> None:
    """
    Drop every existing courtyard graphic from a footprint, in place.

    :param footprint: The footprint read with `eedesigncore`.
    :param layers: Which courtyard layer names to remove. Defaults to both front and back.
    """
    footprint.drawings = [d for d in footprint.drawings if not _is_courtyard(d, layers)]


def _child(node: list, tag: str) -> list | None:
    for sub in node:
        if isinstance(sub, list) and sub and sub[0] == tag:
            return sub
    return None


def fp_poly_node_to_pcb_poly(node: list) -> PcbPoly:
    """
    Convert one ``fp_poly`` node from :func:`geometry_to_fp_poly_nodes` to an `eedesigncore`
    polygon.

    :param node: ``['fp_poly', ['pts', ['xy', x, y], ...], ['stroke', ['width', w], ...], ['fill',
        ...],
        ['layer', name], ['uuid', id]]``.
    """
    pts_node = _child(node, "pts") or ["pts"]
    points = [
        (float(xy[1]), float(xy[2]))
        for xy in pts_node[1:]
        if isinstance(xy, list) and xy[0] == "xy"
    ]

    stroke_node = _child(node, "stroke") or ["stroke"]
    width_node = _child(stroke_node, "width")
    width = float(width_node[1]) if width_node else 0.0

    layer_node = _child(node, "layer")
    uuid_node = _child(node, "uuid")

    return PcbPoly(
        pts=points,
        stroke=Stroke(width=width),
        layer=str(layer_node[1]) if layer_node else "F.CrtYd",
        id=str(uuid_node[1]) if uuid_node else None,
    )


def _replace_file(footprint: Footprint, path: Path) -> None:
    """Write to a temporary file beside ``path``, check it loads, then replace ``path``."""
    handle, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(handle)
    temp = Path(temp_name)
    try:
        footprint.to_file(temp)
        Footprint.from_file(temp)
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def export_courtyard(path: Path, courtyard_nodes: list, wipe_back_courtyard: bool = True) -> None:
    """
    Write the chosen courtyard back to disk.

    :param path: Path of the .kicad_mod file to update.
    :param courtyard_nodes: List of ``fp_poly`` nodes for the chosen candidate.
    :param wipe_back_courtyard: When True (default), also strip back courtyard alongside front
        courtyard.
    :returns: `None`.
    """
    layers = _ALL_COURTYARD_LAYERS if wipe_back_courtyard else _FRONT_COURTYARD_LAYERS

    footprint = Footprint.from_file(path)
    strip_existing_courtyard(footprint, layers)
    footprint.drawings.extend(fp_poly_node_to_pcb_poly(node) for node in courtyard_nodes)

    _replace_file(footprint, path)
