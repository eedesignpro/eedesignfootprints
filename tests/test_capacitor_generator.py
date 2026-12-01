"""Check capacitor source dimensions, physical envelopes, and footprint output."""

from __future__ import annotations

import math
from dataclasses import replace
from itertools import combinations

import pytest

from eedesignfootprints.conventions import GENERATOR_FIELD, HEIGHT_BASIS_FIELD, get_field
from eedesignfootprints.descriptions.chip import (
    DescriptionError,
    load_chip_descriptions,
    resolve_description,
)
from eedesignfootprints.generators.capacitor import main
from eedesignfootprints.generators.chip import asset_base_name, build_asset, generate
from eedesignfootprints.ipc.pads import TolerancedSize
from eedesignfootprints.ipc.rules import load_table
from eedesignfootprints.models import solid as cad
from eedesignfootprints.models.capacitor import build_capacitor_body

DESCRIPTIONS = load_chip_descriptions(resolve_description("chip_capacitors")[0])
CASES = [(d, level) for d in DESCRIPTIONS.values() for level in d.densities]


@pytest.mark.parametrize(
    "key,length_mm,width_mm,termination_mm,height_mm",
    [
        ("IPC_0402", (0.9, 1.1), (0.4, 0.6), (0.1, 0.3), 0.6),
        ("IPC_0504", (1.02, 1.32), (0.77, 1.27), (0.13, 0.38), 1.02),
        ("IPC_0603", (1.45, 1.75), (0.65, 0.95), (0.2, 0.5), 0.85),
        ("IPC_0805", (1.8, 2.2), (1.05, 1.45), (0.25, 0.75), 1.1),
        ("IPC_1206", (3.0, 3.4), (1.4, 1.8), (0.25, 0.75), 1.35),
        ("IPC_1210", (3.0, 3.4), (2.3, 2.7), (0.25, 0.75), 1.35),
        ("IPC_1812", (4.2, 4.8), (3.0, 3.4), (0.25, 0.95), 1.35),
        ("IPC_1825", (4.2, 4.8), (6.0, 6.8), (0.25, 0.95), 1.1),
    ],
)
def test_ipc_sm_782a_figure_2(key, length_mm, width_mm, termination_mm, height_mm):
    """Independent transcription of the source table on PDF page 76."""
    d = DESCRIPTIONS[key]
    assert (d.body_length.minimum_mm, d.body_length.maximum_mm) == length_mm
    assert (d.body_width.minimum_mm, d.body_width.maximum_mm) == width_mm
    assert d.body_height.maximum_mm == height_mm
    assert d.terminal_gap.minimum_mm == pytest.approx(length_mm[0] - 2 * termination_mm[1])
    assert d.terminal_gap.maximum_mm == pytest.approx(length_mm[1] - 2 * termination_mm[0])


def test_catalog_coverage_and_unique_names():
    assert {d.code_imperial for d in DESCRIPTIONS.values()} >= {
        "01005",
        "0201",
        "0402",
        "0603",
        "0805",
        "1206",
        "1210",
        "1808",
        "1812",
        "1825",
        "2220",
        "2225",
        "0505",
        "1111",
        "0709",
    }
    names = [asset_base_name(d, level) for d, level in CASES]
    assert len(names) == len(set(names))
    assert all(name.startswith("CAPC") for name in names)


@pytest.mark.parametrize("description,level", CASES, ids=[asset_base_name(*c) for c in CASES])
def test_all_capacitor_assets(description, level, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "eedesignfootprints.generators.chip.tree_version", lambda: "0.1.0+g123abcd"
    )
    asset = build_asset(description, level, table=load_table(), scratch_dir=tmp_path)
    assert asset.footprint.keywords == "capacitor chip"
    assert get_field(asset.footprint, GENERATOR_FIELD) == (
        "eedesignfootprints:capacitor@0.1.0+g123abcd"
    )
    assert get_field(asset.footprint, HEIGHT_BASIS_FIELD) == "maximum"
    assert asset.land.g_min_mm > 0
    assert asset.land.pad_width_mm > 0
    assert asset.land.pad_height_mm > 0
    body = asset.body.assembly.compound()
    solids = cad.solids(body)
    assert len(solids) == 3
    assert all(cad.is_valid(s) for s in solids)
    for left, right in combinations(solids, 2):
        assert cad.volume(cad.common(left, right)) == pytest.approx(0, abs=1e-9)
    bounds = cad.bounds(body)
    assert (bounds.xlen, bounds.ylen, bounds.zlen) == pytest.approx(
        (
            description.body_length.maximum_mm,
            description.body_width.maximum_mm,
            description.body_height.maximum_mm,
        ),
        abs=1e-7,
    )
    assert bounds.zmin == pytest.approx(0, abs=1e-7)
    saved = asset.body.to_step(tmp_path / "capacitor.step")
    rebuilt = build_capacitor_body(
        body_length_mm=description.body_length.maximum_mm,
        body_width_mm=description.body_width.maximum_mm,
        body_height_mm=description.body_height.maximum_mm,
        terminal_band_mm=description.terminal_band_mm,
    ).to_step(tmp_path / "rebuilt.step")
    assert saved.read_bytes() == rebuilt.read_bytes()
    restored = cad.bounds(cad.read_step(saved)[0])
    assert (restored.xlen, restored.ylen, restored.zlen) == pytest.approx(
        (bounds.xlen, bounds.ylen, bounds.zlen), abs=1e-7
    )


