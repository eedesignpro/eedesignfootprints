"""The 3D chip body. CadQuery is slow, so the built body is a module fixture."""

from __future__ import annotations

import subprocess
import sys

import pytest

from eedesignfootprints.models import solid as cad
from eedesignfootprints.models.chip import PIN_THICKNESS_RATIO, build_chip_body

BODY = {
    "body_length_mm": 1.0,
    "body_width_mm": 0.5,
    "body_height_mm": 0.35,
    "terminal_band_mm": 0.2,
}


@pytest.fixture(scope="module")
def body():
    return build_chip_body(**BODY)


class TestBuildChipBody:
    def test_it_reports_the_nominal_it_was_given(self, body):
        assert body.length_mm == pytest.approx(1.0)
        assert body.width_mm == pytest.approx(0.5)
        assert body.height_mm == pytest.approx(0.35)

    def test_the_envelope_is_exactly_the_nominal_body(self, body):
        """Nothing stands proud. KiCad's own R_0402_1005Metric.step measures the same."""
        assert body.overall_width_mm == pytest.approx(0.5)
        assert body.overall_height_mm == pytest.approx(0.35)

    def test_no_two_solids_overlap(self, body):
        """The defining property. Summed volume above the bounding box means two solids
        interpenetrate, which is what produced render artifacts before `pins.cut(case)`."""
        compound = body.assembly.compound()
        bounds = cad.bounds(compound)
        box_volume = bounds.xlen * bounds.ylen * bounds.zlen
        solid_volume = sum(cad.volume(s) for s in cad.solids(compound))
        assert solid_volume <= box_volume + 1e-9

    def test_the_volume_matches_the_kicad_model(self, body):
        """KiCad ships R_0402_1005Metric.step at 0.163448 mm^3 for this body. Measured
        2026-08-31 against
        `C:/Program Files/KiCad/10.0/share/kicad/3dmodels/Resistor_SMD.3dshapes`."""
        volume = sum(cad.volume(s) for s in cad.solids(body.assembly.compound()))
        assert volume == pytest.approx(0.163448, abs=1e-5)

    def test_the_termination_metal_defaults_to_a_tenth_of_the_height(self, body):
        assert body.pin_thickness_mm == pytest.approx(0.35 * PIN_THICKNESS_RATIO)

    def test_the_edge_fillet_defaults_to_the_metal_thickness(self, body):
        assert body.edge_fillet_mm == pytest.approx(body.pin_thickness_mm)

    def test_the_body_sits_on_the_seating_plane(self, body):
        """Z zero is the board. A model that floats or sinks renders wrong in 3D."""
        bounds = cad.bounds(body.assembly.compound())
        assert bounds.zmin == pytest.approx(0.0, abs=1e-9)

    def test_the_body_is_centred_in_x_and_y(self, body):
        bounds = cad.bounds(body.assembly.compound())
        assert bounds.xmin == pytest.approx(-bounds.xmax)
        assert bounds.ymin == pytest.approx(-bounds.ymax)

    def test_the_length_is_not_grown_by_the_caps(self, body):
        """A cap reaches inward along X, so it must not extend the body."""
        bounds = cad.bounds(body.assembly.compound())
        assert bounds.xlen == pytest.approx(1.0)

    @pytest.mark.parametrize(
        "field",
        ["body_length_mm", "body_width_mm", "body_height_mm", "terminal_band_mm"],
    )
    def test_a_non_positive_dimension_is_refused(self, field):
        with pytest.raises(ValueError, match=f"{field} .* is not positive"):
            build_chip_body(**dict(BODY, **{field: 0.0}))

    def test_terminal_bands_that_meet_are_refused(self):
        with pytest.raises(ValueError, match="meet inside a body"):
            build_chip_body(**dict(BODY, terminal_band_mm=0.6))

    def test_a_zero_fillet_is_allowed(self):
        """A square-edged body is legal. The fillet is cosmetic."""
        built = build_chip_body(**BODY, edge_fillet_mm=0.0)
        assert built.length_mm == pytest.approx(1.0)

    def test_metal_thicker_than_the_body_is_refused(self):
        with pytest.raises(ValueError, match="leaves no ceramic"):
            build_chip_body(**BODY, pin_thickness_mm=0.2)

    def test_a_non_positive_metal_thickness_is_refused(self):
        with pytest.raises(ValueError, match="not positive"):
            build_chip_body(**BODY, pin_thickness_mm=0.0)


class TestStepExport:
    def test_it_writes_a_step_file(self, body, tmp_path):
        out = body.to_step(tmp_path / "nested" / "body.step")
        assert out.exists()
        assert out.read_bytes().startswith(b"ISO-10303-21;")

    def test_the_step_declares_millimetres(self, body, tmp_path):
        """A STEP in the wrong unit places a 1 mm part a metre off the board."""
        text = body.to_step(tmp_path / "body.step").read_text(encoding="ascii", errors="ignore")
        assert "MILLI" in text.upper()

    def test_to_step_bytes_returns_the_payload(self, body, tmp_path):
        payload = body.to_step_bytes(tmp_path)
        assert payload.startswith(b"ISO-10303-21;")
        assert len(payload) > 1000


def test_separate_processes_write_identical_step_bytes(tmp_path):
    """Open CASCADE orders color groups differently in each process. The writer fixes it."""
    script = (
        "import sys; from eedesignfootprints.models.chip import build_chip_body; "
        "build_chip_body(body_length_mm=1.6, body_width_mm=0.8, body_height_mm=0.45, "
        "terminal_band_mm=0.3).to_step(sys.argv[1])"
    )
    paths = [tmp_path / f"run{index}.step" for index in range(3)]
    for path in paths:
        subprocess.run([sys.executable, "-c", script, str(path)], check=True, timeout=120)
    first = paths[0].read_bytes()
    assert all(path.read_bytes() == first for path in paths[1:])
    assert b"1970-01-01T00:00:00" in first
    assert b"COLOUR_RGB" in first
