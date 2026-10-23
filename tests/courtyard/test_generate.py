"""
test_generate.py

The courtyard engine a footprint generator calls. Every test builds a
`eedesigncore.Footprint` in memory, so no fixture file is needed.
"""

import pytest
from eedesigncore import Footprint
from eedesigncore.common.models import Stroke
from eedesigncore.mod import Pad, PadShape, PadType, PcbCircle, PcbLine, PcbPoly, PcbRect

from eedesignfootprints.courtyard.generate import (
    CornerStyle,
    CourtyardPolicy,
    CourtyardShape,
    add_courtyard,
    body_outline_from,
    build_courtyard_geometry,
    pad_locations_from,
)

CHIP_PAD_X = 0.485
CHIP_PAD_W = 0.59
CHIP_PAD_H = 0.64
CHIP_BODY_L = 1.1
CHIP_BODY_W = 0.6


def chip_footprint(*, with_body=True, with_pads=True):
    """A 1005-metric chip resistor carrying no courtyard."""
    fp = Footprint(fp_id="RESC1005X35N")
    fp.attributes.smd = True

    if with_pads:
        for number, sign in (("1", -1), ("2", 1)):
            fp.pads.append(
                Pad(
                    number=number,
                    pad_type=PadType.smd,
                    shape=PadShape.roundrect,
                    position=(sign * CHIP_PAD_X, 0.0),
                    size=(CHIP_PAD_W, CHIP_PAD_H),
                    layers=["F.Cu", "F.Mask", "F.Paste"],
                    roundrect_rratio=0.25,
                )
            )

    if with_body:
        fp.drawings.append(
            PcbRect(
                start=(-CHIP_BODY_L / 2, -CHIP_BODY_W / 2),
                end=(CHIP_BODY_L / 2, CHIP_BODY_W / 2),
                layer="F.Fab",
                stroke=Stroke(width=0.05),
            )
        )

    return fp


def courtyard_nodes(fp, layer="F.CrtYd"):
    return [d for d in fp.drawings if getattr(d, "layer", None) == layer]


class TestCourtyardPolicy:
    def test_a_negative_clearance_is_refused(self):
        with pytest.raises(ValueError, match="negative"):
            CourtyardPolicy(clearance_mm=-0.1, shape=CourtyardShape.RECTANGLE)

    def test_a_non_positive_line_width_is_refused(self):
        with pytest.raises(ValueError, match="not positive"):
            CourtyardPolicy(clearance_mm=0.15, shape=CourtyardShape.RECTANGLE, line_width_mm=0)

    def test_clearance_has_no_default(self):
        """A silent default would hide a missing IPC class."""
        with pytest.raises(TypeError):
            CourtyardPolicy()

    def test_shape_has_no_default(self):
        """A courtyard is not a rectangle for every package type, so the family states it.
        A connector with an overhanging latch, or a keyed body, needs the true contour."""
        with pytest.raises(TypeError):
            CourtyardPolicy(clearance_mm=0.15)

    @pytest.mark.parametrize("bad", [0.0, -0.1, 1.5])
    def test_a_fill_threshold_outside_the_unit_range_is_refused(self, bad):
        with pytest.raises(ValueError, match="rectangle_fill_threshold"):
            CourtyardPolicy(
                clearance_mm=0.15,
                shape=CourtyardShape.AUTO,
                rectangle_fill_threshold=bad,
            )


class TestPadLocationsFrom:
    def test_reads_position_angle_and_size(self):
        located = pad_locations_from(chip_footprint())
        assert len(located) == 2
        assert located[0].at_x == pytest.approx(-CHIP_PAD_X)
        assert located[1].at_x == pytest.approx(CHIP_PAD_X)
        assert located[0].size_w == pytest.approx(CHIP_PAD_W)
        assert located[0].size_h == pytest.approx(CHIP_PAD_H)
        assert located[0].rot_deg == pytest.approx(0.0)

    def test_a_footprint_with_no_pad_returns_an_empty_list(self):
        assert pad_locations_from(chip_footprint(with_pads=False)) == []


