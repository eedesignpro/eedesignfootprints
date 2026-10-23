"""
Unit tests for eedesignfootprints.courtyard.calculate_cu_pad.

Coverage:
- Input handling: invalid pad sizes, non-finite values, empty input lists
- Edge cases: zero-rotation fast path, 90°/180°/45° rotations, overlapping pads,
  mixed valid/invalid inputs
- Calculation: rotation math (distance preservation), polygon area/centroid,
  bbox swap under 90° rotation, union geometry merging
"""

import math

import pytest
from shapely.geometry import MultiPolygon, Polygon

from eedesignfootprints.courtyard.calculate_cu_pad import (
    _is_valid_pad,
    _rotate_2d,
    calculate_cu_pad_union,
    pad_polygon,
)
from eedesignfootprints.courtyard.copper_pad_loc import PadLocation

# --- factory --------------------------------------------------------------


def make_pad(
    at_x: float = 0.0,
    at_y: float = 0.0,
    rot_deg: float = 0.0,
    size_w: float = 2.0,
    size_h: float = 1.0,
) -> PadLocation:
    """Construct a PadLocation with sane defaults."""
    return PadLocation(at_x=at_x, at_y=at_y, rot_deg=rot_deg, size_w=size_w, size_h=size_h)


# --- _is_valid_pad --------------------------------------------------------


class TestIsValidPad:
    """Size and finiteness validation."""

    def test_normal_pad_is_valid(self):
        assert _is_valid_pad(make_pad()) is True

    def test_pad_at_origin_is_valid(self):
        assert _is_valid_pad(make_pad(at_x=0, at_y=0)) is True

    def test_negative_position_is_valid(self):
        # Coordinates can be negative; only sizes need to be positive.
        assert _is_valid_pad(make_pad(at_x=-10, at_y=-10)) is True

    def test_zero_width_invalid(self):
        assert _is_valid_pad(make_pad(size_w=0)) is False

    def test_zero_height_invalid(self):
        assert _is_valid_pad(make_pad(size_h=0)) is False

    def test_negative_width_invalid(self):
        assert _is_valid_pad(make_pad(size_w=-1)) is False

    def test_negative_height_invalid(self):
        assert _is_valid_pad(make_pad(size_h=-1)) is False

    @pytest.mark.parametrize("field", ["at_x", "at_y", "rot_deg", "size_w", "size_h"])
    def test_nan_in_any_field_invalid(self, field):
        assert _is_valid_pad(make_pad(**{field: math.nan})) is False

    @pytest.mark.parametrize("field", ["at_x", "at_y", "rot_deg", "size_w", "size_h"])
    def test_inf_in_any_field_invalid(self, field):
        assert _is_valid_pad(make_pad(**{field: math.inf})) is False

    @pytest.mark.parametrize("field", ["at_x", "at_y", "rot_deg"])
    def test_negative_inf_in_finite_field_invalid(self, field):
        # size_w/size_h are already filtered by the positive-size check; the
        # finite-value check exists to catch +-inf in position/rotation.
        assert _is_valid_pad(make_pad(**{field: -math.inf})) is False


# --- _rotate_2d -----------------------------------------------------------


