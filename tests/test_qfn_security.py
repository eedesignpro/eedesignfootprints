"""Check QFN description rejection and safe review-page text without building CAD."""

from dataclasses import replace
from pathlib import Path

import pytest

from eedesignfootprints.descriptions.chip import DescriptionError
from eedesignfootprints.descriptions.qfn import load_qfn_descriptions
from eedesignfootprints.generators.qfn import asset_base_name
from eedesignfootprints.ipc.rules import LandProtrusion
from eedesignfootprints.preview.gallery import GalleryEntry, build_gallery

CONFIG = Path(__file__).parents[1] / "src/eedesignfootprints/descriptions/qfn_packages.yaml"


def test_qfn_names_distinguish_contact_distribution() -> None:
    description = load_qfn_descriptions(CONFIG)["TI_RHB0032E"]
    variants = [
        description,
        replace(description, pins_x=7, pins_y=9),
        replace(description, pins_x=9, pins_y=7),
    ]
    names = [asset_base_name(d, LandProtrusion.NOMINAL) for d in variants]
    assert len(set(names)) == len(variants)
    assert all(d.peripheral_count == 32 for d in variants)


def test_qfn_drawing_variants_keep_separate_asset_names() -> None:
    description = load_qfn_descriptions(CONFIG)["TI_RHB0032E"]
    first = replace(description, variant="JEDEC-VHHD-1")
    second = replace(description, variant="JEDEC-VHHD-2")
    assert asset_base_name(first, LandProtrusion.NOMINAL) != asset_base_name(
        second, LandProtrusion.NOMINAL
    )
    assert asset_base_name(first, LandProtrusion.NOMINAL).endswith("-JEDEC-VHHD-1")


@pytest.mark.parametrize("variant", ["../outside", "A__B", "lowercase", "A B", None])
def test_qfn_rejects_unsafe_drawing_variant(variant: str | None) -> None:
    description = load_qfn_descriptions(CONFIG)["TI_RHB0032E"]
    with pytest.raises(DescriptionError, match="variant"):
        replace(description, variant=variant)  # type: ignore[arg-type]


def test_qfn_gallery_escapes_description_and_page_text(tmp_path: Path) -> None:
    injection = '</script><script id="untrusted-package-text">alert(1)</script>'
    entry = GalleryEntry(name="QFN", category=injection, facts={"source": {"note": injection}})
    output = build_gallery(
        [entry], tmp_path / "gallery.html", title=injection, stamp=injection
    ).read_text(encoding="utf-8")
    assert injection not in output
    assert '<script id="untrusted-package-text">' not in output
    assert "\\u003c/script\\u003e" in output
    assert "&lt;/script&gt;" in output


@pytest.mark.parametrize(
    "document",
    [
        "packages: {}\npackages: {}\n",
        "packages:\n  QFN: {}\n  QFN: {}\n",
        "packages:\n  QFN:\n    body_x: {minimum: 3, minimum: 4, maximum: 5}\n",
    ],
)
def test_qfn_rejects_duplicate_yaml_keys(tmp_path: Path, document: str) -> None:
    path = tmp_path / "qfn.yaml"
    path.write_text(document, encoding="utf-8")
    with pytest.raises(DescriptionError, match="repeats"):
        load_qfn_descriptions(path)


@pytest.mark.parametrize("document", ["packages: [", "!!python/object:builtins.object {}"])
def test_qfn_wraps_invalid_or_unsafe_yaml(tmp_path: Path, document: str) -> None:
    path = tmp_path / "qfn.yaml"
    path.write_text(document, encoding="utf-8")
    with pytest.raises(DescriptionError, match="Cannot read QFN YAML"):
        load_qfn_descriptions(path)