class TestBodyOutlineFrom:
    def test_a_single_rectangle_returns_that_rectangle(self):
        body = body_outline_from(chip_footprint(), "F.Fab")
        assert body.bounds == pytest.approx(
            (-CHIP_BODY_L / 2, -CHIP_BODY_W / 2, CHIP_BODY_L / 2, CHIP_BODY_W / 2)
        )

    def test_a_ring_of_lines_becomes_its_enclosed_area(self):
        """Four lines carry no area of their own. The hull is the body."""
        fp = chip_footprint(with_body=False)
        corners = [(-1, -0.5), (1, -0.5), (1, 0.5), (-1, 0.5)]
        for i in range(4):
            fp.drawings.append(
                PcbLine(
                    start=corners[i],
                    end=corners[(i + 1) % 4],
                    layer="F.Fab",
                    stroke=Stroke(width=0.05),
                )
            )
        body = body_outline_from(fp, "F.Fab")
        assert body.area > 0
        assert body.bounds == pytest.approx((-1, -0.5, 1, 0.5))

    def test_a_polygon_is_read_from_pts(self):
        """`eedesigncore` names the vertex list `pts`. A wrong name yields no area."""
        fp = chip_footprint(with_body=False)
        fp.drawings.append(
            PcbPoly(
                pts=[(-1, -1), (1, -1), (1, 1), (-1, 1)],
                layer="F.Fab",
                stroke=Stroke(width=0.05),
            )
        )
        body = body_outline_from(fp, "F.Fab")
        assert body.area == pytest.approx(4.0)

    def test_a_circle_becomes_a_disc(self):
        fp = chip_footprint(with_body=False)
        fp.drawings.append(
            PcbCircle(
                center=(0, 0),
                end=(1, 0),
                layer="F.Fab",
                stroke=Stroke(width=0.05),
            )
        )
        body = body_outline_from(fp, "F.Fab")
        assert body.bounds == pytest.approx((-1, -1, 1, 1), abs=0.01)

    def test_another_layer_is_ignored(self):
        fp = chip_footprint()
        assert body_outline_from(fp, "F.SilkS") is None


class TestBuildCourtyardGeometry:
    POLICY = CourtyardPolicy(clearance_mm=0.15, shape=CourtyardShape.RECTANGLE)

    def test_a_chip_courtyard_matches_the_ipc_arithmetic(self):
        """Pad outer edge 0.78, plus 0.15 clearance, is 0.93. Pad half-height 0.32
        plus 0.15 is 0.47. Both are computed independently in eedesignfootprints.ipc.pads."""
        result = build_courtyard_geometry(chip_footprint(), policy=self.POLICY)
        min_x, min_y, max_x, max_y = result.bounds_mm
        assert max_x == pytest.approx(0.93)
        assert max_y == pytest.approx(0.47)
        assert min_x == pytest.approx(-0.93)
        assert min_y == pytest.approx(-0.47)

    def test_a_chip_is_pad_limited(self):
        result = build_courtyard_geometry(chip_footprint(), policy=self.POLICY)
        assert result.limiting_input == "pads"

    def test_a_wide_body_is_body_limited(self):
        """A body overhanging its pads must drive the courtyard."""
        fp = chip_footprint(with_body=False)
        fp.drawings.append(
            PcbRect(
                start=(-3, -2),
                end=(3, 2),
                layer="F.Fab",
                stroke=Stroke(width=0.05),
            )
        )
        result = build_courtyard_geometry(fp, policy=self.POLICY)
        assert result.limiting_input == "body"
        assert result.bounds_mm[2] == pytest.approx(3.15)

    def test_a_chip_courtyard_is_rectangular(self):
        result = build_courtyard_geometry(chip_footprint(), policy=self.POLICY)
        assert result.is_rectangular

    def test_the_courtyard_encloses_every_input(self):
        result = build_courtyard_geometry(chip_footprint(), policy=self.POLICY)
        for part in (result.pad_union, result.body_outline):
            assert result.geometry.covers(part)

    def test_pads_alone_are_enough(self):
        result = build_courtyard_geometry(chip_footprint(with_body=False), policy=self.POLICY)
        assert result.body_outline is None
        assert result.bounds_mm[2] == pytest.approx(0.93)

    def test_a_body_alone_is_enough(self):
        result = build_courtyard_geometry(chip_footprint(with_pads=False), policy=self.POLICY)
        assert result.pad_union is None
        assert result.bounds_mm[2] == pytest.approx(CHIP_BODY_L / 2 + 0.15)

    def test_nothing_to_enclose_is_an_error(self):
        empty = chip_footprint(with_body=False, with_pads=False)
        with pytest.raises(ValueError, match="nothing to enclose"):
            build_courtyard_geometry(empty, policy=self.POLICY)

    def test_a_larger_clearance_grows_the_courtyard(self):
        small = build_courtyard_geometry(
            chip_footprint(),
            policy=CourtyardPolicy(clearance_mm=0.10, shape=CourtyardShape.RECTANGLE),
        )
        large = build_courtyard_geometry(
            chip_footprint(),
            policy=CourtyardPolicy(clearance_mm=0.50, shape=CourtyardShape.RECTANGLE),
        )
        assert large.bounds_mm[2] - small.bounds_mm[2] == pytest.approx(0.40)

    def test_it_writes_nothing(self):
        fp = chip_footprint()
        build_courtyard_geometry(fp, policy=self.POLICY)
        assert courtyard_nodes(fp) == []