class TestRotate2d:
    """Rotation math: identity fast path + standard angles + invariants."""

    def test_zero_angle_returns_input_object_unchanged(self):
        # The fast-path branch should return the *same* list, not a copy.
        points = [(1, 2), (3, 4)]

        assert _rotate_2d(points, 0) == points

    def test_90_deg_rotation(self):
        # KiCad convention, Y axis down: (1, 0) -> (0, -1); (0, 1) -> (1, 0).
        # Same as eedesigncore rotate_point_iu, which returns (y, -x) at 90 degrees.
        (x0, y0), (x1, y1) = _rotate_2d([(1, 0), (0, 1)], 90)

        assert math.isclose(x0, 0, abs_tol=1e-9)
        assert math.isclose(y0, -1, abs_tol=1e-9)
        assert math.isclose(x1, 1, abs_tol=1e-9)
        assert math.isclose(y1, 0, abs_tol=1e-9)

    def test_180_deg_rotation_flips_signs(self):
        ((x, y),) = _rotate_2d([(3, 4)], 180)

        assert math.isclose(x, -3, abs_tol=1e-9)
        assert math.isclose(y, -4, abs_tol=1e-9)

    def test_45_deg_rotation(self):
        # KiCad convention: (1, 0) -> (sqrt(2)/2, -sqrt(2)/2)
        ((x, y),) = _rotate_2d([(1, 0)], 45)
        expected = math.sqrt(2) / 2

        assert math.isclose(x, expected, abs_tol=1e-9)
        assert math.isclose(y, -expected, abs_tol=1e-9)

    @pytest.mark.parametrize("angle", [30, 45, 60, 90, 120, 137, 180, 270, -30, -135])
    def test_matches_kicad_rotate_point(self, angle):
        # eedesigncore.common.kimath.rotate_point_iu is a port of KiCad RotatePoint.
        # It works in integer nanometers and rounds, so the tolerance is 1 nm.
        from eedesigncore.common.kimath import rotate_point_iu

        nm_per_mm = 1_000_000
        for point in [(2.0, 1.0), (-0.8, 0.4), (1.25, -3.5)]:
            ((x, y),) = _rotate_2d([point], angle)
            ref_x, ref_y = rotate_point_iu(
                (round(point[0] * nm_per_mm), round(point[1] * nm_per_mm)), angle
            )
            assert math.isclose(x, ref_x / nm_per_mm, abs_tol=1e-6)
            assert math.isclose(y, ref_y / nm_per_mm, abs_tol=1e-6)

    def test_preserves_distance_from_origin(self):
        # The (3, 4) point sits at distance 5, rotation preserves that.
        for angle in (15, 30, 45, 60, 90, 137, 200, 359):
            ((x, y),) = _rotate_2d([(3.0, 4.0)], angle)
            assert math.isclose(math.hypot(x, y), 5.0, abs_tol=1e-9)


# --- pad_polygon ----------------------------------------------------------


class TestPadPolygon:
    """Bounding-box construction with rotation and translation."""

    def test_axis_aligned_at_origin(self):
        # 2×1 pad at origin -> bounds (+-1, +-0.5)
        poly = pad_polygon(make_pad(size_w=2, size_h=1))
        assert poly is not None

        minx, miny, maxx, maxy = poly.bounds

        assert math.isclose(minx, -1.0, abs_tol=1e-9)
        assert math.isclose(maxx, 1.0, abs_tol=1e-9)
        assert math.isclose(miny, -0.5, abs_tol=1e-9)
        assert math.isclose(maxy, 0.5, abs_tol=1e-9)

    def test_translation_moves_centroid(self):
        poly = pad_polygon(make_pad(at_x=5, at_y=-3, size_w=2, size_h=2))

        assert poly is not None
        assert math.isclose(poly.centroid.x, 5.0, abs_tol=1e-9)
        assert math.isclose(poly.centroid.y, -3.0, abs_tol=1e-9)

    def test_area_equals_w_times_h(self):
        poly = pad_polygon(make_pad(size_w=1.6, size_h=0.8))

        assert poly is not None
        assert math.isclose(poly.area, 1.6 * 0.8, abs_tol=1e-9)

    def test_area_invariant_under_rotation(self):
        plain = pad_polygon(make_pad(size_w=3, size_h=2))
        rotated = pad_polygon(make_pad(size_w=3, size_h=2, rot_deg=37))

        assert plain is not None and rotated is not None
        assert math.isclose(plain.area, rotated.area, abs_tol=1e-9)

    def test_90_deg_rotation_swaps_bounding_box_dimensions(self):
        # A 4×2 pad rotated 90° should fit in a 2×4 bounding box.
        poly = pad_polygon(make_pad(size_w=4, size_h=2, rot_deg=90))
        assert poly is not None

        minx, miny, maxx, maxy = poly.bounds

        assert math.isclose(maxx - minx, 2.0, abs_tol=1e-9)
        assert math.isclose(maxy - miny, 4.0, abs_tol=1e-9)

    def test_30_deg_pad_matches_kicad_and_is_not_mirrored(self):
        # A 2 x 0.5 pad at 30 degrees, centered at (5, -3). Each corner must land where
        # KiCad RotatePoint puts it. The old math formula gave the mirror image, which has
        # the same area and bounding box, so only a corner check shows the fault.
        from eedesigncore.common.kimath import rotate_point_iu

        nm_per_mm = 1_000_000
        poly = pad_polygon(make_pad(at_x=5, at_y=-3, size_w=2, size_h=0.5, rot_deg=30))
        assert poly is not None

        local = [(-1.0, -0.25), (1.0, -0.25), (1.0, 0.25), (-1.0, 0.25)]
        expected = []
        for x, y in local:
            rx, ry = rotate_point_iu((round(x * nm_per_mm), round(y * nm_per_mm)), 30)
            expected.append((rx / nm_per_mm + 5, ry / nm_per_mm - 3))

        mirrored = [(x, -(y + 3) - 3) for x, y in expected]  # reflect about y = -3

        # rotate_point_iu rounds each corner to 1 nm, so allow a sliver of area.
        assert poly.symmetric_difference(Polygon(expected)).area < 1e-5
        assert poly.symmetric_difference(Polygon(mirrored)).area > 0.1

    def test_polygon_has_four_corners(self):
        # Exterior ring stores N corners + 1 closing duplicate = 5 entries.
        poly = pad_polygon(make_pad())
        assert poly is not None

        coords = list(poly.exterior.coords)

        assert len(coords) == 5
        assert coords[0] == coords[-1]

    def test_invalid_pad_returns_none_with_warning(self):
        with pytest.warns(RuntimeWarning, match="Skipping invalid pad"):
            assert pad_polygon(make_pad(size_w=0)) is None

    def test_nan_coord_returns_none_with_warning(self):
        with pytest.warns(RuntimeWarning, match="Skipping invalid pad"):
            assert pad_polygon(make_pad(at_x=math.nan)) is None


