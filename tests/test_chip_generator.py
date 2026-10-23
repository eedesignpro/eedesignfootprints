"""The chip generator, end to end.

Every geometric assertion is checked against a longhand IPC computation in
`tests/geometry/test_ipc_pads.py`. These tests assert that the generator wires the pieces
together correctly, and that the written file is what KiCad expects.
"""

from __future__ import annotations

import pytest
from eedesigncore import Footprint
from eedesigncore.mod import PcbRect, PcbText

from eedesignfootprints.conventions import (
    GENERATOR_FIELD,
    GENERATOR_SEPARATOR,
    MODEL_DIMENSIONS_FIELD,
    get_field,
)
from eedesignfootprints.descriptions.chip import chip_from_mapping, load_chip_descriptions
from eedesignfootprints.generators.chip import (
    DEFAULT_CATEGORY,
    asset_base_name,
    build_asset,
    generate,
    write_asset,
)
from eedesignfootprints.ipc.rules import LandProtrusion, load_table
from eedesignfootprints.output import DEFAULT_MODEL_DIRNAME, model_pointer

CHIP_0402 = {
    "family": "resistor_chip",
    "ipc_class": "chip_smaller_0603",
    "densities": ["nominal"],
    "code_imperial": "0402",
    "body_length": {"nominal": 1.0, "minimum": 1.0, "maximum": 1.1},
    "body_width": {"nominal": 0.5, "minimum": 0.48, "maximum": 0.6},
    "body_height": {"nominal": 0.35, "minimum": 0.3, "maximum": 0.4},
    "terminal_gap": {"minimum": 0.4, "maximum": 0.7},
    "terminal_band_mm": 0.2,
    "datasheet": "https://example.invalid/ds.pdf",
}

MANDATORY_FIELDS = ("Reference", "Value", "Datasheet", "Description")
"""The four fields KiCad requires on every footprint."""


@pytest.fixture(scope="module")
def table():
    return load_table()


@pytest.fixture(scope="module")
def asset(table, tmp_path_factory):
    """Built once. CadQuery makes this the slowest fixture in the suite."""
    scratch = tmp_path_factory.mktemp("scratch")
    return build_asset(
        chip_from_mapping("SMD_0402", CHIP_0402),
        LandProtrusion.NOMINAL,
        table=table,
        scratch_dir=scratch,
    )


class TestAssetName:
    """The footprint name is the IPC name, with a semantic suffix when one is given."""

    def test_the_name_is_the_ipc_name(self):
        name = asset_base_name(chip_from_mapping("X", CHIP_0402), LandProtrusion.NOMINAL)
        assert name == "RESC1005X35N"

    def test_the_name_carries_no_version_suffix(self):
        """A rerun must write over the same file, so the name never changes between runs."""
        name = asset_base_name(chip_from_mapping("X", CHIP_0402), LandProtrusion.NOMINAL)
        assert "__" not in name

    def test_a_semantic_suffix_follows_the_ipc_name(self):
        described = chip_from_mapping("X", dict(CHIP_0402, semantic_suffix="TRIMMED"))
        name = asset_base_name(described, LandProtrusion.NOMINAL)
        assert name == "RESC1005X35N_TRIMMED"

    def test_density_changes_the_name(self):
        described = chip_from_mapping("X", CHIP_0402)
        names = {asset_base_name(described, d) for d in LandProtrusion}
        assert len(names) == len(LandProtrusion)


