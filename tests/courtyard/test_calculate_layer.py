"""
Unit tests for the math helpers in eedesignfootprints.courtyard.calculate_layers:
  _snap_point, _circle_through_3_points, _sample_arc

Coverage:
- Input handling: 2-tuples / 3-tuples of floats; default grid and sample count.
- Edge cases: origin, negatives, exact-grid values, collinear points, near-collinear.
- Calculation: snap distance bounded by grid/2, circumscribed-circle invariants
  (radius == distance to each input point), arc sampling preserves endpoints,
  all sampled points lie on the circle, sweep direction passes through midpoint
"""

import math

from eedesignfootprints.courtyard.calculate_layers import (
    _ARC_SAMPLE_COUNT,
    _SNAP_GRID,
    _circle_through_3_points,
    _sample_arc,
    _snap_point,
)

# --- _snap_point -------------------------------------------------------------


class TestSnapPt:
    """Quantization to the nearest grid multiple."""

    def test_origin_snaps_to_origin(self):
        assert _snap_point((0.0, 0.0)) == (0.0, 0.0)

    def test_exact_grid_multiple_unchanged(self):
        # Multiples of _SNAP_GRID round-trip exactly.
        x = 2 * _SNAP_GRID
        y = 3 * _SNAP_GRID
        sx, sy = _snap_point((x, y))

        assert math.isclose(sx, x, abs_tol=1e-9)
        assert math.isclose(sy, y, abs_tol=1e-9)

    def test_snaps_to_nearest_grid(self):
        # 0.05 with grid 0.04 -> rounds to 0.04 (nearest multiple).
        sx, sy = _snap_point((0.05, 0.05))

        assert math.isclose(sx, _SNAP_GRID, abs_tol=1e-9)
        assert math.isclose(sy, _SNAP_GRID, abs_tol=1e-9)

    def test_snaps_negative_values(self):
        sx, sy = _snap_point((-0.05, -0.05))

        assert math.isclose(sx, -_SNAP_GRID, abs_tol=1e-9)
        assert math.isclose(sy, -_SNAP_GRID, abs_tol=1e-9)

    def test_custom_grid(self):
        # Override the default _SNAP_GRID with grid=1.0.
        sx, sy = _snap_point((0.5, 1.7), grid=1.0)
        # 0.5 -> 0 (Python's bankers rounding picks even on .5 boundary).

        assert math.isclose(sx, 0.0, abs_tol=1e-9)
        assert math.isclose(sy, 2.0, abs_tol=1e-9)

    def test_distance_from_input_bounded_by_half_grid(self):
        # Snap-to-nearest moves the point by at most grid/2 in any axis.
        for x, y in [(0.013, -0.027), (0.1, 0.099), (1.234, -5.678)]:
            sx, sy = _snap_point((x, y))
            assert abs(sx - x) <= _SNAP_GRID / 2 + 1e-9
            assert abs(sy - y) <= _SNAP_GRID / 2 + 1e-9


# --- _circle_through_3_points ---------------------------------------------


