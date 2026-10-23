"""
copper_pad_loc.py

Extracts copper pad locations and sizes from a parsed footprint node.
"""

from collections.abc import Iterator
from dataclasses import dataclass


@dataclass
class PadLocation:
    """
    Position and size of a signle copper pad.
    """

    at_x: float
    at_y: float
    rot_deg: float
    size_w: float
    size_h: float


def _iterate_pad_nodes(fp_node: list) -> Iterator[list]:
    """
    Yield each pad child of a footprint node.
    """
    for node in fp_node:
        if isinstance(node, list) and node and node[0] == "pad":
            yield node


def _parse_pad(node: list) -> PadLocation | None:
    """
    Read one pad's position/rotation/size, or return None is size is 0.
    """
    at_x = at_y = rotation_degree = size_width = size_height = 0.0

    for sub in node:
        if not isinstance(sub, list) or not sub:
            continue

        tag = sub[0]
        if tag == "at":
            at_x = float(sub[1])
            at_y = float(sub[2])
            rotation_degree = float(sub[3]) if len(sub) > 3 else 0.0

        elif tag == "size":
            size_width = float(sub[1])
            size_height = float(sub[2])

    if size_width and size_height:
        return PadLocation(at_x, at_y, rotation_degree, size_width, size_height)

    return None


def get_pad_locations(fp_node: list) -> list[PadLocation]:
    """
    Extract the position and size of every copper pad in a footprint.

    :param fp_node: Parsed footprint s-expression as a nested list, as returned by
        :func:`~Parser.parser_fp.parse_expression`.
    :returns: List of :class:`PadLocation` instances, one per pad that has a non-zero size. Returns
        an empty list if no pads are found.
    """
    pads = []

    for node in _iterate_pad_nodes(fp_node):
        pad = _parse_pad(node)
        if pad is not None:
            pads.append(pad)

    return pads