class TestBuildAsset:
    def test_the_land_pattern_reaches_the_pads(self, asset):
        """Both pads carry the computed size and sit at plus or minus the centre."""
        positions = sorted(p.position[0] for p in asset.footprint.pads)
        assert positions == pytest.approx(
            [-asset.land.pad_centre_x_mm, asset.land.pad_centre_x_mm]
        )
        for pad in asset.footprint.pads:
            assert pad.size == pytest.approx((asset.land.pad_width_mm, asset.land.pad_height_mm))

    def test_the_courtyard_matches_the_independently_computed_one(self, asset):
        """`eedesignfootprints.courtyard.generate` and `eedesignfootprints.ipc.pads` must agree."""
        crtyd = [d for d in asset.footprint.drawings if d.layer == "F.CrtYd"]
        assert len(crtyd) == 1
        assert isinstance(crtyd[0], PcbRect)
        assert crtyd[0].end == pytest.approx(
            (asset.land.courtyard_half_x_mm, asset.land.courtyard_half_y_mm)
        )

    def test_a_chip_courtyard_is_pad_limited(self, asset):
        assert asset.courtyard_limited_by == "pads"

    def test_the_fabrication_outline_uses_the_nominal_body(self, asset):
        """KLC F5.2: an outline based on the body shape uses the nominal size."""
        fab = [
            d for d in asset.footprint.drawings if d.layer == "F.Fab" and isinstance(d, PcbRect)
        ]
        assert len(fab) == 1
        assert fab[0].end == pytest.approx((1.0 / 2, 0.5 / 2))

    def test_the_model_pointer_follows_the_default_pattern(self, asset):
        assert len(asset.footprint.models) == 1
        assert asset.footprint.models[0].path == model_pointer(asset.name)
        assert (
            asset.footprint.models[0].path == "${EEDESIGNFOOTPRINTS_3DMODEL_DIR}/RESC1005X35N.step"
        )

    def test_the_caller_sets_the_model_path_pattern(self, table, tmp_path):
        built = build_asset(
            chip_from_mapping("SMD_0402", CHIP_0402),
            LandProtrusion.NOMINAL,
            table=table,
            scratch_dir=tmp_path,
            model_path_pattern="${MY_MODELS}/chips/{name}.step",
        )
        assert built.footprint.models[0].path == "${MY_MODELS}/chips/RESC1005X35N.step"

    def test_a_pattern_without_the_name_placeholder_is_refused(self, table, tmp_path):
        with pytest.raises(ValueError, match="does not hold"):
            build_asset(
                chip_from_mapping("SMD_0402", CHIP_0402),
                LandProtrusion.NOMINAL,
                table=table,
                scratch_dir=tmp_path,
                model_path_pattern="${MY_MODELS}/one.step",
            )

    def test_the_model_stem_equals_the_footprint_name(self, asset):
        assert asset.footprint.models[0].path.endswith(f"/{asset.name}.step")
        assert asset.model_filename == f"{asset.name}.step"

    def test_every_mandatory_field_is_present(self, asset):
        names = [p.name for p in asset.footprint.properties]
        for mandatory in MANDATORY_FIELDS:
            assert mandatory in names, mandatory

    def test_the_datasheet_reaches_the_field(self, asset):
        datasheet = next(p for p in asset.footprint.properties if p.name == "Datasheet")
        assert datasheet.value == CHIP_0402["datasheet"]
        assert datasheet.visible is False

    def test_the_reference_clears_the_courtyard(self, asset):
        reference = next(p for p in asset.footprint.properties if p.name == "Reference")
        assert abs(reference.position[1]) > asset.land.courtyard_half_y_mm

    def test_the_fab_reference_scales_with_the_body(self, asset):
        """A 1 mm reference on a 0.5 mm body would not fit."""
        fab_text = next(d for d in asset.footprint.drawings if isinstance(d, PcbText))
        assert fab_text.content == "${REFERENCE}"
        assert fab_text.attributes is not None
        assert fab_text.attributes.font_size[0] < 0.6

    def test_the_generator_field_names_this_package(self, asset):
        value = get_field(asset.footprint, GENERATOR_FIELD)
        assert value is not None
        assert value.startswith("eedesignfootprints:chip" + GENERATOR_SEPARATOR)

    def test_the_extra_fields_are_hidden(self, asset):
        for name in (GENERATOR_FIELD, MODEL_DIMENSIONS_FIELD):
            field = next(p for p in asset.footprint.properties if p.name == name)
            assert field.visible is False, name

    def test_no_library_management_field_is_written(self, asset):
        """The lock, lifecycle, origin and template fields are gone."""
        names = [p.name for p in asset.footprint.properties]
        assert not [n for n in names if n.startswith("_FP.")]

    def test_the_keywords_name_the_family(self, asset):
        assert asset.footprint.keywords == "resistor chip"

    def test_the_footprint_is_marked_surface_mount(self, asset):
        assert asset.footprint.attributes.smd is True

    def test_the_3d_body_is_the_maximum_described_part(self, asset):
        """The model bounds the largest part that ships, not the typical one.

        `MODEL_DIMENSIONS` states the choice and the `Model Dimensions` field carries it
        into the footprint. A neighbour that clears this body clears every part that ships.
        """
        described = chip_from_mapping("X", CHIP_0402)
        assert asset.body.length_mm == pytest.approx(described.body_length.maximum_mm)
        assert asset.body.width_mm == pytest.approx(described.body_width.maximum_mm)
        assert asset.body.height_mm == pytest.approx(described.body_height.maximum_mm)

    def test_the_model_is_larger_than_the_nominal_body(self, asset):
        """Guards the choice. At nominal these would be equal."""
        described = chip_from_mapping("X", CHIP_0402)
        assert asset.body.length_mm > described.body_length.effective_nominal_mm
        assert asset.body.width_mm > described.body_width.effective_nominal_mm

    def test_the_footprint_states_which_dimensions_the_model_used(self, asset):
        assert get_field(asset.footprint, MODEL_DIMENSIONS_FIELD) == "maximum"

    def test_the_fabrication_outline_stays_nominal(self, asset):
        """KLC F5.2 requires the nominal size there. The model and the outline differ."""
        described = chip_from_mapping("X", CHIP_0402)
        fab = [d for d in asset.footprint.drawings if getattr(d, "layer", "") == "F.Fab"]
        assert fab, "no fabrication outline"
        width = abs(fab[0].end[0] - fab[0].start[0])
        assert width == pytest.approx(described.body_length.effective_nominal_mm)
        assert width < asset.body.length_mm

    def test_the_model_envelope_is_the_body(self, asset):
        """Nothing stands proud, so the model silhouette equals the body."""
        assert asset.body.overall_width_mm == pytest.approx(asset.body.width_mm)
        assert asset.body.overall_height_mm == pytest.approx(asset.body.height_mm)