class TestAddCourtyard:
    POLICY = CourtyardPolicy(clearance_mm=0.15, shape=CourtyardShape.RECTANGLE)

    def test_a_rectangular_courtyard_writes_one_rect(self):
        fp = chip_footprint()
        add_courtyard(fp, policy=self.POLICY)
        nodes = courtyard_nodes(fp)
        assert len(nodes) == 1
        assert isinstance(nodes[0], PcbRect)

    def test_the_written_rect_carries_the_policy_stroke(self):
        fp = chip_footprint()
        add_courtyard(
            fp,
            policy=CourtyardPolicy(
                clearance_mm=0.15, shape=CourtyardShape.RECTANGLE, line_width_mm=0.12
            ),
        )
        assert courtyard_nodes(fp)[0].stroke.width == pytest.approx(0.12)

    def test_the_written_rect_matches_the_computed_bounds(self):
        fp = chip_footprint()
        result = add_courtyard(fp, policy=self.POLICY)
        node = courtyard_nodes(fp)[0]
        assert node.start == pytest.approx((-0.93, -0.47))
        assert node.end == pytest.approx((0.93, 0.47))
        assert result.bounds_mm == pytest.approx((-0.93, -0.47, 0.93, 0.47))

    def test_a_rerun_does_not_accumulate(self):
        """A generator reruns often. The footprint must not gain a courtyard each time."""
        fp = chip_footprint()
        add_courtyard(fp, policy=self.POLICY)
        first = courtyard_nodes(fp)[0]
        add_courtyard(fp, policy=self.POLICY)
        nodes = courtyard_nodes(fp)
        assert len(nodes) == 1
        assert nodes[0].start == pytest.approx(first.start)
        assert nodes[0].end == pytest.approx(first.end)

    def test_it_leaves_other_layers_alone(self):
        fp = chip_footprint()
        before = len([d for d in fp.drawings if d.layer == "F.Fab"])
        add_courtyard(fp, policy=self.POLICY)
        assert len([d for d in fp.drawings if d.layer == "F.Fab"]) == before

    def test_a_non_rectangular_result_writes_a_poly(self):
        """AUTO measures the fill and finds an L-shape genuinely contoured."""
        fp = Footprint(fp_id="L_SHAPE")
        fp.pads.append(
            Pad(
                number="1",
                pad_type=PadType.smd,
                shape=PadShape.rect,
                position=(0.0, 0.0),
                size=(4.0, 1.0),
                layers=["F.Cu"],
            )
        )
        fp.pads.append(
            Pad(
                number="2",
                pad_type=PadType.smd,
                shape=PadShape.rect,
                position=(-1.5, 2.0),
                size=(1.0, 3.0),
                layers=["F.Cu"],
            )
        )
        result = add_courtyard(
            fp, policy=CourtyardPolicy(clearance_mm=0.05, shape=CourtyardShape.AUTO)
        )
        assert not result.is_rectangular
        assert isinstance(courtyard_nodes(fp)[0], PcbPoly)

    def test_a_poly_result_holds_no_duplicate_closing_point(self):
        """Shapely closes its ring. KiCad does not repeat the first vertex."""
        fp = Footprint(fp_id="L_SHAPE")
        fp.pads.append(
            Pad(
                number="1",
                pad_type=PadType.smd,
                shape=PadShape.rect,
                position=(0.0, 0.0),
                size=(4.0, 1.0),
                layers=["F.Cu"],
            )
        )
        fp.pads.append(
            Pad(
                number="2",
                pad_type=PadType.smd,
                shape=PadShape.rect,
                position=(-1.5, 2.0),
                size=(1.0, 3.0),
                layers=["F.Cu"],
            )
        )
        add_courtyard(fp, policy=CourtyardPolicy(clearance_mm=0.05, shape=CourtyardShape.AUTO))
        pts = courtyard_nodes(fp)[0].pts
        assert pts[0] != pts[-1]

    def test_prefer_rectangle_false_always_writes_a_poly(self):
        fp = chip_footprint()
        add_courtyard(fp, policy=CourtyardPolicy(clearance_mm=0.15, shape=CourtyardShape.CONTOUR))
        assert isinstance(courtyard_nodes(fp)[0], PcbPoly)

    def test_a_custom_courtyard_layer_is_honored(self):
        fp = chip_footprint()
        add_courtyard(
            fp,
            policy=CourtyardPolicy(
                clearance_mm=0.15, shape=CourtyardShape.RECTANGLE, courtyard_layer="B.CrtYd"
            ),
        )
        assert courtyard_nodes(fp, "B.CrtYd")
        assert not courtyard_nodes(fp, "F.CrtYd")

    def test_it_returns_the_same_footprint_object(self):
        fp = chip_footprint()
        result = add_courtyard(fp, policy=self.POLICY)
        assert result.footprint is fp


