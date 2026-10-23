"""The 3D export: colour space, the recolour, and the board extent.

Every test here guards a defect that actually happened on 2026-09-01. None of them is
speculative.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest
from eedesigncore.mod import Pad, PadShape, PadType

from eedesignfootprints.preview.render3d import (
    COPPER_COLOUR,
    DIELECTRIC_COLOUR,
    GLB_COLOURS,
    GROUP_FIELD,
    MASK_COLOUR,
    MESH_GROUPS,
    _extent_mm,
    base_colour_factor,
    group_of,
    recolour_glb,
)


def build_glb(mesh_names: list[str]) -> bytes:
    """The smallest GLB that carries one material per named mesh."""
    document = {
        "asset": {"version": "2.0"},
        "meshes": [
            {"name": name, "primitives": [{"attributes": {}, "material": index}]}
            for index, name in enumerate(mesh_names)
        ],
        "materials": [
            {"pbrMetallicRoughness": {"baseColorFactor": [0.5, 0.5, 0.5, 1.0]}} for _ in mesh_names
        ],
    }
    payload = json.dumps(document).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    binary = b"\x00\x00\x00\x00"
    body = struct.pack("<I4s", len(payload), b"JSON") + payload
    body += struct.pack("<I4s", len(binary), b"BIN\x00") + binary
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def materials_of(path: Path) -> dict[str, list[float]]:
    """The mesh name mapped to the base colour it carries."""
    raw = path.read_bytes()
    offset = 12
    while offset < len(raw):
        length, kind = struct.unpack_from("<I4s", raw, offset)
        if kind == b"JSON":
            document = json.loads(raw[offset + 8 : offset + 8 + length])
            break
        offset += 8 + length
    return {
        mesh["name"]: document["materials"][mesh["primitives"][0]["material"]][
            "pbrMetallicRoughness"
        ]["baseColorFactor"]
        for mesh in document["meshes"]
    }


class TestBaseColourFactor:
    """glTF 2.0 defines ``baseColorFactor`` in linear space. A colour here is sRGB hex."""

    def test_it_converts_the_colour_channels_to_linear(self) -> None:
        # KiCad's default board green, rgb(110, 115, 77). Written straight through, a
        # spec-correct renderer displays 175,181,146 instead.
        red, green, blue, _alpha = base_colour_factor("#6E734DF2")
        assert red == pytest.approx(0.1559, abs=1e-4)
        assert green == pytest.approx(0.1714, abs=1e-4)
        assert blue == pytest.approx(0.0742, abs=1e-4)

    def test_alpha_is_not_converted(self) -> None:
        """Alpha is a coverage fraction, not a colour. No transfer function applies."""
        assert base_colour_factor("#14332499")[3] == pytest.approx(153 / 255)

    def test_a_missing_alpha_becomes_opaque(self) -> None:
        assert base_colour_factor("#BF9C3B")[3] == 1.0

    def test_the_low_end_uses_the_linear_segment(self) -> None:
        """Below 0.04045 the sRGB curve is a straight line, not a power."""
        assert base_colour_factor("#050505")[0] == pytest.approx((5 / 255) / 12.92)

    @pytest.mark.parametrize("bad", ["#FFF", "#FFFFFFFFFF", "", "nonsense"])
    def test_it_rejects_a_colour_it_cannot_read(self, bad: str) -> None:
        with pytest.raises(ValueError, match="RRGGBB"):
            base_colour_factor(bad)


class TestRecolourGlb:
    def test_it_keys_on_the_layer_token_not_the_whole_mesh_name(self, tmp_path: Path) -> None:
        """KiCad names a board mesh after the board file, so the prefix is not fixed.

        A table keyed on `board_pad` matched nothing once the throwaway board was named
        `one.kicad_pcb`, and the recolour silently did nothing.
        """
        glb = tmp_path / "a.glb"
        glb.write_bytes(build_glb(["one_pad", "one_soldermask", "one_PCB"]))

        applied = recolour_glb(glb)

        assert applied == {
            "one_pad": COPPER_COLOUR,
            "one_soldermask": MASK_COLOUR,
            "one_PCB": DIELECTRIC_COLOUR,
        }

    def test_any_board_prefix_works(self, tmp_path: Path) -> None:
        glb = tmp_path / "b.glb"
        glb.write_bytes(build_glb(["board_pad", "whatever_pad"]))
        assert set(recolour_glb(glb)) == {"board_pad", "whatever_pad"}

    def test_it_leaves_a_part_model_alone(self, tmp_path: Path) -> None:
        """``ceramic`` carries no layer token, so the model author's colour survives."""
        glb = tmp_path / "c.glb"
        glb.write_bytes(build_glb(["ceramic", "film", "one_pad"]))

        recolour_glb(glb)
        colours = materials_of(glb)

        assert colours["ceramic"] == [0.5, 0.5, 0.5, 1.0]
        assert colours["film"] == [0.5, 0.5, 0.5, 1.0]
        assert colours["one_pad"] != [0.5, 0.5, 0.5, 1.0]

    def test_it_writes_the_linear_colour(self, tmp_path: Path) -> None:
        glb = tmp_path / "d.glb"
        glb.write_bytes(build_glb(["one_pad"]))
        recolour_glb(glb)
        assert materials_of(glb)["one_pad"] == pytest.approx(base_colour_factor(COPPER_COLOUR))

    def test_a_translucent_mesh_becomes_blend(self, tmp_path: Path) -> None:
        glb = tmp_path / "e.glb"
        glb.write_bytes(build_glb(["one_soldermask"]))
        recolour_glb(glb)

        raw = glb.read_bytes()
        length, _kind = struct.unpack_from("<I4s", raw, 12)
        document = json.loads(raw[20 : 20 + length])
        assert document["materials"][0]["alphaMode"] == "BLEND"

    def test_the_container_stays_valid(self, tmp_path: Path) -> None:
        """The declared size must match, and the chunk must stay 4-byte aligned."""
        glb = tmp_path / "f.glb"
        glb.write_bytes(build_glb(["one_pad", "one_PCB"]))
        recolour_glb(glb)

        raw = glb.read_bytes()
        magic, version, declared = struct.unpack_from("<4sII", raw, 0)
        assert magic == b"glTF"
        assert version == 2
        assert declared == len(raw)
        assert struct.unpack_from("<I", raw, 12)[0] % 4 == 0

    def test_the_binary_chunk_is_untouched(self, tmp_path: Path) -> None:
        """No vertex, index, or accessor may move. Only the JSON is rebuilt."""
        glb = tmp_path / "g.glb"
        glb.write_bytes(build_glb(["one_pad"]))
        before = glb.read_bytes()[-4:]
        recolour_glb(glb)
        assert glb.read_bytes()[-4:] == before

    def test_it_rejects_a_file_that_is_not_a_glb(self, tmp_path: Path) -> None:
        bad = tmp_path / "h.glb"
        bad.write_bytes(b"NOPE" + b"\x00" * 16)
        with pytest.raises(ValueError, match="not a GLB"):
            recolour_glb(bad)

    def test_every_table_colour_parses(self) -> None:
        for token, colour in GLB_COLOURS.items():
            assert len(base_colour_factor(colour)) == 4, token