class TestWriteAsset:
    """The write is the `eedesigncore` writer and the model's own STEP export."""

    @staticmethod
    def write(asset, root):
        return write_asset(
            asset, footprint_dir=root / DEFAULT_CATEGORY, model_dir=root / DEFAULT_MODEL_DIRNAME
        )

    def test_it_writes_both_files(self, asset, tmp_path):
        written = self.write(asset, tmp_path)

        assert written.footprint == tmp_path / DEFAULT_CATEGORY / f"{asset.name}.kicad_mod"
        assert written.footprint.exists()
        assert written.model == tmp_path / DEFAULT_MODEL_DIRNAME / f"{asset.name}.step"
        assert written.model.stat().st_size > 0

    def test_it_writes_crlf(self, asset, tmp_path):
        """`Footprint.to_file` writes CRLF for a footprint built in memory."""
        raw = self.write(asset, tmp_path).footprint.read_bytes()

        assert raw.count(b"\r\n") > 0
        assert raw.count(b"\n") == raw.count(b"\r\n"), "no bare line feed"

    def test_the_written_footprint_round_trips(self, asset, tmp_path):
        reloaded = Footprint.from_file(self.write(asset, tmp_path).footprint)

        assert len(reloaded.pads) == 2
        assert reloaded.fp_id == asset.name

    def test_the_written_geometry_matches_the_built_geometry(self, asset, tmp_path):
        """Removing the library manager must not change copper, outline or courtyard."""
        reloaded = Footprint.from_file(self.write(asset, tmp_path).footprint)

        for written, built in zip(reloaded.pads, asset.footprint.pads, strict=True):
            assert written.number == built.number
            assert written.position == pytest.approx(built.position)
            assert written.size == pytest.approx(built.size)
            assert written.roundrect_rratio == pytest.approx(built.roundrect_rratio)
        crtyd = [d for d in reloaded.drawings if d.layer == "F.CrtYd"]
        assert len(crtyd) == 1
        assert isinstance(crtyd[0], PcbRect)
        assert crtyd[0].end == pytest.approx(
            (asset.land.courtyard_half_x_mm, asset.land.courtyard_half_y_mm)
        )
        assert reloaded.models[0].path == model_pointer(asset.name)

    def test_the_file_stem_matches_the_internal_name(self, asset, tmp_path):
        path = self.write(asset, tmp_path).footprint
        reloaded = Footprint.from_file(path)

        assert path.stem == reloaded.fp_id
        assert get_field(reloaded, "Value") == path.stem

    def test_a_second_write_replaces_the_first(self, asset, tmp_path):
        first = self.write(asset, tmp_path)
        second = self.write(asset, tmp_path)

        assert second.footprint == first.footprint
        assert len(list((tmp_path / DEFAULT_CATEGORY).glob("*.kicad_mod"))) == 1
        assert len(list((tmp_path / DEFAULT_MODEL_DIRNAME).glob("*.step"))) == 1