class TestShapeControl:
    """A family owns the shape. These pin each mode against the same L-shaped input."""

    @staticmethod
    def l_shaped():
        fp = Footprint(fp_id="L_SHAPE")
        fp.pads.append(
            Pad(
                number="1",
                pad_type=PadType.smd,
                shape=PadShape.rect,
                position=(0.0, 0.0),
                size=(4.0, 1.0),
                layers=["F.Cu"],
            )
        )
        fp.pads.append(
            Pad(
                number="2",
                pad_type=PadType.smd,
                shape=PadShape.rect,
                position=(-1.5, 2.0),
                size=(1.0, 3.0),
                layers=["F.Cu"],
            )
        )
        return fp

    def test_rectangle_forces_a_rectangle_on_a_contoured_part(self):
        """The family asked for it, so the engine obeys even when the fill is low."""
        result = build_courtyard_geometry(
            self.l_shaped(),
            policy=CourtyardPolicy(clearance_mm=0.05, shape=CourtyardShape.RECTANGLE),
        )
        assert result.is_rectangular
        assert result.fill_ratio < 0.5, "the underlying shape is genuinely contoured"

    def test_contour_keeps_the_outline_on_a_rectangular_part(self):
        """A chip asked for the contour, so it keeps its notches."""
        result = build_courtyard_geometry(
            chip_footprint(),
            policy=CourtyardPolicy(clearance_mm=0.15, shape=CourtyardShape.CONTOUR),
        )
        assert not result.is_rectangular

    def test_auto_collapses_a_chip_and_keeps_an_l_shape(self):
        chip = build_courtyard_geometry(
            chip_footprint(),
            policy=CourtyardPolicy(clearance_mm=0.15, shape=CourtyardShape.AUTO),
        )
        contoured = build_courtyard_geometry(
            self.l_shaped(),
            policy=CourtyardPolicy(clearance_mm=0.05, shape=CourtyardShape.AUTO),
        )
        assert chip.is_rectangular
        assert not contoured.is_rectangular

    @staticmethod
    def near_rectangular():
        """A chip whose fabrication outline is narrower than its pads.

        The outset leaves two shallow notches, so the result is not exactly a rectangle but
        fills 99.4 percent of its bounding box. This is the case the threshold governs.
        """
        fp = chip_footprint(with_body=False)
        fp.drawings.append(
            PcbRect(
                start=(-0.5, -0.25),
                end=(0.5, 0.25),
                layer="F.Fab",
                stroke=Stroke(width=0.10),
            )
        )
        return fp

    def test_the_threshold_is_the_caller_lever(self):
        """Raising it past the part's own fill makes AUTO keep the contour.

        A shape that is already exactly rectangular ignores the threshold, because
        `is_rectangle` settles it first. The lever only governs the near-rectangular case.
        """

        def build(threshold):
            return build_courtyard_geometry(
                self.near_rectangular(),
                policy=CourtyardPolicy(
                    clearance_mm=0.15,
                    shape=CourtyardShape.AUTO,
                    rectangle_fill_threshold=threshold,
                ),
            )

        measured = build(1.0).fill_ratio
        assert 0.98 < measured < 1.0, f"fixture is not near-rectangular: {measured}"

        assert build(0.95).is_rectangular
        assert not build(1.0).is_rectangular


