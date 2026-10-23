"""
Unit tests for eedesignfootprints.courtyard.build_courtyard.

Coverage:
- Input handling: None/empty geometries, missing Config, footprints without the relevant layers.
- Edge cases: rectangle vs near-rectangle vs non-rectangle.
- Calculation: outset buffer math, right-angle predicate via dot product,
    containment area-difference within tolerance, auto-valid truth table.
"""

import math

import pytest
from shapely.geometry import MultiPolygon, Polygon

from eedesignfootprints.courtyard.build_courtyard import (
    CandidateSet,
    _contains,
    _is_courtyard_old_auto_valid,
    _is_rectangle,
    _outset,
    build_candidates,
)
from eedesignfootprints.courtyard.config_loader import Config


class TestCandidateSet:
    """Default state and need_review property."""

    def test_default_to_all_none(self):
        cs = CandidateSet()
        assert cs.auto_courtyard_old is None
        assert cs.courtyard_old is None
        assert cs.assembly_cu is None
        assert cs.projection is None

    def test_needs_review_true_when_no_auto(self):
        assert CandidateSet().needs_review is True

    def test_needs_review_false_when_auto_set(self, rect_10x10):
        cs = CandidateSet(auto_courtyard_old=rect_10x10)
        assert cs.needs_review is False


class TestIsRectangle:
    def test_rotated_rectangle_is_rectangle(self):
        # Unit square rotated 45 degree still has four right angles.
        side = 1.0
        rotated = Polygon(
            [
                (0, 0),
                (side / math.sqrt(2), side / math.sqrt(2)),
                (0, side * math.sqrt(2)),
                (-side / math.sqrt(2), side / math.sqrt(2)),
            ]
        )
        assert _is_rectangle(rotated) is True

    def test_almost_rectangle_within_tolerance_passes(self):
        almost = Polygon([(0, 0), (10, 0.001), (10, 5), (0, 5)])
        assert _is_rectangle(almost) is True

    def test_triangle_is_not_rectangle(self, triangle):
        assert _is_rectangle(triangle) is False

    def test_none_is_not_rectangle(self):
        assert _is_rectangle(None) is False

    def test_empty_geometry_is_not_rectangle(self):
        assert _is_rectangle(Polygon()) is False

    def test_multipolygon_is_not_rectangle(self):
        # The isinstance(Polygon) guard rejects MultiPolygons.
        mp = MultiPolygon(
            [Polygon([(0, 0), (1, 0), (1, 1), (0, 1)]), Polygon([(2, 2), (3, 2), (3, 3), (2, 3)])]
        )
        assert _is_rectangle(mp) is False


class TestContains:
    """Containment with sub-millimeter tolerance."""

    def test_partial_overlap_returns_false(self):
        outer = Polygon([(0, 0), (2, 0), (2, 2), (0, 2)])
        inner = Polygon([(1, 1), (3, 1), (3, 3), (1, 3)])  # 75% sticks out
        assert _contains(outer, inner) is False

    def test_none_outer_returns_false(self, unit_square):
        assert _contains(None, unit_square) is False

    def test_empty_outer_returns_false(self, unit_square):
        assert _contains(Polygon(), unit_square) is False

    def test_none_inner_returns_true(self, rect_10x10):
        assert _contains(rect_10x10, None) is True

    def test_tiny_overflow_within_tolerance_passes(self):
        # Inner sticks out by 0.005 mm² ≪ _CONTAINMENT_AREA_TOLERANCE (0.01).
        outer = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
        inner = Polygon([(10, 5), (10.05, 5), (10.05, 5.1), (10, 5.1)])
        assert _contains(outer, inner) is True


class TestOutset:
    """Buffer + gap-bridging behavior."""

    def test_none_returns_none(self):
        assert _outset(None, 1.0) is None

    def test_empty_returns_none(self):
        assert _outset(Polygon(), 1.0) is None

    def test_single_polygon_grows_by_outset(self, unit_square):
        # 1×1 square + 0.5 outset.
        result = _outset(unit_square, 0.5)
        assert result is not None
        minx, miny, maxx, maxy = result.bounds
        assert math.isclose(minx, -0.5, abs_tol=1e-6)
        assert math.isclose(miny, -0.5, abs_tol=1e-6)
        assert math.isclose(maxx, 1.5, abs_tol=1e-6)
        assert math.isclose(maxy, 1.5, abs_tol=1e-6)


