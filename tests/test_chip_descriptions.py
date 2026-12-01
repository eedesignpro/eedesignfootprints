"""The package description loader. A missing field must name itself, not default."""

from __future__ import annotations

import math

import pytest

from eedesignfootprints.descriptions.chip import (
    ChipDescription,
    DescriptionError,
    chip_from_mapping,
    dimension_from,
    load_chip_descriptions,
)
from eedesignfootprints.ipc.rules import LandProtrusion

MINIMAL = {
    "family": "resistor_chip",
    "ipc_class": "chip_smaller_0603",
    "densities": ["nominal"],
    "body_length": {"nominal": 1.0, "minimum": 1.0, "maximum": 1.1},
    "body_width": {"nominal": 0.5, "minimum": 0.48, "maximum": 0.6},
    "body_height": {"nominal": 0.35, "minimum": 0.3, "maximum": 0.4},
    "terminal_gap": {"minimum": 0.4, "maximum": 0.7},
    "terminal_band_mm": 0.2,
}


def without(key):
    return {k: v for k, v in MINIMAL.items() if k != key}


class TestDimensionFrom:
    def test_minimum_and_maximum(self):
        d = dimension_from({"minimum": 1.0, "maximum": 1.1}, "body_length", "X")
        assert (d.minimum_mm, d.maximum_mm) == pytest.approx((1.0, 1.1))

    def test_nominal_and_tolerance(self):
        d = dimension_from({"nominal": 1.0, "tolerance": 0.05}, "body_length", "X")
        assert (d.minimum_mm, d.maximum_mm) == pytest.approx((0.95, 1.05))

    def test_a_bare_number_is_refused(self):
        """The IPC formulas consume bounds. One number throws away the input."""
        with pytest.raises(DescriptionError, match="not a toleranced dimension"):
            dimension_from(1.0, "body_length", "X")

    def test_both_spellings_at_once_are_refused(self):
        with pytest.raises(DescriptionError, match="Pick one"):
            dimension_from(
                {"minimum": 1.0, "maximum": 1.1, "nominal": 1.0, "tolerance": 0.05},
                "body_length",
                "X",
            )

    def test_neither_spelling_is_refused(self):
        with pytest.raises(DescriptionError, match="neither spelling"):
            dimension_from({"about": 1.0}, "body_length", "X")

    def test_inverted_bounds_are_refused(self):
        with pytest.raises(DescriptionError, match="below minimum"):
            dimension_from({"minimum": 1.1, "maximum": 1.0}, "body_length", "X")

    def test_the_message_names_the_field(self):
        with pytest.raises(DescriptionError, match=r"SMD_0402\.body_length"):
            dimension_from(1.0, "body_length", "SMD_0402")


class TestChipFromMapping:
    def test_the_minimal_description_loads(self):
        d = chip_from_mapping("SMD_0402", MINIMAL)
        assert isinstance(d, ChipDescription)
        assert d.family == "resistor_chip"
        assert d.densities == (LandProtrusion.NOMINAL,)

    def test_a_single_density_string_is_accepted(self):
        d = chip_from_mapping("X", dict(MINIMAL, densities="most"))
        assert d.densities == (LandProtrusion.MOST,)

    @pytest.mark.parametrize(
        "key",
        [
            "family",
            "ipc_class",
            "densities",
            "body_length",
            "body_width",
            "body_height",
            "terminal_gap",
            "terminal_band_mm",
        ],
    )
    def test_every_required_field_names_itself_when_missing(self, key):
        with pytest.raises(DescriptionError, match=key):
            chip_from_mapping("SMD_0402", without(key))

    def test_an_unknown_family_is_refused(self):
        with pytest.raises(DescriptionError, match="no IPC prefix"):
            chip_from_mapping("X", dict(MINIMAL, family="flux_capacitor"))

    def test_an_unknown_level_lists_every_accepted_spelling(self):
        with pytest.raises(DescriptionError, match="Accepted"):
            chip_from_mapping("X", dict(MINIMAL, densities=["dense"]))

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("least", LandProtrusion.LEAST),
            ("high", LandProtrusion.LEAST),
            ("C", LandProtrusion.LEAST),
            ("nominal", LandProtrusion.NOMINAL),
            ("medium", LandProtrusion.NOMINAL),
            ("most", LandProtrusion.MOST),
            ("low", LandProtrusion.MOST),
        ],
    )
    def test_either_vocabulary_resolves(self, text, expected):
        """`least` protrusion and `high` density are one level. The words run opposite."""
        described = chip_from_mapping("X", dict(MINIMAL, densities=[text]))
        assert described.densities == (expected,)

    def test_an_empty_density_list_is_refused(self):
        with pytest.raises(DescriptionError, match="never defaulted"):
            chip_from_mapping("X", dict(MINIMAL, densities=[]))

    def test_a_non_positive_terminal_band_is_refused(self):
        with pytest.raises(DescriptionError, match="not positive"):
            chip_from_mapping("X", dict(MINIMAL, terminal_band_mm=0))

    def test_terminal_bands_that_meet_are_refused(self):
        """Two bands wider than half the body would overlap inside it."""
        with pytest.raises(DescriptionError, match="meet or"):
            chip_from_mapping("X", dict(MINIMAL, terminal_band_mm=0.6))

    def test_description_text_names_the_body_size(self):
        d = chip_from_mapping("X", dict(MINIMAL, code_imperial="0402"))
        assert "1.0x0.5mm" in d.description_text
        assert "0402" in d.description_text


