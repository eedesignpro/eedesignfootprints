"""Check inductor dimensions, parametric response, solids, and saved assets."""

from dataclasses import replace
from itertools import combinations

import pytest
import yaml

from eedesignfootprints.conventions import GENERATOR_FIELD, HEIGHT_BASIS_FIELD, get_field
from eedesignfootprints.descriptions.chip import (
    DescriptionError,
    chip_from_mapping,
    load_chip_descriptions,
    resolve_description,
)
from eedesignfootprints.generators.chip import asset_base_name, build_asset
from eedesignfootprints.generators.inductor import main
from eedesignfootprints.ipc.pads import TolerancedSize
from eedesignfootprints.ipc.rules import load_table
from eedesignfootprints.models import solid as cad
from eedesignfootprints.models.inductor import build_inductor_body

DESCRIPTION_PATH = resolve_description("chip_inductors")[0]
DESCRIPTIONS = load_chip_descriptions(DESCRIPTION_PATH)
CASES = [(d, level) for d in DESCRIPTIONS.values() for level in d.densities]


@pytest.mark.parametrize(
    "key,length_mm,width_mm,height_mm,band_mm",
    [
        ("WE_MK_0201", (0.57, 0.63), (0.27, 0.33), (0.27, 0.33), (0.10, 0.20)),
        ("WE_MK_0402", (0.90, 1.10), (0.45, 0.55), (0.45, 0.55), (0.10, 0.30)),
        ("WE_MI_0603", (1.40, 1.80), (0.60, 1.00), (0.60, 1.00), (0.10, 0.50)),
        ("WE_MI_0805", (1.80, 2.20), (1.05, 1.45), (0.70, 1.10), (0.20, 0.80)),
        ("WE_MI_1206", (3.00, 3.40), (1.40, 1.80), (0.90, 1.30), (0.20, 0.80)),
    ],
)
def test_manufacturer_dimension_drawings(key, length_mm, width_mm, height_mm, band_mm):
    """Independent bounds transcribed from each cited manufacturer's first page."""
    d = DESCRIPTIONS[key]
    for dimension, limits in zip(
        (d.body_length, d.body_width, d.body_height), (length_mm, width_mm, height_mm), strict=True
    ):
        assert (dimension.minimum_mm, dimension.maximum_mm) == pytest.approx(limits)
    assert d.terminal_band_mm == pytest.approx(sum(band_mm) / 2)
    assert d.terminal_gap.minimum_mm == pytest.approx(length_mm[0] - 2 * band_mm[1])
    assert d.terminal_gap.maximum_mm == pytest.approx(length_mm[1] - 2 * band_mm[0])


def test_auto_band_follows_changed_terminal_dimensions():
    raw = yaml.safe_load(DESCRIPTION_PATH.read_text())["WE_MI_1206"]
    raw["terminal_length"] = {"nominal": 0.6, "tolerance": 0.1}
    d = chip_from_mapping("changed", raw)
    assert d.terminal_band_mm == pytest.approx(0.6)
    assert d.terminal_gap.minimum_mm == pytest.approx(1.6)


@pytest.mark.parametrize("description,level", CASES, ids=[asset_base_name(*c) for c in CASES])
def test_inductor_asset_geometry_and_step(description, level, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "eedesignfootprints.generators.chip.tree_version", lambda: "0.1.0+g123abcd"
    )
    asset = build_asset(description, level, table=load_table(), scratch_dir=tmp_path)
    fp = asset.footprint
    assert fp.keywords == "inductor chip"
    assert get_field(fp, GENERATOR_FIELD) == "eedesignfootprints:inductor@0.1.0+g123abcd"
    assert get_field(fp, HEIGHT_BASIS_FIELD) == "maximum"
    assert asset.name.startswith("INDC")
    assert asset.land.g_min_mm > 0
    assert len(fp.pads) == 2
    body = asset.body.assembly.compound()
    solids = sorted(cad.solids(body), key=lambda s: cad.center(s)[0])
    assert len(solids) == 3 and all(cad.is_valid(s) for s in solids)
    for left, right in combinations(solids, 2):
        assert cad.volume(cad.common(left, right)) == pytest.approx(0, abs=1e-9)
    bounds = cad.bounds(body)
    expected_mm = (
        description.body_length.maximum_mm,
        description.body_width.maximum_mm,
        description.body_height.maximum_mm,
    )
    assert (bounds.xlen, bounds.ylen, bounds.zlen) == pytest.approx(expected_mm, abs=1e-7)
    assert bounds.zmin == pytest.approx(0, abs=1e-7)
    core = cad.bounds(solids[1])
    recess_mm = description.terminal_band_mm / 10
    assert core.zmin == pytest.approx(recess_mm, abs=1e-7)
    assert core.ylen == pytest.approx(expected_mm[1] - 2 * recess_mm, abs=1e-7)
    first = asset.body.to_step(tmp_path / "first.step")
    second = build_inductor_body(
        body_length_mm=expected_mm[0],
        body_width_mm=expected_mm[1],
        body_height_mm=expected_mm[2],
        terminal_band_mm=description.terminal_band_mm,
    ).to_step(tmp_path / "second.step")
    assert first.read_bytes() == second.read_bytes()
    saved_bounds = cad.bounds(cad.read_step(first)[0])
    assert (saved_bounds.xlen, saved_bounds.ylen, saved_bounds.zlen) == pytest.approx(
        expected_mm, abs=1e-7
    )


def test_height_changes_the_name_and_clearance():
    d = DESCRIPTIONS["WE_MI_1206"]
    changed = replace(d, body_height=TolerancedSize.from_tolerance(1.3, 0.2))
    assert asset_base_name(changed, d.densities[0]) == "INDC3216X150N"


@pytest.mark.parametrize("family", ["chip_capacitors", "chip_resistors"])
def test_command_refuses_other_families_before_writing(family, tmp_path):
    with pytest.raises(DescriptionError, match="requires inductor_chip"):
        main(["--output-dir", str(tmp_path), "--config", family, "--no-preview"])
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0, 0.0])
def test_invalid_inductor_dimension_is_refused(bad):
    with pytest.raises(ValueError):
        build_inductor_body(
            body_length_mm=bad, body_width_mm=1, body_height_mm=1, terminal_band_mm=0.2
        )
