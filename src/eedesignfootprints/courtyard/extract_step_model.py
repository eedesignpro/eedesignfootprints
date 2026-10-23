"""
extract_step_model.py

Decodes and decompresses the base64/zstd embedded STEP file from a parsed footprint node,
and reads the model placement transform.
"""

import base64
from collections.abc import Iterator

import zstandard

_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
_MAX_DECOMPRESS = 64 * 1024 * 1024
_TRANSFORM_TAGS = (
    "offset",
    "scale",
    "rotate",
)  # tuple because we're only looking for these immutable tags

Vector_3 = tuple[
    float, float, float
]  # Vector data structure to hold values for x, y, z coordinates.
_DEFAULT_TRANSFORM: tuple[Vector_3, Vector_3, Vector_3] = (
    (0.0, 0.0, 0.0),
    (1.0, 1.0, 1.0),
    (0.0, 0.0, 0.0),
)  # Default values for `offset`, `scale`, `rotate`.
# Each of these is a distinct Vector_3, which is used to apply to the model's x, y, z coordinates.


def _iterate_embedded_files(fp_node: list) -> Iterator[list]:
    """Yield each file child under any embedded_files block."""
    for node in fp_node:
        if not isinstance(node, list) or not node or node[0] != "embedded_files":
            continue

        for file_node in node[1:]:
            if isinstance(file_node, list) and file_node and file_node[0] == "file":
                yield file_node


def _read_embedded_file(file_node: list) -> tuple[str, list[str]]:
    """Return (name, base64_chunks) from a file node."""
    name = ""
    chunks: list[str] = []

    for part in file_node[1:]:
        if not isinstance(part, list) or not part:
            continue

        if part[0] == "name" and len(part) > 1:
            name = str(part[1])

        elif part[0] == "data":
            chunks.extend(c for c in part[1:] if isinstance(c, str))

    return name, chunks


def _decode_step_payload(b64_chunks: list[str]) -> bytes | None:
    """Decode base64 chunks and zstd-decompress if needed, or `None` on malformed data."""
    raw_b64 = "".join(b64_chunks).translate(str.maketrans("", "", " \t\r\n"))

    try:
        compressed = base64.b64decode(raw_b64, validate=False)
    except ValueError:
        return None

    if compressed[:4] != _ZSTD_MAGIC:
        return compressed

    try:
        return zstandard.ZstdDecompressor().decompress(compressed, max_output_size=_MAX_DECOMPRESS)
    except zstandard.ZstdError:
        return None


def extract_step_bytes(fp_node: list) -> bytes | None:
    """
    Pull the first embedded ``.STEP`` file out of the footprint.


    :param fp_node: Parsed footprint s-expression as a nested list.
    :returns: Raw uncompressed STEP file bytes, or ``None`` if not embedded model is present.
    """
    for file_node in _iterate_embedded_files(fp_node):
        name, b64_chunks = _read_embedded_file(file_node)

        if name.upper().endswith(".STEP") and b64_chunks:
            return _decode_step_payload(b64_chunks)

    return None


def _read_xyz(sub: list) -> Vector_3 | None:
    """Return the last x y z triple within a transform sub-node."""
    result: Vector_3 | None = None

    for xyz in sub[1:]:
        if isinstance(xyz, list) and xyz and xyz[0] == "xyz" and len(xyz) >= 4:
            result = (float(xyz[1]), float(xyz[2]), float(xyz[3]))

    return result


def _read_model_transform(model_node: list) -> tuple[Vector_3, Vector_3, Vector_3]:
    """Pull offset / scale / rotate triples from a model node."""
    offset, scale, rotate = _DEFAULT_TRANSFORM

    for sub in model_node[1:]:
        if not isinstance(sub, list) or not sub:
            continue

        tag = sub[0]
        if tag not in _TRANSFORM_TAGS:
            continue

        val = _read_xyz(sub)
        if val is None:
            continue

        if tag == "offset":
            offset = val

        elif tag == "scale":
            scale = val

        else:
            rotate = val

    return offset, scale, rotate


def get_model_transform(fp_node: list) -> tuple[Vector_3, Vector_3, Vector_3]:
    """
    Read the ``(model (offset ...) (scale ...) (rotate ...))`` transform.

    :param fp_node: Parsed footprint s-expression as a nested list.
    :returns: ``(offset_xyz, scale_xyz, rotate_xyz_deg)``: three tuples of three floats each.
    Defaults to ``(0,0,0), (1,1,1), (0,0,0)`` when no model node is present.
    """

    for node in fp_node:
        if isinstance(node, list) and node and node[0] == "model":
            return _read_model_transform(node)

    return _DEFAULT_TRANSFORM
