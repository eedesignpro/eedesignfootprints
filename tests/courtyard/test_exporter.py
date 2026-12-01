"""
Unit tests for eedesignfootprints.courtyard.exporter.

Coverage:
- Number text: a courtyard write keeps every number outside the courtyard byte for byte,
  against the same file as eedesigncore writes it.
  The old writer rounded each number to six significant figures, for example
  12.345678 to 12.3457 and -101.6125 to -101.612.
- Courtyard swap: the old courtyard goes, the new one comes in.
- Safe replace: a failed write leaves the original file as it was, with no temporary file.
"""

import shutil
from pathlib import Path

import pytest
from eedesigncore import Footprint

from eedesignfootprints.courtyard.api import CourtyardGenerator
from eedesignfootprints.courtyard.exporter import export_courtyard

FIXTURE = Path(__file__).parent / "fixtures" / "precise_numbers.kicad_mod"

SQUARE_NODE = [
    "fp_poly",
    ["pts", ["xy", -4.0, -2.0], ["xy", 4.0, -2.0], ["xy", 4.0, 2.0], ["xy", -4.0, 2.0]],
    ["stroke", ["width", 0.05], ["type", "default"]],
    ["fill", "no"],
    ["layer", "F.CrtYd"],
    ["uuid", "00000000-0000-4000-8000-000000000001"],
]


def _top_level_blocks(data: bytes) -> list[str]:
    """Split a KiCad file into its top-level items. Each item starts with one tab and '('."""
    blocks: list[str] = []
    for line in data.decode("utf-8").splitlines(keepends=True):
        if line.startswith("\t(") or not blocks:
            blocks.append(line)
        else:
            blocks[-1] += line
    return blocks


def _without_courtyard(blocks: list[str]) -> list[str]:
    return [b for b in blocks if '(layer "F.CrtYd")' not in b]


@pytest.fixture
def precise_copy(tmp_path: Path) -> Path:
    path = tmp_path / FIXTURE.name
    shutil.copyfile(FIXTURE, path)
    return path


class TestNumberText:
    def test_numbers_outside_the_courtyard_keep_their_text(self, precise_copy, tmp_path):
        # The reference is the same file as eedesigncore writes it, which is the text that
        # KiCad 10 writes. An older footprint gains KiCad 10's mandatory fields and pad
        # layer order there, as it does when KiCad 10 saves it.
        reference = tmp_path / "reference.kicad_mod"
        Footprint.from_file(precise_copy).to_file(reference)
        before = reference.read_bytes()

        result = CourtyardGenerator().process_file(precise_copy)
        assert result.written is True
        assert result.status == "auto-courtyard_old"

        after = precise_copy.read_bytes()
        assert b"(at 12.345678 -101.6125 0)" in after
        assert b"(start 12.345678 -101.6125)" in after
        assert b"(end -12.345678 101.6125)" in after
        assert b"(size 1.6125 0.812345)" in after
        assert b"12.3457 " not in after
        assert b"-101.612)" not in after and b"-101.612 " not in after

        # Every item that is not on the courtyard layer is byte-identical to the reference.
        assert _without_courtyard(_top_level_blocks(after)) == _without_courtyard(
            _top_level_blocks(before)
        )

    def test_line_endings_of_the_original_are_kept(self, precise_copy):
        crlf = precise_copy.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        precise_copy.write_bytes(crlf)

        export_courtyard(precise_copy, [SQUARE_NODE])

        after = precise_copy.read_bytes()
        assert after.count(b"\r\n") == after.count(b"\n")


class TestCourtyardSwap:
    def test_old_courtyard_is_replaced_by_the_new_polygon(self, precise_copy):
        export_courtyard(precise_copy, [SQUARE_NODE])

        footprint = Footprint.from_file(precise_copy)
        courtyard = [d for d in footprint.drawings if getattr(d, "layer", None) == "F.CrtYd"]

        assert len(courtyard) == 1
        assert type(courtyard[0]).__name__ == "PcbPoly"
        assert [tuple(p) for p in courtyard[0].pts] == [(-4, -2), (4, -2), (4, 2), (-4, 2)]
        assert courtyard[0].stroke.width == pytest.approx(0.05)


class TestSafeReplace:
    def test_failed_write_leaves_the_original_and_no_temporary_file(
        self, precise_copy, monkeypatch
    ):
        before = precise_copy.read_bytes()

        def fail(self, path, line_ending="preserve"):
            Path(path).write_bytes(b'(footprint "half written')
            raise OSError("disk full")

        monkeypatch.setattr(Footprint, "to_file", fail)

        with pytest.raises(OSError, match="disk full"):
            export_courtyard(precise_copy, [SQUARE_NODE])

        assert precise_copy.read_bytes() == before
        assert sorted(p.name for p in precise_copy.parent.iterdir()) == [precise_copy.name]
