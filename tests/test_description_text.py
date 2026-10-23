"""The human description sentence, and the float artifact that reached a shipped footprint.

The 2512 body runs 6.15 to 6.45. Its midpoint evaluates to 6.300000000000001 in binary
floating point, and `f"{value}"` prints every digit of that. Sixteen footprints shipped with

    Body 6.300000000000001x3.2mm (2512)

in the `Description` field a reader sees in KiCad.

**The geometry was never affected.** `eedesigncore` rounds a coordinate at the write, so
the fabrication outline came out at 3.15 as intended. Only the text carried the artifact,
because the text had no rounding step of its own.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from eedesignfootprints.descriptions.chip import (
    DESCRIPTION_DECIMALS,
    format_mm,
    load_chip_descriptions,
)
from eedesignfootprints.ipc.pads import TolerancedSize

DESCRIPTIONS = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "eedesignfootprints"
    / "descriptions"
    / "chip_resistors.yaml"
)


class TestFormatMm:
    def test_the_2512_midpoint_no_longer_leaks(self) -> None:
        """(6.15 + 6.45) / 2 is not 6.3 in binary floating point."""
        midpoint = (6.15 + 6.45) / 2
        assert midpoint != 6.3, "the artifact this test exists for"
        assert format_mm(midpoint) == "6.3"

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (0.6, "0.6"),
            (0.3, "0.3"),
            (1.05, "1.05"),
            (0.54, "0.54"),
            (0.825, "0.825"),
            (2.49, "2.49"),
            (3.2, "3.2"),
        ],
    )
    def test_a_clean_value_is_unchanged(self, value: float, expected: str) -> None:
        assert format_mm(value) == expected

    @pytest.mark.parametrize(("value", "expected"), [(5.0, "5.0"), (2.0, "2.0"), (1.0, "1.0")])
    def test_a_whole_number_keeps_one_decimal(self, value: float, expected: str) -> None:
        """The sentence read `2.0x1.25mm` before the fix and must still read that way."""
        assert format_mm(value) == expected

    def test_it_rounds_rather_than_truncates(self) -> None:
        assert format_mm(1.00005) == "1.0001"
        assert format_mm(1.00004) == "1.0"

    def test_it_keeps_the_stated_number_of_decimals(self) -> None:
        assert DESCRIPTION_DECIMALS == 4
        assert format_mm(0.123456) == "0.1235"

    def test_zero_is_not_special_cased_away(self) -> None:
        assert format_mm(0.0) == "0.0"


class TestEveryShippedDescription:
    """No description in the packaged set may carry a float artifact."""

    @pytest.mark.parametrize("key", sorted(load_chip_descriptions(DESCRIPTIONS)))
    def test_the_sentence_holds_no_long_decimal(self, key: str) -> None:
        text = load_chip_descriptions(DESCRIPTIONS)[key].description_text

        for token in text.replace("x", " ").replace("mm", " ").split():
            if "." not in token:
                continue
            decimals = token.split(".", 1)[1]
            if not decimals.isdigit():
                continue  # a sentence ending, not a dimension
            assert len(decimals) <= DESCRIPTION_DECIMALS, f"{key}: {text}"

    @pytest.mark.parametrize("key", sorted(load_chip_descriptions(DESCRIPTIONS)))
    def test_the_sentence_names_the_body_and_the_imperial_code(self, key: str) -> None:
        description = load_chip_descriptions(DESCRIPTIONS)[key]
        text = description.description_text

        assert "Body " in text
        assert "mm" in text
        assert f"({description.code_imperial})" in text

    def test_the_2512_sentence_is_exactly_right(self) -> None:
        text = load_chip_descriptions(DESCRIPTIONS)["SMD_2512"].description_text
        assert text == "Chip Resistor, 2-Leads, Body 6.3x3.2mm (2512)"


class TestTheMidpointItselfIsNotRounded:
    """`CLAUDE.md`: never round in an intermediate step, round once at the write.

    The fix belongs in the formatter and not in `TolerancedSize`. A rounded midpoint would
    silently change the 3D model and the fabrication outline, which are geometry.
    """

    def test_the_midpoint_keeps_full_precision(self) -> None:
        size = TolerancedSize(6.15, 6.45)
        assert size.midpoint_mm == (6.15 + 6.45) / 2
        assert size.midpoint_mm != 6.3

    def test_an_explicit_nominal_is_used_verbatim(self) -> None:
        """A description that states a nominal never reaches the midpoint at all."""
        size = TolerancedSize(6.15, 6.45, 6.3)
        assert size.effective_nominal_mm == 6.3
        assert format_mm(size.effective_nominal_mm) == "6.3"
