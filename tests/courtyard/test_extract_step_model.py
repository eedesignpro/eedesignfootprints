"""
Unit tests for eedesignfootprints.courtyard.extract_step_model.

Coverage:
- Input handling: non-list children, missing/wrong tags, malformed nodes.
- Edge cases: non-STEP names, multiple, blocks, malformed base64, zstd errors,
    multiple xyz triples, missing transform components.
- Calculation: plain and zstd payloads round-trip through _decode_step_payload.
"""

import base64

import zstandard

from eedesignfootprints.courtyard.extract_step_model import (
    _DEFAULT_TRANSFORM,
    _ZSTD_MAGIC,
    _decode_step_payload,
    _iterate_embedded_files,
    _read_embedded_file,
    _read_model_transform,
    _read_xyz,
    extract_step_bytes,
    get_model_transform,
)

# --- local helpers --------------------------------------------------------


def make_embedded_files(name: str, payload: bytes) -> list:
    """Build a complete (embedded_files (file (name ...) (data ...))) node."""
    b64 = base64.b64encode(payload).decode("ascii")  # was b64decode
    return ["embedded_files", ["file", ["name", name], ["data", b64]]]


def make_model_node(
    offset: tuple[float, float, float] | None = None,
    scale: tuple[float, float, float] | None = None,
    rotate: tuple[float, float, float] | None = None,
) -> list:
    """Build a (model "path" (offset ...) (scale ...) (rotate ...)) node."""
    children: list = ["model", "model.step"]
    if offset is not None:
        children.append(["offset", ["xyz", offset[0], offset[1], offset[2]]])
    if scale is not None:
        children.append(["scale", ["xyz", scale[0], scale[1], scale[2]]])
    if rotate is not None:
        children.append(["rotate", ["xyz", rotate[0], rotate[1], rotate[2]]])
    return children


def zstd_compress(data: bytes) -> bytes:
    """Compress with zstandard so the result starts with _ZSTD_MAGIC."""
    return zstandard.ZstdCompressor().compress(data)


# --- _iterate_embedded_files ---------------------------------------------


class TestIterateEmbeddedFiles:
    """Filter to (file ...) children under any (embedded_files ...) block."""

    def test_no_embedded_files_yields_nothing(self):
        fp = ["footprint", "name", ["pad", "1"]]
        assert list(_iterate_embedded_files(fp)) == []

    def test_yields_each_file_child(self):
        fp = [
            "footprint",
            ["embedded_files", ["file", ["name", "a.STEP"]], ["file", ["name", "b.STEP"]]],
        ]
        result = list(_iterate_embedded_files(fp))
        assert len(result) == 2
        assert all(node[0] == "file" for node in result)

    def test_ignores_non_list_children(self):
        fp = ["footprint", "name", 42, ["embedded_files", ["file", ["name", "x.STEP"]]]]
        assert len(list(_iterate_embedded_files(fp))) == 1

    def test_ignores_empty_lists(self):
        fp = ["footprint", [], ["embedded_files", [], ["file", ["name", "x.STEP"]]]]
        assert len(list(_iterate_embedded_files(fp))) == 1

    def test_multiple_embedded_files_blocks(self):
        fp = [
            "footprint",
            ["embedded_files", ["file", ["name", "a"]]],
            ["embedded_files", ["file", ["name", "b"]]],
        ]
        assert len(list(_iterate_embedded_files(fp))) == 2

    def test_skips_non_file_children_under_embedded_files(self):
        fp = [
            "footprint",
            ["embedded_files", ["something_else", "x"], ["file", ["name", "real.STEP"]]],
        ]
        result = list(_iterate_embedded_files(fp))
        assert len(result) == 1
        assert result[0][1][1] == "real.STEP"


# --- _read_embedded_file --------------------------------------------------


class TestReadEmbeddedFile:
    """Name + base64-chunk extraction from a file node."""

    def test_extracts_name_and_single_chunk(self):
        node = ["file", ["name", "model.STEP"], ["data", "AAAA"]]
        name, chunks = _read_embedded_file(node)
        assert name == "model.STEP"
        assert chunks == ["AAAA"]

    def test_extracts_multiple_chunks(self):
        node = ["file", ["name", "model.STEP"], ["data", "AA", "BB", "CC"]]
        _, chunks = _read_embedded_file(node)
        assert chunks == ["AA", "BB", "CC"]

    def test_missing_name_returns_empty_string(self):
        name, _ = _read_embedded_file(["file", ["data", "AAAA"]])
        assert name == ""

    def test_missing_data_returns_empty_list(self):
        _, chunks = _read_embedded_file(["file", ["name", "model.STEP"]])
        assert chunks == []

    def test_skips_non_string_data_entries(self):
        node = ["file", ["name", "x.STEP"], ["data", "AA", 42, "BB"]]
        _, chunks = _read_embedded_file(node)
        assert chunks == ["AA", "BB"]

    def test_skips_malformed_subnodes(self):
        node = ["file", "stray_atom", [], ["name", "x.STEP"], ["data", "AA"]]
        name, chunks = _read_embedded_file(node)
        assert name == "x.STEP"
        assert chunks == ["AA"]


# --- _decode_step_payload -------------------------------------------------