class TestCircleThrough3Points:
    """Circumscribed circle through three non-collinear points."""

    def test_unit_circle_axis_points(self):
        # (1, 0), (0, 1), (-1, 0) -> unit circle centred at origin.
        result = _circle_through_3_points((1, 0), (0, 1), (-1, 0))
        assert result is not None
        cx, cy, r = result

        assert math.isclose(cx, 0.0, abs_tol=1e-9)
        assert math.isclose(cy, 0.0, abs_tol=1e-9)
        assert math.isclose(r, 1.0, abs_tol=1e-9)

    def test_offset_circle(self):
        # Three points sampled at 0°/120°/240° on a circle at (5, 5), r=2.
        cx0, cy0, r0 = 5.0, 5.0, 2.0
        p1 = (cx0 + r0, cy0)
        p2 = (cx0 + r0 * math.cos(math.radians(120)), cy0 + r0 * math.sin(math.radians(120)))
        p3 = (cx0 + r0 * math.cos(math.radians(240)), cy0 + r0 * math.sin(math.radians(240)))

        result = _circle_through_3_points(p1, p2, p3)
        assert result is not None
        cx, cy, r = result

        assert math.isclose(cx, cx0, abs_tol=1e-9)
        assert math.isclose(cy, cy0, abs_tol=1e-9)
        assert math.isclose(r, r0, abs_tol=1e-9)

    def test_radius_matches_distance_to_each_point(self):
        # Independent invariant: r must equal |centre - p_i| for every input p_i.
        p1, p2, p3 = (0, 0), (4, 0), (2, 3)

        result = _circle_through_3_points(p1, p2, p3)
        assert result is not None
        cx, cy, r = result

        for px, py in (p1, p2, p3):
            assert math.isclose(math.hypot(px - cx, py - cy), r, abs_tol=1e-9)

    def test_above_epsilon_returns_circle(self):
        # A triangle with tiny but >> epsilon area still yields a valid circle.
        result = _circle_through_3_points((0, 0), (1, 0.001), (2, 0))
        assert result is not None

    def test_collinear_horizontal_returns_none(self):
        assert _circle_through_3_points((0, 0), (1, 0), (2, 0)) is None

    def test_collinear_vertical_returns_none(self):
        assert _circle_through_3_points((0, 0), (0, 1), (0, 2)) is None

    def test_collinear_diagonal_returns_none(self):
        assert _circle_through_3_points((0, 0), (1, 1), (2, 2)) is None

    def test_near_collinear_within_epsilon_returns_none(self):
        # Deviation of 1e-15 from collinear is well below the 1e-10 epsilon.
        assert _circle_through_3_points((0, 0), (1, 1e-15), (2, 0)) is None


# --- _sample_arc ----------------------------------------------------------


class TestSampleArc:
    """Arc sampling: n+1 points lying on the circumscribed circle."""

    def test_default_returns_n_plus_one_points(self):
        # Default sample count is _ARC_SAMPLE_COUNT -> 33 points.
        points = _sample_arc((1, 0), (0, 1), (-1, 0))
        assert len(points) == _ARC_SAMPLE_COUNT + 1

    def test_custom_n_returns_n_plus_one_points(self):
        points = _sample_arc((1, 0), (0, 1), (-1, 0), n=8)
        assert len(points) == 9

    def test_first_and_last_match_endpoints(self):
        start, mid, end = (1, 0), (0, 1), (-1, 0)
        points = _sample_arc(start, mid, end, n=16)

        assert math.isclose(points[0][0], start[0], abs_tol=1e-9)
        assert math.isclose(points[0][1], start[1], abs_tol=1e-9)
        assert math.isclose(points[-1][0], end[0], abs_tol=1e-9)
        assert math.isclose(points[-1][1], end[1], abs_tol=1e-9)

    def test_all_points_lie_on_circumscribed_circle(self):
        # Three points on the unit circle -> every sampled point has |p| ≈ 1.
        points = _sample_arc((1, 0), (0, 1), (-1, 0), n=16)
        for x, y in points:
            assert math.isclose(math.hypot(x, y), 1.0, abs_tol=1e-9)

    def test_arc_passes_close_to_midpoint(self):
        # The arc was built to traverse `mid`; at least one sample should land near it.
        start, mid, end = (1, 0), (0, 1), (-1, 0)
        points = _sample_arc(start, mid, end, n=32)
        min_dist = min(math.hypot(x - mid[0], y - mid[1]) for x, y in points)

        assert min_dist < 0.01

    def test_collinear_falls_back_to_three_points(self):
        # No valid circle -> return [start, mid, end] verbatim.
        assert _sample_arc((0, 0), (1, 0), (2, 0)) == [(0, 0), (1, 0), (2, 0)]

    def test_short_arc_does_not_take_the_long_way_round(self):
        # Endpoints 90° apart with `mid` between them — the sweep should be ~pi/2, not ~3pi/2.
        # Sum the absolute angular step between consecutive samples and assert it stays under pi.
        start = (1.0, 0.0)
        mid = (math.cos(math.radians(45)), math.sin(math.radians(45)))
        end = (0.0, 1.0)
        points = _sample_arc(start, mid, end, n=32)
        total_angle = 0.0

        for (x1, y1), (x2, y2) in zip(points[:-1], points[1:], strict=False):
            a1 = math.atan2(y1, x1)
            a2 = math.atan2(y2, x2)
            # Normalise the delta to [-pi, pi] to avoid wrap-around inflation.
            total_angle += abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi)
        assert total_angle < math.pi