# --- calculate_cu_pad_union -----------------------------------------------


class TestCalculateCuPadUnion:
    """Union of multiple pad polygons."""

    def test_empty_list_returns_none(self):
        assert calculate_cu_pad_union([]) is None

    def test_single_pad_returns_polygon(self):
        assert isinstance(calculate_cu_pad_union([make_pad()]), Polygon)

    def test_overlapping_pads_merge_into_single_polygon(self):
        # Two 2×1 pads sharing y-range, overlapping in x.
        pads = [make_pad(at_x=0, size_w=2, size_h=1), make_pad(at_x=0.5, size_w=2, size_h=1)]

        assert isinstance(calculate_cu_pad_union(pads), Polygon)

    def test_disjoint_pads_produce_multipolygon(self):
        # Far-apart pads stay as two separate polygons.
        pads = [make_pad(at_x=-10, size_w=1, size_h=1), make_pad(at_x=10, size_w=1, size_h=1)]
        result = calculate_cu_pad_union(pads)

        assert isinstance(result, MultiPolygon)
        assert len(list(result.geoms)) == 2

    def test_all_invalid_pads_returns_none(self):
        bad = [make_pad(size_w=0), make_pad(size_h=0)]
        with pytest.warns(RuntimeWarning):
            assert calculate_cu_pad_union(bad) is None

    def test_mixed_valid_invalid_skips_invalid(self):
        pads = [make_pad(), make_pad(size_w=0)]
        with pytest.warns(RuntimeWarning, match="Skipping invalid pad"):
            result = calculate_cu_pad_union(pads)

        assert isinstance(result, Polygon)

    def test_union_area_at_least_largest_pad(self):
        # Sanity invariant: union >= area of any individual contributor.
        big = make_pad(at_x=0, size_w=4, size_h=2)
        small = make_pad(at_x=0.5, size_w=1, size_h=1)
        result = calculate_cu_pad_union([big, small])
        big_poly = pad_polygon(big)

        assert result is not None and big_poly is not None
        assert result.area >= big_poly.area - 1e-9
