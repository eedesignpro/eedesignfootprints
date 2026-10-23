"""Check every catalog entry before expensive model construction."""

from eedesignfootprints.descriptions.qfn import load_qfn_descriptions
from eedesignfootprints.generators.qfn import DEFAULT_CONFIG, asset_base_name
from eedesignfootprints.ipc.qfn import derive_qfn_land
from eedesignfootprints.ipc.rules import load_table


def test_catalog_names_are_unique_and_all_copper_variants_fit():
    descriptions = load_qfn_descriptions(DEFAULT_CONFIG)
    table = load_table()
    names = set()
    for description in descriptions.values():
        for level in description.densities:
            name = asset_base_name(description, level)
            assert name not in names, name
            names.add(name)
            land = derive_qfn_land(description, level, table)
            assert land.x.pad_width_mm > 0
            assert land.y.pad_width_mm > 0
            assert land.paste_width_mm > 0
            assert land.paste_height_mm > 0