class TestTerminalGap:
    def test_a_stated_gap_is_used_as_given(self):
        described = chip_from_mapping("X", MINIMAL)
        assert described.terminal_gap.minimum_mm == pytest.approx(0.4)
        assert described.terminal_gap.maximum_mm == pytest.approx(0.7)

    def test_a_termination_length_derives_the_gap(self):
        """S runs from Lmin - 2Tmax to Lmax - 2Tmin, and carries an RMS tolerance.

        The real minimum and maximum are the worst case. The root-sum-square tolerance is
        carried alongside, and `TolerancedSize` narrows the range about its midpoint when
        IPC consumes it. The narrowing is not applied here.
        """
        raw = {k: v for k, v in MINIMAL.items() if k != "terminal_gap"}
        raw["body_length"] = {"nominal": 0.6, "tolerance": 0.05}
        raw["body_width"] = {"nominal": 0.3, "tolerance": 0.05}
        raw["terminal_length"] = {"nominal": 0.15, "tolerance": 0.05}
        raw["terminal_band_mm"] = 0.1

        described = chip_from_mapping("SMD_0201", raw)
        gap = described.terminal_gap

        assert gap.minimum_mm == pytest.approx(0.55 - 2 * 0.20), "Lmin - 2*Tmax"
        assert gap.maximum_mm == pytest.approx(0.65 - 2 * 0.10), "Lmax - 2*Tmin"
        assert gap.tolerance_rms_mm == pytest.approx(math.sqrt(0.1**2 + 2 * 0.1**2))

    def test_the_derived_gap_narrows_about_its_midpoint(self):
        """The centred narrowing IPC applies. Anchoring it at Smin shrinks every gap."""
        raw = {k: v for k, v in MINIMAL.items() if k != "terminal_gap"}
        raw["body_length"] = {"minimum": 1.0, "maximum": 1.1}
        raw["body_width"] = {"minimum": 0.48, "maximum": 0.6}
        raw["terminal_length"] = {"minimum": 0.1, "maximum": 0.3}
        raw["terminal_band_mm"] = 0.2

        gap = chip_from_mapping("SMD_0402", raw).terminal_gap

        assert gap.midpoint_mm == pytest.approx(0.65)
        assert gap.maximum_rms_mm == pytest.approx(0.8)
        assert gap.minimum_rms_mm == pytest.approx(0.5)
        assert gap.maximum_rms_mm - gap.minimum_rms_mm == pytest.approx(gap.tolerance_rms_mm)

    def test_stating_both_is_refused(self):
        raw = dict(MINIMAL, terminal_length={"nominal": 0.15, "tolerance": 0.05})
        with pytest.raises(DescriptionError, match="Pick one"):
            chip_from_mapping("X", raw)

    def test_stating_neither_is_refused(self):
        raw = {k: v for k, v in MINIMAL.items() if k != "terminal_gap"}
        with pytest.raises(DescriptionError, match="terminal_length"):
            chip_from_mapping("X", raw)

    def test_terminations_that_consume_the_body_are_refused(self):
        raw = {k: v for k, v in MINIMAL.items() if k != "terminal_gap"}
        raw["terminal_length"] = {"nominal": 0.6, "tolerance": 0.01}
        with pytest.raises(DescriptionError, match="leaves no gap"):
            chip_from_mapping("X", raw)


class TestLoadChipDescriptions:
    def test_the_shipped_resistor_file_loads(self):
        from importlib import resources

        path = resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        loaded = load_chip_descriptions(str(path))
        assert loaded, "the shipped file names at least one package"
        assert all(d.family == "resistor_chip" for d in loaded.values())

    def test_the_ipc_class_follows_the_0603_boundary(self):
        """The table splits at 0603 imperial, 1608 metric. A description on the wrong side of
        that line would get the wrong fillet goals, and nothing else would report it.

        The metric code is compared, because it grows with the size: the imperial 01005 is
        smaller than 0603, but as a number it is larger."""
        from importlib import resources

        path = resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        for key, described in load_chip_descriptions(str(path)).items():
            metric = int(described.code_metric)
            expected = "chip_smaller_0603" if metric < 1608 else "chip_0603_and_larger"
            assert described.ipc_class == expected, key

    def test_every_shipped_entry_generates_both_levels(self):
        from importlib import resources

        path = resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        for key, described in load_chip_descriptions(str(path)).items():
            assert set(described.densities) == {
                LandProtrusion.NOMINAL,
                LandProtrusion.LEAST,
            }, key

    def test_every_shipped_entry_states_a_body_height(self):
        """The 3D model needs it, and the IPC name encodes it."""
        from importlib import resources

        path = resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        for key, described in load_chip_descriptions(str(path)).items():
            assert described.body_height.effective_nominal_mm > 0, key

    def test_every_shipped_entry_carries_a_datasheet(self):
        from importlib import resources

        path = resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        for key, d in load_chip_descriptions(str(path)).items():
            assert d.datasheet.startswith("http"), key

    def test_a_file_holding_no_mapping_is_refused(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        bad.write_text("- just\n- a\n- list\n", encoding="utf-8")
        with pytest.raises(DescriptionError, match="no mapping"):
            load_chip_descriptions(bad)

    def test_a_malformed_entry_names_its_key(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        bad.write_text("SMD_0402:\n  family: resistor_chip\n", encoding="utf-8")
        with pytest.raises(DescriptionError, match="SMD_0402"):
            load_chip_descriptions(bad)
