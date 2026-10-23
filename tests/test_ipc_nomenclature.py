"""The IPC name builder, and the footprint name composed around it."""

from __future__ import annotations

import pytest

from eedesignfootprints.ipc.nomenclature import (
    compose_base,
    height_code,
    ipc_base_name,
    parse_ipc_base,
    plane_code,
)
from eedesignfootprints.ipc.rules import LandProtrusion


class TestDimensionCodes:
    def test_plane_code_uses_tenths_of_a_millimetre(self):
        assert plane_code(1.0) == "10"
        assert plane_code(0.5) == "05"
        assert plane_code(1.6) == "16"
        assert plane_code(3.2) == "32"

    def test_height_code_uses_hundredths_of_a_millimetre(self):
        assert height_code(0.35) == "35"
        assert height_code(0.55) == "55"
        assert height_code(0.9) == "90"

    def test_the_two_scales_differ_deliberately(self):
        """IPC-7351B uses 0.1 mm in the plane and 0.01 mm for height. Pin it."""
        assert plane_code(0.5) != height_code(0.5)


class TestIpcBaseName:
    def test_1005_chip_resistor_nominal(self):
        assert (
            ipc_base_name(
                family="resistor_chip",
                body_length_mm=1.0,
                body_width_mm=0.5,
                body_height_mm=0.35,
                level=LandProtrusion.NOMINAL,
            )
            == "RESC1005X35N"
        )

    def test_1608_chip_capacitor_matches_the_published_form(self):
        """CAPC1608X90N is a documented IPC name. It anchors both scales at once."""
        assert (
            ipc_base_name(
                family="capacitor_chip",
                body_length_mm=1.6,
                body_width_mm=0.8,
                body_height_mm=0.9,
                level=LandProtrusion.NOMINAL,
            )
            == "CAPC1608X90N"
        )

    @pytest.mark.parametrize(
        ("level", "suffix"),
        [(LandProtrusion.LEAST, "L"), (LandProtrusion.NOMINAL, "N"), (LandProtrusion.MOST, "M")],
    )
    def test_density_sets_the_trailing_letter(self, level, suffix):
        name = ipc_base_name(
            family="resistor_chip",
            body_length_mm=1.0,
            body_width_mm=0.5,
            body_height_mm=0.35,
            level=level,
        )
        assert name.endswith(suffix)

    def test_an_unknown_family_names_the_known_ones(self):
        with pytest.raises(KeyError, match="Known families"):
            ipc_base_name(
                family="flux_capacitor",
                body_length_mm=1.0,
                body_width_mm=0.5,
                body_height_mm=0.35,
                level=LandProtrusion.NOMINAL,
            )

    def test_the_ipc_name_holds_no_underscore(self):
        """The parse in `parse_ipc_base` depends on this."""
        name = ipc_base_name(
            family="inductor_chip",
            body_length_mm=2.0,
            body_width_mm=1.2,
            body_height_mm=1.0,
            level=LandProtrusion.MOST,
        )
        assert "_" not in name


class TestComposeBase:
    MARKER = "MARK"

    def test_with_no_marker_the_base_is_the_ipc_name(self):
        composed = compose_base(ipc_base="RESC1005X35N")
        assert composed.base == "RESC1005X35N"
        assert composed.semantic is None
        assert composed.marker is None

    def test_a_marker_is_the_last_segment(self):
        composed = compose_base(ipc_base="RESC1005X35N", marker=self.MARKER)
        assert composed.base == f"RESC1005X35N_{self.MARKER}"

    def test_semantic_follows_the_ipc_base(self):
        composed = compose_base(ipc_base="RESC1005X35N", semantic="TRIMMED")
        assert composed.base == "RESC1005X35N_TRIMMED"

    def test_semantic_sits_between_the_ipc_base_and_the_marker(self):
        composed = compose_base(ipc_base="RESC1005X35N", marker=self.MARKER, semantic="TRIMMED")
        assert composed.base == f"RESC1005X35N_TRIMMED_{self.MARKER}"

    @pytest.mark.parametrize("bad", ["lower", "HAS_UNDERSCORE", "", "-LEADING"])
    def test_a_bad_semantic_suffix_is_refused(self, bad):
        with pytest.raises(ValueError, match="semantic suffix"):
            compose_base(ipc_base="RESC1005X35N", semantic=bad)

    def test_a_hyphen_is_allowed_in_a_semantic_suffix(self):
        composed = compose_base(ipc_base="RESC1005X35N", semantic="ONEOFF-A")
        assert composed.base == "RESC1005X35N_ONEOFF-A"


class TestParseIpcBase:
    @pytest.mark.parametrize("semantic", [None, "CUST", "TRIMMED", "ONEOFF-A"])
    def test_the_ipc_base_survives_composition(self, semantic):
        base = compose_base(ipc_base="RESC1005X35N", semantic=semantic).base
        assert parse_ipc_base(base) == "RESC1005X35N"

    def test_a_plain_ipc_name_parses_to_itself(self):
        assert parse_ipc_base("CAPC1608X90N") == "CAPC1608X90N"
