"""Keep ferrite beads separate from multilayer inductors."""

from dataclasses import replace

import pytest

from eedesignfootprints.conventions import GENERATOR_FIELD, HEIGHT_BASIS_FIELD, get_field
from eedesignfootprints.descriptions.chip import (
    DescriptionError,
    load_chip_descriptions,
    resolve_description,
)
from eedesignfootprints.generators.chip import asset_base_name, build_asset
from eedesignfootprints.generators.ferrite_bead import main
from eedesignfootprints.ipc.rules import load_table
from eedesignfootprints.models import solid as cad

DESCRIPTIONS = load_chip_descriptions(resolve_description("chip_ferrite_beads")[0])


@pytest.mark.parametrize("description", DESCRIPTIONS.values())
def test_separate_family_identity_and_valid_asset(description, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "eedesignfootprints.generators.chip.tree_version", lambda: "0.1.0+g123abcd"
    )
    for level in description.densities:
        asset = build_asset(description, level, table=load_table(), scratch_dir=tmp_path)
        assert asset.name.startswith("BEADC")
        assert asset_base_name(replace(description, family="inductor_chip"), level).startswith(
            "INDC"
        )
        assert "Ferrite Bead" in description.description_text
        assert asset.footprint.keywords is not None
        assert "ferrite bead" in asset.footprint.keywords
        assert get_field(asset.footprint, GENERATOR_FIELD) == (
            "eedesignfootprints:ferrite_bead@0.1.0+g123abcd"
        )
        assert get_field(asset.footprint, HEIGHT_BASIS_FIELD) == "maximum"
        body = asset.body.assembly.compound()
        assert all(cad.is_valid(s) for s in cad.solids(body))
        bounds = cad.bounds(body)
        assert (bounds.xlen, bounds.ylen, bounds.zlen) == pytest.approx(
            (
                description.body_length.maximum_mm,
                description.body_width.maximum_mm,
                description.body_height.maximum_mm,
            )
        )


def test_ferrite_command_refuses_inductor_descriptions(tmp_path):
    with pytest.raises(DescriptionError, match="requires ferrite_bead_chip"):
        main(["--output-dir", str(tmp_path), "--config", "chip_inductors", "--no-preview"])
    assert not list(tmp_path.iterdir())