def test_capacitor_name_uses_maximum_height():
    d = DESCRIPTIONS["IPC_0402"]
    changed = replace(d, body_height=TolerancedSize(minimum_mm=0.4, maximum_mm=0.6))
    assert asset_base_name(changed, d.densities[0]) == "CAPC1005X60N"


def test_separate_model_builds_have_identical_step_bytes(tmp_path):
    dimensions = dict(
        body_length_mm=1.1, body_width_mm=0.6, body_height_mm=0.6, terminal_band_mm=0.2
    )
    first = build_capacitor_body(**dimensions).to_step(tmp_path / "first.step").read_bytes()
    second = build_capacitor_body(**dimensions).to_step(tmp_path / "second.step").read_bytes()
    assert first == second
    assert b"1970-01-01T00:00:00" in first
    assert b"COLOUR_RGB" in first


@pytest.mark.parametrize("description", DESCRIPTIONS.values(), ids=DESCRIPTIONS.keys())
def test_recessed_ceramic_and_constant_end_cross_sections(description):
    """Check the visible recess, seating, and untapered rounded cross sections."""
    length_mm = description.body_length.maximum_mm
    width_mm = description.body_width.maximum_mm
    height_mm = description.body_height.maximum_mm
    band_mm = description.terminal_band_mm
    radius_mm = band_mm / 10
    body = build_capacitor_body(
        body_length_mm=length_mm,
        body_width_mm=width_mm,
        body_height_mm=height_mm,
        terminal_band_mm=band_mm,
    )
    solids = sorted(cad.solids(body.assembly.compound()), key=lambda solid: cad.center(solid)[0])
    assert len(solids) == 3
    center = cad.bounds(solids[1])
    assert (center.xlen, center.ylen, center.zlen, center.zmin) == pytest.approx(
        (length_mm - 2 * band_mm, width_mm - 2 * radius_mm, height_mm - 2 * radius_mm, radius_mm),
        abs=1e-7,
    )
    for index, solid in enumerate(solids):
        assert cad.is_valid(solid)
        bounds = cad.bounds(solid)
        # A constant rounded rectangle removes four square-minus-quarter-circle corners.
        expected_volume_mm3 = bounds.xlen * (
            bounds.ylen * bounds.zlen - (4 - math.pi) * radius_mm**2
        )
        assert cad.volume(solid) == pytest.approx(expected_volume_mm3, rel=1e-7)
        if index != 1:
            assert (bounds.xlen, bounds.ylen, bounds.zlen, bounds.zmin) == pytest.approx(
                (band_mm, width_mm, height_mm, 0), abs=1e-7
            )
    for left, right in combinations(solids, 2):
        assert cad.volume(cad.common(left, right)) == pytest.approx(0, abs=1e-9)


def test_termination_recess_must_fit_the_body():
    with pytest.raises(ValueError, match="no room"):
        build_capacitor_body(
            body_length_mm=2,
            body_width_mm=0.1,
            body_height_mm=0.1,
            terminal_band_mm=0.5,
        )


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -0.1, 0.0])
def test_invalid_body_height_is_refused(bad):
    with pytest.raises(ValueError):
        replace(DESCRIPTIONS["IPC_0402"], body_height=TolerancedSize(bad, bad))


def test_capacitor_command_refuses_resistors_before_writing(tmp_path):
    with pytest.raises(DescriptionError, match="requires capacitor_chip"):
        main(["--output-dir", str(tmp_path), "--config", "chip_resistors", "--no-preview"])
    assert not list(tmp_path.iterdir())


def test_duplicate_names_are_refused_before_writing(tmp_path, monkeypatch):
    d = DESCRIPTIONS["IPC_0402"]
    monkeypatch.setattr(
        "eedesignfootprints.generators.chip.load_chip_descriptions", lambda _: {"a": d, "b": d}
    )
    with pytest.raises(DescriptionError, match="duplicate footprint names"):
        generate("unused", output_dir=tmp_path, category="Capacitors.pretty", preview=False)
    assert not list(tmp_path.iterdir())
