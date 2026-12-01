"""
Unit tests for eedesignfootprints.courtyard.project_step_model.

The expected positions come from eedesigncore.common.kimath.rotate_point_iu, a port of
KiCad RotatePoint, applied in the order KiCad 10.0.3 builds the model matrix in
``3d-viewer/3d_rendering/opengl/render_3d_opengl.cpp`` (``get3dModelsFromFootprint``):
scale, rotate X by -rx, rotate Y by -ry, rotate Z by -rz, add the offset, and negate Y
to go from the 3D frame (Y up) to the footprint frame (Y down).

RotatePoint(a) on a pair (u, v) equals a right-hand rotation by -a. So a right-hand
rotation by -rx about X is RotatePoint(rx) on (y, z), about Y is RotatePoint(ry) on
(z, x), and about Z is RotatePoint(rz) on (x, y).
"""

import math

import pytest
from eedesigncore.common.kimath import rotate_point_iu
from shapely.geometry import MultiPoint

from eedesignfootprints.courtyard.project_step_model import _apply_transform, project_step_model

NM_PER_MM = 1_000_000


def _kicad_rotate(u: float, v: float, angle_deg: float) -> tuple[float, float]:
    """RotatePoint through eedesigncore, in millimeters."""
    ru, rv = rotate_point_iu((round(u * NM_PER_MM), round(v * NM_PER_MM)), angle_deg)
    return ru / NM_PER_MM, rv / NM_PER_MM


def _kicad_place(point, offset, scale, rotate_deg):
    """Reference placement of one model point, built only from RotatePoint."""
    x, y, z = (p * s for p, s in zip(point, scale, strict=False))
    rx, ry, rz = rotate_deg
    y, z = _kicad_rotate(y, z, rx)
    z, x = _kicad_rotate(z, x, ry)
    x, y = _kicad_rotate(x, y, rz)
    return (x + offset[0], -(y + offset[1]), z + offset[2])


# An asymmetric body: a 3 x 1 x 0.5 box with one corner on the model origin. It sits
# entirely in +X and +Y of the model frame, so a mirror or a wrong turn moves it.
BOX_CORNERS = [(x, y, z) for x in (0.0, 3.0) for y in (0.0, 1.0) for z in (0.0, 0.5)]


class TestApplyTransform:
    """Point placement against the RotatePoint reference."""

    def test_identity_flips_y_into_the_footprint_frame(self):
        ((x, y, z),) = _apply_transform([(1.0, 2.0, 0.0)], (0, 0, 0), (1, 1, 1), (0, 0, 0))

        assert (x, y, z) == pytest.approx((1.0, -2.0, 0.0))

    def test_y_offset_moves_the_model_toward_negative_footprint_y(self):
        # A model point at Y 2 with a Y offset of 0.5 lands at footprint Y -2.5.
        ((x, y, z),) = _apply_transform([(1.0, 2.0, 0.0)], (0, 0.5, 0), (1, 1, 1), (0, 0, 0))

        assert (x, y, z) == pytest.approx((1.0, -2.5, 0.0))

    @pytest.mark.parametrize(
        "rotate_deg",
        [
            (0, 0, 30),
            (0, 0, 90),
            (0, 0, -45),
            (0, 0, 120),
            (90, 0, 0),
            (0, 90, 0),
            (-90, 0, 180),
            (15, -20, 35),
        ],
    )
    def test_matches_kicad_for_rotation_offset_and_scale(self, rotate_deg):
        offset = (0.25, 0.5, 0.1)
        scale = (1.0, 2.0, 1.0)
        placed = _apply_transform(BOX_CORNERS, offset, scale, rotate_deg)

        for got, corner in zip(placed, BOX_CORNERS, strict=False):
            want = _kicad_place(corner, offset, scale, rotate_deg)
            assert got == pytest.approx(want, abs=1e-5)


@pytest.fixture(scope="module")
def asymmetric_step_bytes() -> bytes:
    """STEP bytes for the 3 x 1 x 0.5 box with a corner on the origin."""
    import os
    import tempfile

    from eedesignfootprints.models.solid import Assembly, Part, box

    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "asymmetric.step")
    try:
        Assembly("asymmetric", (Part("box", box((3, 1, 0.5)), (0.5, 0.5, 0.5)),)).to_step(path)
        with open(path, "rb") as handle:
            return handle.read()
    finally:
        os.unlink(path)
        os.rmdir(folder)


class TestProjectStepModel:
    """End to end: real STEP bytes through the mesh to the top-down outline."""

    def test_unrotated_box_with_y_offset_lies_above_the_origin(self, asymmetric_step_bytes):
        outline = project_step_model(asymmetric_step_bytes, offset=(0, 0.5, 0))
        assert outline is not None

        min_x, min_y, max_x, max_y = outline.bounds

        # Model Y 0..1 plus offset 0.5 is 3D Y 0.5..1.5, which is footprint Y -1.5..-0.5.
        assert (min_x, min_y, max_x, max_y) == pytest.approx((0.0, -1.5, 3.0, -0.5), abs=1e-6)

    @pytest.mark.parametrize("rotate_z", [30, -60, 135])
    def test_rotated_box_with_y_offset_matches_kicad(self, asymmetric_step_bytes, rotate_z):
        offset = (0.0, 0.5, 0.0)
        rotate_deg = (0.0, 0.0, float(rotate_z))
        outline = project_step_model(asymmetric_step_bytes, offset, (1, 1, 1), rotate_deg)
        assert outline is not None

        expected_points = [_kicad_place(c, offset, (1, 1, 1), rotate_deg)[:2] for c in BOX_CORNERS]
        expected = MultiPoint(expected_points).convex_hull
        mirrored = MultiPoint([(x, -y) for x, y in expected_points]).convex_hull

        assert math.isclose(outline.area, 3.0, abs_tol=1e-6)
        assert outline.symmetric_difference(expected).area < 1e-4
        assert outline.symmetric_difference(mirrored).area > 1.0