class TestGenerate:
    @staticmethod
    def config():
        from importlib import resources

        return str(
            resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        )

    def test_a_dry_run_writes_nothing(self, tmp_path):
        built = generate(
            self.config(),
            output_dir=tmp_path,
            category=DEFAULT_CATEGORY,
            dry_run=True,
        )
        assert built, "the shipped description names at least one package"
        assert not list(tmp_path.iterdir())

    def test_a_real_run_writes_every_package_at_every_density(self, tmp_path):
        built = generate(
            self.config(),
            output_dir=tmp_path,
            category=DEFAULT_CATEGORY,
            preview=False,
        )
        descriptions = load_chip_descriptions(self.config())
        expected = sum(len(d.densities) for d in descriptions.values())

        assert len(built) == expected
        pretty = tmp_path / DEFAULT_CATEGORY
        assert len(list(pretty.glob("*.kicad_mod"))) == expected
        assert len(list((tmp_path / DEFAULT_MODEL_DIRNAME).glob("*.step"))) == expected

        # Every land protrusion level produces its own IPC name, so no two collide.
        assert len({a.name.split("_")[0] for a in built}) == expected

    def test_the_model_folder_is_the_callers(self, tmp_path):
        models = tmp_path / "elsewhere"
        built = generate(
            self.config(),
            output_dir=tmp_path / "library",
            category=DEFAULT_CATEGORY,
            model_dir=models,
            preview=False,
            only=["SMD_0402"],
        )
        assert sorted(p.stem for p in models.glob("*.step")) == sorted(a.name for a in built)
        assert not (tmp_path / "library" / DEFAULT_MODEL_DIRNAME).exists()

    def test_every_asset_gets_a_distinct_name(self, tmp_path):
        built = generate(
            self.config(),
            output_dir=tmp_path,
            category=DEFAULT_CATEGORY,
            dry_run=True,
        )
        assert len({a.name for a in built}) == len(built)

    def test_a_second_run_adds_no_file(self, tmp_path):
        """The name carries no version, so a rerun replaces each file in place."""
        built = generate(
            self.config(), output_dir=tmp_path, category=DEFAULT_CATEGORY, preview=False
        )
        pretty = tmp_path / DEFAULT_CATEGORY
        models = tmp_path / DEFAULT_MODEL_DIRNAME
        after_first = (
            sorted(p.name for p in pretty.glob("*.kicad_mod")),
            sorted(p.name for p in models.glob("*.step")),
        )

        generate(self.config(), output_dir=tmp_path, category=DEFAULT_CATEGORY, preview=False)
        after_second = (
            sorted(p.name for p in pretty.glob("*.kicad_mod")),
            sorted(p.name for p in models.glob("*.step")),
        )

        assert after_second == after_first, "a rerun duplicated the library"
        assert len(after_first[0]) == len(built)
