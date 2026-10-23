"""
test_geometry.py

The shared Shapely helpers. `build_courtyard` and `generate` both call these, so a
tolerance change here reaches both paths.
"""

import pytest
from shapely.geometry import LineString, Point, Polygon

from eedesignfootprints.courtyard.geometry import (
    CONTAINMENT_AREA_TOLERANCE_MM2,
    bounding_rectangle,
    contains,
    is_rectangle,
    outset,
)


def rect(min_x, min_y, max_x, max_y):
    return Polygon([(min_x, min_y), (max_x, min_y), (max_x, max_y), (min_x, max_y)])


class TestOutset:
    def test_grows_a_rectangle_on_every_side(self):
        grown = outset(rect(-1, -1, 1, 1), 0.25)
        assert grown.bounds == pytest.approx((-1.25, -1.25, 1.25, 1.25))

    def test_a_mitre_join_keeps_the_corner_square(self):
        grown = outset(rect(-1, -1, 1, 1), 0.5)
        assert is_rectangle(grown)

    def test_merges_two_disjoint_parts_into_one_polygon(self):
        pair = rect(-2, -1, -1, 1).union(rect(1, -1, 2, 1))
        grown = outset(pair, 1.5)
        assert isinstance(grown, Polygon), "a single polygon, not a multipolygon"
        assert grown.bounds == pytest.approx((-3.5, -2.5, 3.5, 2.5))

    def test_none_and_empty_return_none(self):
        assert outset(None, 0.25) is None
        assert outset(Polygon(), 0.25) is None

    def test_a_zero_outset_returns_the_same_extent(self):
        grown = outset(rect(-1, -1, 1, 1), 0)
        assert grown.bounds == pytest.approx((-1, -1, 1, 1))


class TestIsRectangle:
    def test_a_rectangle_passes(self):
        assert is_rectangle(rect(-1, -0.5, 1, 0.5))

    def test_a_rotated_rectangle_passes(self):
        """The test measures corner angles, so axis alignment is not required."""
        rotated = Polygon([(0, 0), (1, 1), (0, 2), (-1, 1)])
        assert is_rectangle(rotated)

    def test_a_triangle_fails(self):
        assert not is_rectangle(Polygon([(0, 0), (1, 0), (0, 1)]))

    def test_a_pentagon_fails(self):
        assert not is_rectangle(Polygon([(0, 0), (2, 0), (2, 1), (1, 2), (0, 1)]))

    def test_a_circle_fails(self):
        assert not is_rectangle(Point(0, 0).buffer(1.0))

    def test_redundant_collinear_vertices_still_pass(self):
        """A simplify pass runs first, so a subdivided edge does not break the test."""
        subdivided = Polygon(
            [
                (-1, -1),
                (0, -1),
                (1, -1),
                (1, 0),
                (1, 1),
                (0, 1),
                (-1, 1),
                (-1, 0),
            ]
        )
        assert is_rectangle(subdivided)

    def test_none_empty_and_non_polygon_fail(self):
        assert not is_rectangle(None)
        assert not is_rectangle(Polygon())
        assert not is_rectangle(LineString([(0, 0), (1, 1)]))


class TestContains:
    def test_an_enclosing_rectangle_contains_the_inner_one(self):
        assert contains(rect(-2, -2, 2, 2), rect(-1, -1, 1, 1))

    def test_a_smaller_outer_does_not_contain(self):
        assert not contains(rect(-1, -1, 1, 1), rect(-2, -2, 2, 2))

    def test_a_missing_inner_is_contained_by_definition(self):
        assert contains(rect(-1, -1, 1, 1), None)
        assert contains(rect(-1, -1, 1, 1), Polygon())

    def test_a_missing_outer_contains_nothing(self):
        assert not contains(None, rect(-1, -1, 1, 1))
        assert not contains(Polygon(), rect(-1, -1, 1, 1))

    def test_an_overhang_inside_the_tolerance_still_counts(self):
        """The tolerance is an area, so a sliver overhang passes."""
        outer = rect(0, 0, 10, 1)
        sliver = CONTAINMENT_AREA_TOLERANCE_MM2 / 2
        inner = rect(0, 0, 10 + sliver, 1)
        assert contains(outer, inner)

    def test_an_overhang_above_the_tolerance_fails(self):
        outer = rect(0, 0, 10, 1)
        inner = rect(0, 0, 10 + CONTAINMENT_AREA_TOLERANCE_MM2 * 10, 1)
        assert not contains(outer, inner)


class TestBoundingRectangle:
    def test_bounds_a_non_rectangular_shape(self):
        cross = rect(-2, -0.5, 2, 0.5).union(rect(-0.5, -2, 0.5, 2))
        bounded = bounding_rectangle(cross)
        assert bounded.bounds == pytest.approx((-2, -2, 2, 2))
        assert is_rectangle(bounded)

    def test_a_grid_snaps_outward_only(self):
        """A courtyard grows to the grid. It must never shrink below the input."""
        bounded = bounding_rectangle(rect(-0.9301, -0.4699, 0.9301, 0.4699), grid_mm=0.01)
        min_x, min_y, max_x, max_y = bounded.bounds
        assert max_x == pytest.approx(0.94)
        assert max_y == pytest.approx(0.47)
        assert min_x == pytest.approx(-0.94)
        assert min_y == pytest.approx(-0.47)

    def test_a_value_already_on_the_grid_does_not_jump_a_division(self):
        """Regression. A buffer pass overshoots an exact value by one floating-point
        step. A bare ceil then moved a 0.93 edge to 0.94, growing the courtyard by a
        whole grid division. Found by the chip resistor pathfinder, 2026-08-26."""
        overshot = 0.93 + 1e-16
        bounded = bounding_rectangle(rect(-overshot, -0.47, overshot, 0.47), grid_mm=0.01)
        assert bounded.bounds[2] == pytest.approx(0.93)

    def test_a_value_off_the_grid_still_snaps_outward(self):
        """The epsilon must not swallow a real fraction of a division."""
        bounded = bounding_rectangle(rect(-0.931, -0.47, 0.931, 0.47), grid_mm=0.01)
        assert bounded.bounds[2] == pytest.approx(0.94)

    def test_two_disjoint_pads_outset_to_an_exact_grid_value(self):
        """The end-to-end path that found the defect. Two chip pads, no body."""
        pads = rect(-0.78, -0.32, -0.19, 0.32).union(rect(0.19, -0.32, 0.78, 0.32))
        bounded = bounding_rectangle(outset(pads, 0.15), grid_mm=0.01)
        assert bounded.bounds[2] == pytest.approx(0.93)
        assert bounded.bounds[3] == pytest.approx(0.47)

    def test_a_zero_grid_leaves_the_bounds_exact(self):
        bounded = bounding_rectangle(rect(-0.9301, -0.4699, 0.9301, 0.4699), grid_mm=0)
        assert bounded.bounds == pytest.approx((-0.9301, -0.4699, 0.9301, 0.4699))

    def test_none_and_empty_return_none(self):
        assert bounding_rectangle(None) is None
        assert bounding_rectangle(Polygon()) is None
