"""Check QFN input rejection, IPC dimensions, copper clearance, and paste area."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from eedesignfootprints.descriptions.chip import DescriptionError
from eedesignfootprints.descriptions.qfn import (
    QfnDescription,
    load_qfn_descriptions,
    qfn_from_mapping,
)
from eedesignfootprints.ipc.pads import TolerancedSize
from eedesignfootprints.ipc.qfn import derive_qfn_land
from eedesignfootprints.ipc.rules import LandProtrusion, load_table


@pytest.fixture
def description() -> QfnDescription:
    return QfnDescription(
        key="QFN16",
        body_x=TolerancedSize(2.9, 3.1),
        body_y=TolerancedSize(2.9, 3.1),
        body_height=TolerancedSize(0.8, 1.0),
        lead_length=TolerancedSize(0.35, 0.45),
        lead_width=TolerancedSize(0.2, 0.3),
        exposed_x=TolerancedSize(1.4, 1.6),
        exposed_y=TolerancedSize(1.4, 1.6),
        pitch_mm=0.5,
        pins_x=4,
        pins_y=4,
        densities=(LandProtrusion.NOMINAL, LandProtrusion.LEAST),
        datasheet="https://example.com/dimensions.pdf",
        source_note="Synthetic test dimensions",
        paste_fraction=0.5,
        paste_columns=2,
        paste_rows=2,
    )


def test_qfn_copper_and_paste_dimensions(description: QfnDescription) -> None:
    land = derive_qfn_land(description, LandProtrusion.NOMINAL, load_table())
    assert description.peripheral_count == 16
    assert land.x.z_max_mm == pytest.approx(3.7)
    assert land.x.g_min_mm >= 2.0
    assert land.x.pad_height_mm == pytest.approx(0.25)
    assert land.x == land.y
    assert land.exposed_x_mm == pytest.approx(1.6)
    assert len(land.paste_positions_mm) == 4
    area_mm2 = land.paste_width_mm * land.paste_height_mm * 4
    assert area_mm2 == pytest.approx(1.6 * 1.6 * 0.5)
    for x_mm, y_mm in land.paste_positions_mm:
        assert abs(x_mm) + land.paste_width_mm / 2 <= land.exposed_x_mm / 2
        assert abs(y_mm) + land.paste_height_mm / 2 <= land.exposed_y_mm / 2


def test_qfn_exposed_clearance_preserves_outer_span(description: QfnDescription) -> None:
    table = load_table()
    initial = derive_qfn_land(description, LandProtrusion.NOMINAL, table)
    enlarged_gap = replace(description, minimum_copper_gap_mm=0.24, pins_x=3, pins_y=3)
    land = derive_qfn_land(enlarged_gap, LandProtrusion.NOMINAL, table)
    assert land.ep_clearance_limited
    assert land.x.g_min_mm == pytest.approx(2.08)
    assert land.x.z_max_mm == initial.x.z_max_mm
    assert land.x.pad_centre_x_mm - land.x.pad_width_mm / 2 == pytest.approx(1.04)


@pytest.mark.parametrize(
    "field,value",
    [
        ("pins_x", 0),
        ("pins_y", True),
        ("paste_columns", 1.5),
        ("paste_rows", -1),
        ("pitch_mm", float("nan")),
        ("paste_fraction", 1.1),
        ("paste_fraction", 0),
        ("minimum_copper_gap_mm", -0.1),
        ("minimum_paste_web_mm", float("inf")),
        ("densities", ()),
        ("source_note", ""),
    ],
)
def test_qfn_rejects_invalid_values(description: QfnDescription, field: str, value: Any) -> None:
    with pytest.raises(DescriptionError):
        replace(description, **{field: value})


def test_qfn_rejects_nonfinite_dimension(description: QfnDescription) -> None:
    with pytest.raises(DescriptionError):
        replace(description, body_x=TolerancedSize(float("nan"), 3.1))


def test_qfn_rejects_contacts_outside_body(description: QfnDescription) -> None:
    with pytest.raises(DescriptionError, match="beyond"):
        replace(description, pins_x=8)


def test_qfn_rejects_exposed_contact_overlap(description: QfnDescription) -> None:
    with pytest.raises(DescriptionError, match="exposed pad"):
        replace(description, exposed_x=TolerancedSize(2.0, 2.1))


def test_qfn_rejects_paste_web(description: QfnDescription) -> None:
    with pytest.raises(ValueError, match="paste web"):
        derive_qfn_land(
            replace(description, paste_fraction=0.9), LandProtrusion.NOMINAL, load_table()
        )


def test_qfn_rejects_adjacent_copper_gap(description: QfnDescription) -> None:
    with pytest.raises(ValueError, match="adjacent"):
        derive_qfn_land(replace(description, pitch_mm=0.39), LandProtrusion.NOMINAL, load_table())


def test_qfn_rejects_corner_copper_gap(description: QfnDescription) -> None:
    with pytest.raises(ValueError, match="corner"):
        derive_qfn_land(
            replace(description, pins_x=5, pins_y=5), LandProtrusion.NOMINAL, load_table()
        )


def test_qfn_separates_exposed_and_peripheral_clearances(description: QfnDescription) -> None:
    d = replace(description, pitch_mm=0.4)
    land = derive_qfn_land(d, LandProtrusion.NOMINAL, load_table())
    assert d.pitch_mm - land.x.pad_height_mm == pytest.approx(0.15)
    assert (land.x.g_min_mm - land.exposed_x_mm) / 2 >= 0.2 - 1e-9
    with pytest.raises(ValueError, match="adjacent"):
        derive_qfn_land(replace(d, minimum_pad_gap_mm=0.2), LandProtrusion.NOMINAL, load_table())


def test_qfn_rhb_corner_clearance() -> None:
    path = Path(__file__).parents[1] / "src/eedesignfootprints/descriptions/qfn_packages.yaml"
    d = load_qfn_descriptions(path)["TI_RHB0032E"]
    for density in d.densities:
        land = derive_qfn_land(d, density, load_table())
        corner_extent_mm = (d.pins_x - 1) * d.pitch_mm / 2 + land.x.pad_height_mm / 2
        corner_gap_mm = 2**0.5 * (land.x.g_min_mm / 2 - corner_extent_mm)
        assert 0.15 <= corner_gap_mm < 0.2
        assert (land.x.g_min_mm - land.exposed_x_mm) / 2 >= 0.2 - 1e-9
        with pytest.raises(ValueError, match="corner"):
            derive_qfn_land(replace(d, minimum_pad_gap_mm=0.2), density, load_table())


def test_qfn_loader_rejects_unknown_fields() -> None:
    with pytest.raises(DescriptionError, match="unknown"):
        qfn_from_mapping("QFN", {"lead_pullback_mm": 0.1})


def test_qfn_loader_rejects_wrong_top_level(tmp_path: Path) -> None:
    path = tmp_path / "qfn.yaml"
    path.write_text("packages: {}\nthermal_vias: true\n", encoding="utf-8")
    with pytest.raises(DescriptionError):
        load_qfn_descriptions(path)


def test_qfn_loader_reads_explicit_dimensions(tmp_path: Path) -> None:
    path = tmp_path / "qfn.yaml"
    path.write_text(
        """packages:
  QFN16:
    body_x: {nominal: 3.0, tolerance: 0.1}
    body_y: {minimum: 2.9, maximum: 3.1}
    body_height: {minimum: 0.8, maximum: 1.0}
    lead_length: {minimum: 0.35, maximum: 0.45}
    lead_width: {minimum: 0.2, maximum: 0.3}
    exposed_x: {minimum: 1.4, maximum: 1.6}
    exposed_y: {minimum: 1.4, maximum: 1.6}
    pitch_mm: 0.5
    pins_x: 4
    pins_y: 4
    densities: [nominal, least]
    datasheet: https://example.com/dimensions.pdf
    source_note: Synthetic test dimensions
    paste_fraction: 0.5
    paste_columns: 2
    paste_rows: 2
""",
        encoding="utf-8",
    )
    description = load_qfn_descriptions(path)["QFN16"]
    assert description.body_x.minimum_mm == pytest.approx(2.9)
    assert description.body_y.maximum_mm == pytest.approx(3.1)
    assert description.densities == (LandProtrusion.NOMINAL, LandProtrusion.LEAST)
    maximum_height = path.read_text(encoding="utf-8").replace(
        "{minimum: 0.8, maximum: 1.0}", "{maximum: 1.0}"
    )
    path.write_text(maximum_height, encoding="utf-8")
    envelope = load_qfn_descriptions(path)["QFN16"].body_height
    assert envelope.maximum_mm == 1.0
    assert envelope.minimum_mm == 1.0
    invalid = maximum_height.replace("{minimum: 2.9, maximum: 3.1}", "{maximum: 3.1}")
    path.write_text(invalid, encoding="utf-8")
    with pytest.raises(DescriptionError):
        load_qfn_descriptions(path)