class TestIsCourtyardOldAutoValid:
    """Truth table for the auto-valid predicate."""

    @pytest.fixture
    def big_rect(self) -> Polygon:
        # A large rectangle that contains everything in this test group.
        return Polygon([(-10, -10), (10, -10), (10, 10), (-10, 10)])

    @pytest.fixture
    def small_inside(self) -> Polygon:
        return Polygon([(-1, -1), (1, -1), (1, 1), (-1, 1)])

    def test_all_conditions_met_returns_true(self, big_rect, small_inside):
        assert (
            _is_courtyard_old_auto_valid(
                courtyard_old=big_rect,
                copper_pad_union=small_inside,
                assembly=small_inside,
                projection=small_inside,
            )
            is True
        )

    def test_none_courtyard_returns_false(self, small_inside):
        assert (
            _is_courtyard_old_auto_valid(
                courtyard_old=None,
                copper_pad_union=small_inside,
                assembly=None,
                projection=None,
            )
            is False
        )

    def test_empty_courtyard_returns_false(self, small_inside):
        assert (
            _is_courtyard_old_auto_valid(
                courtyard_old=Polygon(),
                copper_pad_union=small_inside,
                assembly=None,
                projection=None,
            )
            is False
        )

    def test_non_rectangular_courtyard_returns_false(self, triangle, small_inside):
        assert (
            _is_courtyard_old_auto_valid(
                courtyard_old=triangle,
                copper_pad_union=small_inside,
                assembly=None,
                projection=None,
            )
            is False
        )

    def test_courtyard_does_not_contain_pad_returns_false(self, big_rect):
        # Pad sits far outside the courtyard.
        outside_pad = Polygon([(100, 100), (101, 100), (101, 101), (100, 101)])
        assert (
            _is_courtyard_old_auto_valid(
                courtyard_old=big_rect,
                copper_pad_union=outside_pad,
                assembly=None,
                projection=None,
            )
            is False
        )

    def test_none_assembly_and_projection_pass_vacuously(self, big_rect, small_inside):
        # _contains(outer, None) returns True; missing assembly / projection
        # therefore don't block auto-validation.
        assert (
            _is_courtyard_old_auto_valid(
                courtyard_old=big_rect,
                copper_pad_union=small_inside,
                assembly=None,
                projection=None,
            )
            is True
        )


class TestBuildCandidates:
    """End-to-end candidate construction from a parsed footprint node."""

    def test_minimal_footprint_returns_empty_candidate_set(self, minimal_node):
        result = build_candidates(minimal_node)
        assert result.auto_courtyard_old is None
        assert result.courtyard_old is None
        assert result.assembly_cu is None
        assert result.projection is None

    def test_pads_only_produces_assembly_cu(self, pad_node):
        # No User.13 / User.15 layers — but pads alone are enough to populate
        # assembly_cu via _outset(pad_union, outset_mm).
        result = build_candidates(pad_node)
        assert result.auto_courtyard_old is None
        assert result.courtyard_old is None
        assert result.assembly_cu is not None
        assert result.projection is None

    def test_courtyard_layer_marks_auto_valid(self, courtyard_old_node):
        # Fixture has a rectangular User.15 outline that contains the pads -> auto-valid.
        result = build_candidates(courtyard_old_node)
        assert result.auto_courtyard_old is not None
        # When auto is set, the other candidate fields stay None.
        assert result.courtyard_old is None
        assert result.assembly_cu is None
        assert result.projection is None

    def test_assembly_layer_populates_assembly_cu(self, assembly_node):
        # User.13 outline + pads -> assembly + pad-union unioned, then outset.
        result = build_candidates(assembly_node)
        assert result.auto_courtyard_old is None
        assert result.assembly_cu is not None

    def test_explicit_config_overrides_default_layers(self, courtyard_old_node):
        # Redirect both roles to a layer the fixture doesn't have.
        config = Config(assembly="User.99", courtyard_old="User.99")
        result = build_candidates(courtyard_old_node, config=config)
        # The User.15 outline that would normally trigger auto-valid is now
        # invisible — proving the override took effect.
        assert result.auto_courtyard_old is None
        assert result.courtyard_old is None

    def test_projection_input_creates_projection_candidate(self, pad_node, rect_10x10):
        result = build_candidates(pad_node, projection=rect_10x10)
        assert result.projection is not None