class TestCornerStyle:
    def test_every_style_maps_to_a_shapely_join(self):
        assert CornerStyle.SHARP.join_style == "mitre"
        assert CornerStyle.ROUNDED.join_style == "round"
        assert CornerStyle.BEVELLED.join_style == "bevel"

    def test_rounded_corners_produce_more_vertices_than_sharp(self):
        """A radiused corner is many segments. A mitre is one point."""
        sharp = build_courtyard_geometry(
            chip_footprint(),
            policy=CourtyardPolicy(
                clearance_mm=0.15,
                shape=CourtyardShape.CONTOUR,
                corner_style=CornerStyle.SHARP,
            ),
        )
        rounded = build_courtyard_geometry(
            chip_footprint(),
            policy=CourtyardPolicy(
                clearance_mm=0.15,
                shape=CourtyardShape.CONTOUR,
                corner_style=CornerStyle.ROUNDED,
            ),
        )
        sharp_pts = len(sharp.geometry.exterior.coords)
        rounded_pts = len(rounded.geometry.exterior.coords)
        assert rounded_pts > sharp_pts

    def test_a_rounded_courtyard_still_encloses_every_pad(self):
        """Rounding a corner must never pull the boundary inside the copper."""
        result = build_courtyard_geometry(
            chip_footprint(),
            policy=CourtyardPolicy(
                clearance_mm=0.15,
                shape=CourtyardShape.CONTOUR,
                corner_style=CornerStyle.ROUNDED,
            ),
        )
        assert result.geometry.covers(result.pad_union)

    def test_corner_style_is_moot_once_a_rectangle_is_forced(self):
        rounded = build_courtyard_geometry(
            chip_footprint(),
            policy=CourtyardPolicy(
                clearance_mm=0.15,
                shape=CourtyardShape.RECTANGLE,
                corner_style=CornerStyle.ROUNDED,
            ),
        )
        assert rounded.is_rectangular
        assert len(rounded.geometry.exterior.coords) == 5, "four corners plus the closer"
