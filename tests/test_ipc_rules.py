"""The IPC class table loads, and every class it declares is complete.

These tests read the shipped table. They assert structure and invariants, not the IPC
numbers themselves: a transcription error in a value is caught by review against the
standard, and pinning the numbers twice would only pin the typo.
"""

from __future__ import annotations

import pytest

from eedesignfootprints.ipc.rules import IpcTable, LandProtrusion, load_table

EXPECTED_CLASSES = {
    "flat_no_lead",
    "chip_smaller_0603",
    "chip_0603_and_larger",
    "molded_l_lead_7351b",
    "molded_l_lead_7352",
}


@pytest.fixture
def table():
    return load_table()


def test_the_shipped_table_loads(table):
    assert isinstance(table, IpcTable)
    assert table.standard == "IPC-7351B"
    assert table.table_version


def test_every_expected_class_is_present(table):
    assert set(table.classes) == EXPECTED_CLASSES


def test_every_class_defines_all_three_density_levels(table):
    for name, ipc_class in table.classes.items():
        for level in LandProtrusion:
            offsets = ipc_class.offsets(level)
            assert offsets.courtyard > 0, f"{name} {level}"


def test_fabrication_tolerances_are_positive(table):
    assert table.fabrication.manufacturing_tolerance > 0
    assert table.fabrication.placement_tolerance > 0


def test_courtyard_excess_grows_with_material(table):
    """More material means a larger courtyard, in every class."""
    for name, ipc_class in table.classes.items():
        least = ipc_class.offsets(LandProtrusion.LEAST).courtyard
        nominal = ipc_class.offsets(LandProtrusion.NOMINAL).courtyard
        most = ipc_class.offsets(LandProtrusion.MOST).courtyard
        assert least <= nominal <= most, name


def test_toe_grows_with_material(table):
    for name, ipc_class in table.classes.items():
        toes = [
            ipc_class.offsets(d).toe
            for d in (LandProtrusion.LEAST, LandProtrusion.NOMINAL, LandProtrusion.MOST)
        ]
        assert toes == sorted(toes), name


def test_round_base_is_never_negative(table):
    for name, ipc_class in table.classes.items():
        base = ipc_class.round_base
        assert min(base.toe, base.heel, base.side) >= 0, name


def test_the_molded_classes_declare_the_heel_toe_exchange(table):
    """The exchange is deliberate and a reader comparing to IPC must be warned."""
    for name in ("molded_l_lead_7351b", "molded_l_lead_7352"):
        assert table.get(name).heel_toe_exchanged is True


def test_a_chip_class_does_not_exchange_heel_and_toe(table):
    for name in ("chip_smaller_0603", "chip_0603_and_larger"):
        assert table.get(name).heel_toe_exchanged is False


def test_the_7352_class_records_its_own_standard(table):
    """A class may override the table's standard. The 7352 class does."""
    assert table.get("molded_l_lead_7352").standard == "IPC-7352"
    assert table.get("chip_smaller_0603").standard == "IPC-7351B"


def test_an_unknown_class_lists_the_known_ones(table):
    with pytest.raises(KeyError, match="chip_smaller_0603"):
        table.get("no_such_class")


def test_a_path_override_loads_a_synthetic_table(tmp_path):
    """`load_table(path)` reads an override, so a test can exercise a class that is not
    shipped. The synthetic class below omits `standard` and `heel_toe_exchanged`, which
    proves both defaults."""
    yaml_text = """
table_version: "9.9.9"
standard: "IPC-TEST"
fabrication:
  manufacturing_tolerance: 0.2
  placement_tolerance: 0.1
classes:
  synthetic:
    style: two_terminal_chip
    applies_to: "A class that exists only in this test"
    least:   {toe: 0.1, heel: 0.0, side: 0.0, courtyard: 0.1}
    nominal: {toe: 0.2, heel: 0.0, side: 0.0, courtyard: 0.2}
    most:    {toe: 0.3, heel: 0.0, side: 0.0, courtyard: 0.3}
    round_base: {toe: 0.01, heel: 0.01, side: 0.01}
"""
    override = tmp_path / "synthetic.yaml"
    override.write_text(yaml_text, encoding="utf-8")

    table = load_table(override)
    assert table.table_version == "9.9.9"
    assert set(table.classes) == {"synthetic"}
    assert table.fabrication.manufacturing_tolerance == 0.2

    synthetic = table.get("synthetic")
    assert synthetic.standard == "IPC-TEST", "a class inherits the table's standard"
    assert synthetic.heel_toe_exchanged is False, "the exchange defaults to off"
    assert synthetic.offsets(LandProtrusion.MOST).toe == 0.3


class TestDensity:
    def test_ipc_letters_run_backwards_against_material(self):
        """Level A is the most material. Pin it, because it is the standard's trap."""
        assert LandProtrusion.MOST.ipc_letter == "A"
        assert LandProtrusion.NOMINAL.ipc_letter == "B"
        assert LandProtrusion.LEAST.ipc_letter == "C"

    def test_name_suffixes_are_distinct(self):
        suffixes = {d.name_suffix for d in LandProtrusion}
        assert suffixes == {"L", "N", "M"}