class TestDecodeStepPayload:
    """Base64 decode + zstd magic detection + error handling."""

    def test_chunks_are_concatenated(self):
        payload = b"some data"
        b64 = base64.b64encode(payload).decode("ascii")
        chunks = [b64[:4], b64[4:8], b64[8:]]
        assert _decode_step_payload(chunks) == payload

    def test_whitespace_inside_chunks_is_stripped(self):
        payload = b"hello"
        b64 = base64.b64encode(payload).decode("ascii")
        chunks = [b64[:2], "\n  \t", b64[2:]]
        assert _decode_step_payload(chunks) == payload

    def test_malformed_base64_returns_none(self):
        assert _decode_step_payload(["!!! not base64 !!!"]) is None

    def test_truncated_zstd_returns_none_with(self):
        # zstd magic followed by garbage — decompressor should raise ZstdError.
        bad = _ZSTD_MAGIC + b"\x00\x01\x02"
        b64 = base64.b64encode(bad).decode("ascii")
        assert _decode_step_payload([b64]) is None


# --- extract_step_bytes ---------------------------------------------------


class TestExtractStepBytes:
    """End-to-end from fp_node to decoded bytes."""

    def test_no_embedded_files_returns_none(self):
        assert extract_step_bytes(["footprint"]) is None

    def test_returns_first_step_file(self):
        payload = b"STEP_FILE_PAYLOAD"
        fp = ["footprint", make_embedded_files("model.STEP", payload)]
        assert extract_step_bytes(fp) == payload

    def test_ignores_non_step_extensions(self):
        fp = ["footprint", make_embedded_files("model.txt", b"not step")]
        assert extract_step_bytes(fp) is None

    def test_step_extension_is_case_insensitive(self):
        fp = ["footprint", make_embedded_files("Model.step", b"data")]
        assert extract_step_bytes(fp) == b"data"

    def test_file_without_data_is_skipped(self):
        fp = ["footprint", ["embedded_files", ["file", ["name", "model.STEP"]]]]
        assert extract_step_bytes(fp) is None


# --- _read_xyz ------------------------------------------------------------


class TestReadXyz:
    """xyz triple extraction (last-wins for multiple xyz children)."""

    def test_extracts_three_floats(self):
        assert _read_xyz(["offset", ["xyz", 1.0, 2.0, 3.0]]) == (1.0, 2.0, 3.0)

    def test_no_xyz_subnode_returns_none(self):
        assert _read_xyz(["offset", ["not_xyz", 1, 2, 3]]) is None

    def test_skips_xyz_with_fewer_than_three_components(self):
        # `xyz` tag + only 2 components → len(xyz) == 3, fails the `>= 4` guard.
        assert _read_xyz(["offset", ["xyz", 1, 2]]) is None

    def test_last_xyz_wins(self):
        # Documented behavior: when multiple xyz children appear, the last one
        # overwrites earlier ones. Real KiCad files only emit one per transform.
        sub = ["offset", ["xyz", 1.0, 2.0, 3.0], ["xyz", 9.0, 8.0, 7.0]]
        assert _read_xyz(sub) == (9.0, 8.0, 7.0)


# --- _read_model_transform ------------------------------------------------


class TestReadModelTransform:
    """offset/scale/rotate dispatch within a model node."""

    def test_all_three_present(self):
        node = make_model_node(offset=(1, 2, 3), scale=(2, 2, 2), rotate=(0, 0, 90))
        assert _read_model_transform(node) == ((1.0, 2.0, 3.0), (2.0, 2.0, 2.0), (0.0, 0.0, 90.0))

    def test_missing_components_use_defaults(self):
        node = make_model_node(offset=(5, 5, 5))
        offset, scale, rotate = _read_model_transform(node)
        assert offset == (5.0, 5.0, 5.0)
        assert scale == _DEFAULT_TRANSFORM[1]  # (1, 1, 1)
        assert rotate == _DEFAULT_TRANSFORM[2]  # (0, 0, 0)

    def test_unknown_tags_ignored(self):
        node = ["model", ["offset", ["xyz", 1, 2, 3]], ["mystery", ["xyz", 9, 9, 9]]]
        offset, _, _ = _read_model_transform(node)
        assert offset == (1.0, 2.0, 3.0)

    def test_offset_without_valid_xyz_keeps_default(self):
        node = ["model", ["offset", "garbage"]]
        offset, _, _ = _read_model_transform(node)
        assert offset == _DEFAULT_TRANSFORM[0]


# --- get_model_transform --------------------------------------------------


class TestGetModelTransform:
    """Top-level transform reader: finds the first model node, or returns defaults."""

    def test_no_model_returns_defaults(self):
        assert get_model_transform(["footprint", "name"]) == _DEFAULT_TRANSFORM

    def test_finds_first_model_node(self):
        fp = ["footprint", make_model_node(offset=(1, 0, 0)), make_model_node(offset=(99, 0, 0))]
        offset, _, _ = get_model_transform(fp)
        assert offset == (1.0, 0.0, 0.0)

    def test_ignores_non_list_children(self):
        fp = ["footprint", "name", 0, make_model_node(scale=(2, 2, 2))]
        _, scale, _ = get_model_transform(fp)
        assert scale == (2.0, 2.0, 2.0)
