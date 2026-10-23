"""The legacy and generated pad comparison.

Every test states a dimension with its unit. A pad is built by hand rather than read from a
file, so a failure names the geometry and not the parser.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from eedesigncore import Footprint
from eedesigncore.mod import Pad, PadShape, PadType

from eedesignfootprints.preview.pad_compare import (
    CHIP_PREFIX,
    DEGENERATE_PAD_MM,
    GENERATED_COLOR,
    GENERATOR_TOOL,
    LEGACY_COLOR,
    Comparison,
    ComparisonGallery,
    Delta,
    LoadedFootprint,
    PadOutline,
    build_comparisons,
    ipc_base,
    load_library,
    measure,
    overlay_svg,
    pad_outlines,
    parse_name,
    render_comparison_gallery,
)


def smd_pad(
    number: str,
    position: tuple[float, float],
    size: tuple[float, float],
    *,
    shape: PadShape = PadShape.roundrect,
    rratio: float | None = 0.25,
    layers: list[str] | None = None,
    angle: float = 0.0,
) -> Pad:
    return Pad(
        number=number,
        pad_type=PadType.smd,
        shape=shape,
        position=position,
        size=size,
        angle=angle,
        layers=layers if layers is not None else ["F.Cu", "F.Mask", "F.Paste"],
        roundrect_rratio=rratio if shape is PadShape.roundrect else None,
    )


def chip(pitch_mm: float = 0.87, pad: tuple[float, float] = (0.49, 0.54)) -> Footprint:
    """A two-pad chip, separated along X, as every generated resistor is."""
    footprint = Footprint(fp_id="TEST")
    footprint.pads.append(smd_pad("1", (-pitch_mm / 2, 0.0), pad))
    footprint.pads.append(smd_pad("2", (pitch_mm / 2, 0.0), pad))
    return footprint


class TestPadOutlines:
    def test_a_front_copper_pad_is_extracted(self):
        outlines = pad_outlines(chip())
        assert len(outlines) == 2
        assert [o.number for o in outlines] == ["1", "2"]

    def test_a_back_only_pad_is_dropped(self):
        """This comparison reads front copper. A B.Cu pad is not part of the question."""
        footprint = chip()
        footprint.pads.append(smd_pad("3", (0.0, 2.0), (1.0, 1.0), layers=["B.Cu"]))
        assert len(pad_outlines(footprint)) == 2

    def test_a_wildcard_layer_reaches_front_copper(self):
        """A through-hole pad names ``*.Cu``, and it is copper on the front."""
        footprint = Footprint(fp_id="TH")
        footprint.pads.append(
            smd_pad("1", (0.0, 0.0), (1.5, 1.5), shape=PadShape.circle, layers=["*.Cu", "*.Mask"])
        )
        assert len(pad_outlines(footprint)) == 1

    def test_a_roundrect_radius_comes_from_the_ratio(self):
        """KiCad states the ratio against the shorter side."""
        outline = pad_outlines(chip(pad=(0.80, 0.40)))[0]
        assert outline.corner_radius_mm == pytest.approx(0.25 * 0.40)

    def test_an_oval_radius_is_half_the_shorter_side(self):
        footprint = Footprint(fp_id="OVAL")
        footprint.pads.append(smd_pad("1", (0.0, 0.0), (2.0, 1.0), shape=PadShape.oval))
        assert pad_outlines(footprint)[0].corner_radius_mm == pytest.approx(0.5)

    def test_a_zero_size_conversion_anchor_is_dropped(self):
        """The Altium import left `custom` pads sized 0.000001 mm. They are not copper."""
        footprint = chip()
        footprint.pads.append(
            smd_pad("1", (-0.8, -0.125), (0.000001, 0.000001), shape=PadShape.rect)
        )
        assert len(pad_outlines(footprint)) == 2
        assert len(pad_outlines(footprint, drop_degenerate=False)) == 3

    def test_a_pad_at_the_threshold_survives(self):
        footprint = Footprint(fp_id="EDGE")
        footprint.pads.append(
            smd_pad("1", (0.0, 0.0), (DEGENERATE_PAD_MM, 1.0), shape=PadShape.rect)
        )
        assert len(pad_outlines(footprint)) == 1

    def test_a_plain_rectangle_has_no_radius(self):
        footprint = Footprint(fp_id="RECT")
        footprint.pads.append(smd_pad("1", (0.0, 0.0), (2.0, 1.0), shape=PadShape.rect))
        assert pad_outlines(footprint)[0].corner_radius_mm == 0.0


class TestPadOutlineGeometry:
    def test_a_square_pad_area_is_width_times_height(self):
        outline = PadOutline("1", 0.0, 0.0, 2.0, 1.0, 0.0, 0.0, "rect", False)
        assert outline.area_mm2 == pytest.approx(2.0)

    def test_a_rounded_corner_removes_area(self):
        """Four corners each lose a square of side r minus a quarter disc of radius r."""
        outline = PadOutline("1", 0.0, 0.0, 2.0, 1.0, 0.0, 0.25, "roundrect", False)
        expected = 2.0 - (4 - math.pi) * 0.25**2
        assert outline.area_mm2 == pytest.approx(expected)

    def test_a_fully_rounded_pad_is_a_stadium(self):
        """The radius is clamped to half the shorter side, so the area stays positive."""
        outline = PadOutline("1", 0.0, 0.0, 1.0, 1.0, 0.0, 5.0, "circle", False)
        assert outline.area_mm2 == pytest.approx(math.pi * 0.25)

    def test_bounds_carry_the_center(self):
        outline = PadOutline("1", 1.0, -2.0, 2.0, 1.0, 0.0, 0.0, "rect", False)
        assert outline.bounds() == pytest.approx((0.0, -2.5, 2.0, -1.5))

    def test_a_ninety_degree_rotation_swaps_the_extents(self):
        outline = PadOutline("1", 0.0, 0.0, 2.0, 1.0, 90.0, 0.0, "rect", False)
        assert outline.bounds() == pytest.approx((-0.5, -1.0, 0.5, 1.0))


class TestMeasure:
    def test_an_empty_set_answers_nothing(self):
        metrics = measure([])
        assert metrics.pad_count == 0
        assert metrics.pitch_mm is None
        assert metrics.separation_axis == "none"

    def test_a_chip_separates_along_x(self):
        metrics = measure(pad_outlines(chip(pitch_mm=0.87, pad=(0.49, 0.54))))
        assert metrics.separation_axis == "X"
        assert metrics.pitch_mm == pytest.approx(0.87)
        assert metrics.gap_mm == pytest.approx(0.87 - 0.49)
        assert metrics.span_x_mm == pytest.approx(0.87 + 0.49)
        assert metrics.span_y_mm == pytest.approx(0.54)

    def test_a_part_that_separates_along_y_is_measured_along_y(self):
        """The legacy library holds one. Measuring its gap along X returns a negative number.

        `RESC2512_WIDE` stacks its two pads vertically. An X-only measurement reported a
        gap of minus 7.6 mm, which is not a dimension.
        """
        footprint = Footprint(fp_id="WIDE")
        footprint.pads.append(smd_pad("1", (0.0, -1.5), (7.6, 2.0)))
        footprint.pads.append(smd_pad("2", (0.0, 1.5), (7.6, 2.0)))

        metrics = measure(pad_outlines(footprint))

        assert metrics.separation_axis == "Y"
        assert metrics.pitch_mm == pytest.approx(3.0)
        assert metrics.gap_mm == pytest.approx(1.0)

    def test_four_pads_leave_the_pitch_unanswered(self):
        """A pitch across four pads is ambiguous, so this module refuses to state one."""
        footprint = chip()
        footprint.pads.append(smd_pad("3", (-0.4, 1.0), (0.3, 0.3)))
        footprint.pads.append(smd_pad("4", (0.4, 1.0), (0.3, 0.3)))

        metrics = measure(pad_outlines(footprint))

        assert metrics.pad_count == 4
        assert metrics.pitch_mm is None
        assert metrics.separation_axis == "none"

    def test_mixed_pad_sizes_leave_the_size_unanswered(self):
        footprint = chip()
        footprint.pads[1].size = (0.60, 0.54)
        metrics = measure(pad_outlines(footprint))
        assert metrics.pad_width_mm is None
        assert metrics.pad_height_mm == pytest.approx(0.54)

    def test_terminals_are_counted_from_distinct_pad_numbers(self):
        footprint = chip()
        footprint.pads.append(smd_pad("2", (1.4, 0.0), (0.3, 0.3)))
        assert measure(pad_outlines(footprint)).terminal_count == 2

    def test_copper_area_sums_every_pad(self):
        metrics = measure(pad_outlines(chip(pad=(0.5, 0.5))))
        one = 0.25 - (4 - math.pi) * 0.125**2
        assert metrics.copper_area_mm2 == pytest.approx(2 * one)


class TestDelta:
    def test_a_difference_is_generated_minus_legacy(self):
        assert Delta("x", "mm", 1.0, 1.25).difference == pytest.approx(0.25)

    def test_a_text_pair_has_no_difference_but_still_compares(self):
        assert Delta("shape", "", "rect", "roundrect").difference is None
        assert Delta("shape", "", "rect", "roundrect").matches is False
        assert Delta("shape", "", "rect", "rect").matches is True

    def test_a_missing_side_is_neither_a_match_nor_a_mismatch(self):
        assert Delta("x", "mm", None, 1.0).matches is None

    def test_rounding_below_half_a_micron_is_a_match(self):
        assert Delta("x", "mm", 1.0, 1.0 + 1e-7).matches is True
        assert Delta("x", "mm", 1.0, 1.01).matches is False


def comparison(
    legacy: Footprint,
    generated: Footprint,
    *,
    case_size: str = "RESC1005",
    generated_name: str = "RESC1005X35N",
    legacy_name: str = "RESC1005L",
    notes: tuple[str, ...] = (),
) -> Comparison:
    legacy_pads = tuple(pad_outlines(legacy))
    generated_pads = tuple(pad_outlines(generated))
    return Comparison(
        case_size=case_size,
        generated_name=generated_name,
        legacy_name=legacy_name,
        generated_pads=generated_pads,
        legacy_pads=legacy_pads,
        generated_metrics=measure(generated_pads),
        legacy_metrics=measure(legacy_pads),
        notes=notes,
    )


class TestComparison:
    def test_identical_copper_reports_no_mismatch(self):
        assert comparison(chip(), chip()).mismatch_count == 0

    def test_a_wider_pad_reports_a_mismatch(self):
        result = comparison(chip(pad=(0.49, 0.54)), chip(pad=(0.60, 0.54)))
        assert result.mismatch_count > 0

        widths = [d for d in result.deltas if d.label == "Pad width, X"]
        assert widths[0].difference == pytest.approx(0.11)

    def test_pad_height_is_unaffected_by_a_width_change(self):
        result = comparison(chip(pad=(0.49, 0.54)), chip(pad=(0.60, 0.54)))
        heights = [d for d in result.deltas if d.label == "Pad height, Y"]
        assert heights[0].matches is True


class TestOverlaySvg:
    def test_both_colors_appear(self):
        svg = overlay_svg(comparison(chip(pad=(0.5, 0.5)), chip(pad=(0.6, 0.6))))
        assert LEGACY_COLOR in svg
        assert GENERATED_COLOR in svg

    def test_legacy_is_drawn_first_so_generated_sits_on_top(self):
        svg = overlay_svg(comparison(chip(pad=(0.5, 0.5)), chip(pad=(0.6, 0.6))))
        assert svg.index(LEGACY_COLOR) < svg.index(GENERATED_COLOR)

    def test_both_pad_sets_are_drawn(self):
        svg = overlay_svg(comparison(chip(), chip()))
        assert svg.count("<rect") == 4

    def test_the_viewbox_encloses_the_union_of_both(self):
        """The frame must fit the larger set, or the comparison hides its own finding."""
        result = comparison(
            chip(pitch_mm=0.87, pad=(0.49, 0.54)), chip(pitch_mm=2.0, pad=(1.0, 1.0))
        )
        svg = overlay_svg(result)
        min_x, min_y, width, height = (
            float(v) for v in svg.split('viewBox="')[1].split('"')[0].split()
        )
        assert min_x <= -1.5
        assert min_x + width >= 1.5
        assert min_y <= -0.5
        assert min_y + height >= 0.5

    def test_an_empty_pair_still_produces_a_frame(self):
        blank = Footprint(fp_id="BLANK")
        svg = overlay_svg(comparison(blank, blank))
        assert "viewBox=" in svg
        assert "<rect" not in svg

    def test_a_rotated_pad_carries_a_negated_transform(self):
        """KiCad rotates counter-clockwise and SVG rotates clockwise."""
        footprint = Footprint(fp_id="ROT")
        footprint.pads.append(smd_pad("1", (0.0, 0.0), (1.0, 0.5), angle=45.0))
        svg = overlay_svg(comparison(footprint, footprint))
        assert "rotate(-45" in svg


class TestGalleryDocument:
    def test_the_file_is_self_contained_and_names_both_sides(self, tmp_path):
        gallery = ComparisonGallery(
            comparisons=[comparison(chip(pad=(0.5, 0.5)), chip(pad=(0.6, 0.6)))],
            legacy_dir="L:/legacy",
            generated_dir="G:/generated",
        )
        out = render_comparison_gallery(gallery, tmp_path / "pad-comparison.html")
        text = out.read_text(encoding="utf-8")

        assert "RESC1005L" in text
        assert "RESC1005X35N" in text
        assert "<svg" in text, "every render is inline, so the file opens from file://"
        assert "http://" not in text.replace('xmlns="http://www.w3.org/2000/svg"', "")

    def test_a_clean_pair_is_badged_clean(self, tmp_path):
        gallery = ComparisonGallery(comparisons=[comparison(chip(), chip())])
        text = render_comparison_gallery(gallery, tmp_path / "g.html").read_text(encoding="utf-8")
        assert "identical copper" in text

    def test_unpaired_names_are_reported_and_not_hidden(self, tmp_path):
        gallery = ComparisonGallery(
            comparisons=[], unpaired_legacy=["RESC7146N"], unpaired_generated=["RESC6332X60N"]
        )
        text = render_comparison_gallery(gallery, tmp_path / "g.html").read_text(encoding="utf-8")
        assert "RESC7146N" in text
        assert "RESC6332X60N" in text

    def test_a_name_is_html_escaped(self, tmp_path):
        gallery = ComparisonGallery(unpaired_legacy=["<script>alert(1)</script>"])
        text = render_comparison_gallery(gallery, tmp_path / "g.html").read_text(encoding="utf-8")
        assert "<script>alert(1)</script>" not in text
        assert "&lt;script&gt;" in text


class TestNameParsing:
    """The legacy library is not consistent. These are the real names it holds."""

    @pytest.mark.parametrize(
        ("name", "plane", "letter", "variant"),
        [
            ("RESC1005L", "1005", "L", ""),
            ("RESC1005L_0.55mm", "1005", "L", "0.55mm"),
            ("RESC1005_CFGA", "1005", "", "CFGA"),
            ("RESC1608L_Vishay_WSLP", "1608", "L", "Vishay_WSLP"),
            ("RESC3216_ROHM_PMR18", "3216", "", "ROHM_PMR18"),
            ("RESC2512_WIDE", "2512", "", "WIDE"),
            ("RESC0402__01005_", "0402", "", "01005_"),
            ("RESC5025N", "5025", "N", ""),
            ("RESC1005X35N", "1005", "N", ""),
        ],
    )
    def test_a_real_legacy_name_parses(self, name, plane, letter, variant):
        parsed = parse_name(name)
        assert parsed is not None
        assert parsed.prefix == CHIP_PREFIX
        assert parsed.plane_code == plane
        assert parsed.letter == letter
        assert parsed.variant == variant

    def test_a_height_code_is_read_when_present(self):
        parsed = parse_name("RESC1005X35N")
        assert parsed is not None
        assert parsed.height_code == "35"

    def test_a_five_digit_plane_is_flagged_rather_than_reshaped(self):
        """`RESC13573N` cannot be split reliably, so the report says so."""
        parsed = parse_name("RESC13573N")
        assert parsed is not None
        assert parsed.plane_code == "13573"
        assert parsed.is_standard_plane is False

    def test_another_family_parses_but_is_not_a_chip_resistor(self):
        parsed = parse_name("RESARRAY2010X45N")
        assert parsed is not None
        assert parsed.prefix != CHIP_PREFIX

    def test_a_name_with_no_digits_does_not_parse(self):
        assert parse_name("TO-220") is None


class TestPairing:
    """One case size can hold several legacy variants and two generated levels."""

    @staticmethod
    def loaded(
        name: str, *, generated: bool, footprint: Footprint | None = None
    ) -> LoadedFootprint:
        base = ipc_base(name) if generated else name
        parsed = parse_name(base)
        assert parsed is not None
        footprint = chip() if footprint is None else footprint
        every = tuple(pad_outlines(footprint, drop_degenerate=False))
        pads = tuple(pad_outlines(footprint))
        return LoadedFootprint(
            path=Path(f"{name}.kicad_mod"),
            name=name,
            parsed=parsed,
            footprint=footprint,
            metrics=measure(pads),
            pads=pads,
            declared_terminals=len({o.number for o in every}),
            dropped_pads=len(every) - len(pads),
        )

    @staticmethod
    def three_terminal_with_anchors() -> Footprint:
        """`RESC0603L_CFGA`, in shape: pads 1, 2 and 3, and both number 1 pads are anchors.

        Dropping the anchors leaves numbers 2 and 3, which counts as two terminals unless
        the count is taken before the drop. This exact footprint reached the gallery once.
        """
        footprint = Footprint(fp_id="CFGA")
        footprint.pads.append(
            smd_pad("1", (-0.45, 0.1), (0.000001, 0.000001), shape=PadShape.rect)
        )
        footprint.pads.append(
            smd_pad("1", (-0.2825, 0.0), (0.0254, 0.0254), shape=PadShape.circle, rratio=None)
        )
        footprint.pads.append(smd_pad("2", (0.255, 0.0), (0.28, 0.6)))
        footprint.pads.append(smd_pad("3", (0.755, 0.0), (0.28, 0.6)))
        return footprint

    def test_a_three_terminal_footprint_is_excluded_not_compared(self):
        """A configuration footprint under a chip resistor name is not a chip resistor."""
        legacy = [
            self.loaded(
                "RESC0603L_CFGA", generated=False, footprint=self.three_terminal_with_anchors()
            )
        ]
        generated = [self.loaded("RESC0603X23L", generated=True)]

        gallery = build_comparisons(legacy, generated)

        assert not gallery.comparisons
        assert gallery.excluded_legacy == [
            ("RESC0603L_CFGA", "3 terminals declared, not a two-terminal chip")
        ]
        assert "RESC0603L_CFGA" not in gallery.unpaired_legacy

    def test_the_terminal_count_is_taken_before_the_anchor_drop(self):
        """Counting after the drop leaves numbers 2 and 3, which looks two-terminal."""
        item = self.loaded(
            "RESC0603L_CFGA", generated=False, footprint=self.three_terminal_with_anchors()
        )
        assert item.declared_terminals == 3
        assert item.metrics.terminal_count == 2, "the surviving pads are numbered 2 and 3"
        assert item.is_two_terminal is False
        assert item.dropped_pads == 2

    def test_every_generated_meets_every_legacy_of_its_size(self):
        legacy = [
            self.loaded("RESC1005L", generated=False),
            self.loaded("RESC1005_CFGA", generated=False),
        ]
        generated = [
            self.loaded("RESC1005X35N", generated=True),
            self.loaded("RESC1005X35L", generated=True),
        ]

        gallery = build_comparisons(legacy, generated, generic_only=False)

        assert len(gallery.comparisons) == 4
        assert not gallery.unpaired_legacy
        assert not gallery.unpaired_generated

    def test_a_variant_is_dropped_by_default(self):
        """A one-off is not a counter-example, so it is excluded unless asked for."""
        legacy = [
            self.loaded("RESC1005L", generated=False),
            self.loaded("RESC1005_CFGA", generated=False),
        ]
        generated = [self.loaded("RESC1005X35N", generated=True)]

        gallery = build_comparisons(legacy, generated)

        assert len(gallery.comparisons) == 1
        assert gallery.comparisons[0].legacy_name == "RESC1005L"
        assert [name for name, _ in gallery.excluded_legacy] == ["RESC1005_CFGA"]

    def test_a_generated_size_with_no_legacy_entry_is_reported(self):
        generated = [self.loaded("RESC6332X60N", generated=True)]
        gallery = build_comparisons([], generated)
        assert gallery.unpaired_generated == [generated[0].name]
        assert not gallery.comparisons

    def test_a_legacy_size_with_no_generated_entry_is_reported(self):
        legacy = [self.loaded("RESC7146N", generated=False)]
        gallery = build_comparisons(legacy, [])
        assert gallery.unpaired_legacy == ["RESC7146N"]

    def test_a_different_protrusion_level_is_noted_rather_than_hidden(self):
        legacy = [self.loaded("RESC1005L", generated=False)]
        generated = [self.loaded("RESC1005X35N", generated=True)]
        gallery = build_comparisons(legacy, generated)
        notes = " ".join(gallery.comparisons[0].notes)
        assert "land protrusion level" in notes

    def test_a_variant_tag_reaches_the_card(self):
        legacy = [self.loaded("RESC1005L_0.55mm", generated=False)]
        generated = [self.loaded("RESC1005X35L", generated=True)]
        gallery = build_comparisons(legacy, generated, generic_only=False)
        assert any("0.55mm" in note for note in gallery.comparisons[0].notes)


class TestLoadLibrary:
    """A generated library is read by the header ``generator``, not by a name tag."""

    @staticmethod
    def write(directory: Path, name: str, generator: str) -> None:
        footprint = chip()
        footprint.fp_id = name
        footprint.generator = generator
        footprint.to_file(directory / f"{name}.kicad_mod")

    def test_only_this_packages_footprints_count_as_generated(self, tmp_path):
        self.write(tmp_path, "RESC1005X35N", GENERATOR_TOOL)
        self.write(tmp_path, "RESC1005X35L", "pcbnew")

        loaded, skipped = load_library(tmp_path, generated=True)

        assert [item.name for item in loaded] == ["RESC1005X35N"]
        assert skipped == ["RESC1005X35L"]

    def test_a_legacy_library_ignores_the_header(self, tmp_path):
        self.write(tmp_path, "RESC1005L", "pcbnew")

        loaded, _ = load_library(tmp_path, generated=False)

        assert [item.name for item in loaded] == ["RESC1005L"]