class TestExtent:
    """A pad reaches half its size from its own centre."""

    @staticmethod
    def pad(x: float, width: float, height: float) -> Pad:
        return Pad(
            number="1",
            pad_type=PadType.smd,
            shape=PadShape.rect,
            position=(x, 0.0),
            size=(width, height),
            layers=["F.Cu"],
        )

    def test_it_adds_half_the_pad_not_the_whole_pad(self) -> None:
        """Adding the full width made the board twice as wide as it needed to be."""

        class Stub:
            pads = [TestExtent.pad(1.0, 1.0, 0.5)]
            drawings: list[object] = []

        # 1.0 from the origin, plus half of 1.0, plus the margin.
        assert _extent_mm(Stub()) == pytest.approx(1.5 + 1.0)  # type: ignore[arg-type]

    def test_the_widest_pad_decides(self) -> None:
        class Stub:
            pads = [TestExtent.pad(0.5, 0.4, 0.2), TestExtent.pad(-2.0, 1.0, 0.2)]
            drawings: list[object] = []

        assert _extent_mm(Stub()) == pytest.approx(2.5 + 1.0)  # type: ignore[arg-type]

    def test_a_footprint_with_nothing_still_has_a_margin(self) -> None:
        class Stub:
            pads: list[object] = []
            drawings: list[object] = []

        assert _extent_mm(Stub()) == pytest.approx(1.0)  # type: ignore[arg-type]


def groups_of(path: Path) -> dict[str, str]:
    """The mesh name mapped to the display group stamped into its material."""
    raw = path.read_bytes()
    length, _kind = struct.unpack_from("<I4s", raw, 12)
    document = json.loads(raw[20 : 20 + length])
    return {
        mesh["name"]: document["materials"][mesh["primitives"][0]["material"]]
        .get("extras", {})
        .get(GROUP_FIELD, "MISSING")
        for mesh in document["meshes"]
    }


class TestGroupOf:
    @pytest.mark.parametrize(
        ("mesh", "expected"),
        [
            ("one_PCB", "board"),
            ("one_soldermask", "board"),
            ("one_silkscreen", "board"),
            ("one_pad", "pads"),
            ("one_via", "pads"),
            ("one_track", "pads"),
            ("one_zone", "pads"),
            ("ceramic", "part"),
            ("film", "part"),
            ("terminations", "part"),
        ],
    )
    def test_it_places_each_mesh(self, mesh: str, expected: str) -> None:
        assert group_of(mesh) == expected

    def test_the_board_prefix_does_not_matter(self) -> None:
        assert group_of("board_pad") == group_of("anything_else_pad") == "pads"

    def test_every_coloured_token_has_a_group(self) -> None:
        """A layer that gets a colour must also get a group, or a switch cannot reach it."""
        from eedesignfootprints.preview.render3d import GLB_COLOURS

        assert set(GLB_COLOURS) == set(MESH_GROUPS)


class TestGroupStamping:
    """three.js names a mesh from the glTF node, which KiCad writes as `=>[0:1:1:7]`.

    The group therefore cannot be derived in the browser. It is stamped here instead, and
    these tests guard that it reaches every material.
    """

    def test_every_mesh_carries_a_group(self, tmp_path: Path) -> None:
        glb = tmp_path / "i.glb"
        glb.write_bytes(build_glb(["one_PCB", "one_pad", "one_soldermask", "ceramic"]))
        recolour_glb(glb)

        assert groups_of(glb) == {
            "one_PCB": "board",
            "one_pad": "pads",
            "one_soldermask": "board",
            "ceramic": "part",
        }

    def test_an_uncoloured_mesh_is_still_grouped(self, tmp_path: Path) -> None:
        """A part model gets no colour, but it must still be switchable."""
        glb = tmp_path / "j.glb"
        glb.write_bytes(build_glb(["film"]))
        recolour_glb(glb)
        assert groups_of(glb)["film"] == "part"
