"""The preview render and the HTML gallery.

The render tests use a stub `kicad-cli` rather than the real one, so the suite does not
depend on a KiCad install. One test drives the real binary and skips when it is absent.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path
from typing import Any

import pytest
from eedesigncore import Footprint
from eedesigncore.common.models import Property

from eedesignfootprints.preview import (
    DEFAULT_HIDDEN_FIELDS,
    DEFAULT_LAYERS,
    GalleryEntry,
    KicadCliNotFound,
    build_gallery,
    find_kicad_cli,
    render_library,
    stage_without_fields,
)


def stub_cli(tmp_path: Path, *, stems: list[str], returncode: int = 0) -> Path:
    """A fake `kicad-cli` that writes one SVG per named stem into its `-o` directory."""
    script = tmp_path / "stub_cli.py"
    script.write_text(
        "import sys, pathlib\n"
        "args = sys.argv[1:]\n"
        "out = pathlib.Path(args[args.index('-o') + 1])\n"
        f"for stem in {stems!r}:\n"
        "    (out / (stem + '.svg')).write_text('<svg/>', encoding='utf-8')\n"
        f"sys.exit({returncode})\n",
        encoding="utf-8",
    )
    launcher = tmp_path / ("stub_cli.cmd" if os.name == "nt" else "stub_cli.sh")
    if os.name == "nt":
        launcher.write_text(f'@echo off\n"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        launcher.write_text(f'#!/bin/sh\n"{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC)
    return launcher


def categories_in(html_path: Path) -> list[Any]:
    """Pull the embedded CATEGORIES array back out of the page."""
    match = re.search(
        r"const CATEGORIES = (\[.*?\]);", html_path.read_text(encoding="utf-8"), re.S
    )
    assert match is not None, "the page embeds no CATEGORIES array"
    # JSON out of a page is genuinely dynamic. A precise type here buys nothing.
    parsed: list[Any] = json.loads(match.group(1))
    return parsed


def pretty_dir(tmp_path: Path, stems: list[str]) -> Path:
    """A real `.pretty` holding one valid footprint per stem."""
    library = tmp_path / "Test.pretty"
    library.mkdir()
    for stem in stems:
        footprint = Footprint(fp_id=stem)
        footprint.properties.append(Property(name="Reference", value="REF**"))
        footprint.properties.append(Property(name="Value", value=stem))
        footprint.to_file(library / f"{stem}.kicad_mod")
    return library


CATEGORY = "Resistor_SMD.pretty"
"""Where a chip resistor lands, relative to the output folder."""


NETWORK_REFERENCE = re.compile(r"""(?:src|href)\s*=\s*["']https?://[^"']*""")
"""An attribute that would make the page fetch something off the machine."""


class TestRenderLibrary:
    def test_it_creates_the_output_directory(self, tmp_path):
        """`kicad-cli` does not create it and still exits zero. This module must."""
        library = pretty_dir(tmp_path, ["A"])
        out = tmp_path / "does" / "not" / "exist"
        result = render_library(library, out, kicad_cli=stub_cli(tmp_path, stems=["A"]))
        assert out.is_dir()
        assert result.ok

    def test_it_finds_one_svg_per_footprint(self, tmp_path):
        library = pretty_dir(tmp_path, ["A", "B"])
        result = render_library(
            library, tmp_path / "svg", kicad_cli=stub_cli(tmp_path, stems=["A", "B"])
        )
        assert [p.stem for p in result.svg_paths] == ["A", "B"]
        assert result.missing == []

    def test_a_footprint_with_no_svg_is_reported_not_raised(self, tmp_path):
        """One bad footprint must not hide the rest of the gallery."""
        library = pretty_dir(tmp_path, ["A", "B"])
        result = render_library(
            library, tmp_path / "svg", kicad_cli=stub_cli(tmp_path, stems=["A"])
        )
        assert [p.stem for p in result.svg_paths] == ["A"]
        assert result.missing == ["B"]
        assert not result.ok

    def test_a_stale_svg_is_cleared_first(self, tmp_path):
        """A renamed footprint would otherwise leave a render of something that is gone."""
        library = pretty_dir(tmp_path, ["A"])
        out = tmp_path / "svg"
        out.mkdir()
        stale = out / "GONE.svg"
        stale.write_text("<svg/>", encoding="utf-8")

        render_library(library, out, kicad_cli=stub_cli(tmp_path, stems=["A"]))
        assert not stale.exists()
        assert (out / "A.svg").exists()

    def test_a_non_zero_exit_becomes_an_error(self, tmp_path):
        library = pretty_dir(tmp_path, ["A"])
        result = render_library(
            library,
            tmp_path / "svg",
            kicad_cli=stub_cli(tmp_path, stems=[], returncode=3),
        )
        assert result.error is not None
        assert not result.ok

    def test_a_binary_that_will_not_run_is_reported_not_raised(self, tmp_path):
        """A preview is a review aid. A missing binary must not abort a generator run."""
        library = pretty_dir(tmp_path, ["A"])
        result = render_library(library, tmp_path / "svg", kicad_cli=tmp_path / "absent.exe")
        assert result.error is not None
        assert "did not run" in result.error
        assert not result.ok

    def test_it_hides_the_reference_and_value_before_rendering(self, tmp_path):
        """1 mm text on a 2 mm part sets the frame and the land pattern disappears.

        Measured 2026-08-31 on a 1005 chip: 31.3 mm wide with the text, 1.9 mm without.
        """
        library = tmp_path / "Test.pretty"
        library.mkdir()
        fp = Footprint(fp_id="A")
        fp.properties.append(Property(name="Reference", value="REF**", visible=True))
        fp.properties.append(Property(name="Value", value="A", visible=True))
        fp.properties.append(Property(name="Datasheet", value="", visible=True))
        fp.to_file(library / "A.kicad_mod")

        staged = stage_without_fields(library, tmp_path / "scratch", DEFAULT_HIDDEN_FIELDS)
        rendered = Footprint.from_file(staged / "A.kicad_mod")
        visible = {p.name: p.visible for p in rendered.properties}

        assert visible["Reference"] is False
        assert visible["Value"] is False
        assert visible["Datasheet"] is True, "only the named fields are touched"

    def test_staging_leaves_the_library_untouched(self, tmp_path):
        """A preview must never modify an asset. It renders a copy."""
        library = tmp_path / "Test.pretty"
        library.mkdir()
        fp = Footprint(fp_id="A")
        fp.properties.append(Property(name="Reference", value="REF**", visible=True))
        source = library / "A.kicad_mod"
        fp.to_file(source)
        before = source.read_bytes()

        stage_without_fields(library, tmp_path / "scratch", DEFAULT_HIDDEN_FIELDS)
        assert source.read_bytes() == before

    def test_hiding_can_be_turned_off(self, tmp_path):
        """A caller that wants the footprint exactly as it sits on disk can have it."""
        library = pretty_dir(tmp_path, ["A"])
        result = render_library(
            library,
            tmp_path / "svg",
            hidden_fields=(),
            kicad_cli=stub_cli(tmp_path, stems=["A"]),
        )
        assert result.ok

    def test_the_default_hidden_fields_are_the_two_that_set_the_frame(self):
        assert set(DEFAULT_HIDDEN_FIELDS) == {"Reference", "Value"}

    def test_the_default_layers_cover_what_a_generator_draws(self):
        for layer in ("F.Cu", "F.Mask", "F.Paste", "F.SilkS", "F.Fab", "F.CrtYd"):
            assert layer in DEFAULT_LAYERS


class TestFindKicadCli:
    def test_it_returns_a_path_or_names_the_place_it_looked(self):
        try:
            found = find_kicad_cli()
        except KicadCliNotFound as exc:
            assert "kicad-cli" in str(exc)
        else:
            assert found.exists()


@pytest.mark.skipif(
    shutil.which("kicad-cli") is None
    and not Path(r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe").is_file(),
    reason="kicad-cli is not installed",
)
class TestAgainstRealKicadCli:
    def test_a_generated_footprint_renders(self, tmp_path):
        """The whole point. KiCad must accept what the generator wrote."""
        from importlib import resources

        from eedesignfootprints.generators.chip import generate

        config = resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        generate(str(config), output_dir=tmp_path, category=CATEGORY, preview=False)
        pretty = tmp_path / CATEGORY
        result = render_library(pretty, tmp_path / "svg")
        assert result.ok, result.error
        written = list(pretty.glob("*.kicad_mod"))
        assert len(result.svg_paths) == len(written)
        for svg in result.svg_paths:
            assert svg.read_text(encoding="utf-8").lstrip().startswith("<?xml")


class TestBuildGallery:
    def test_it_writes_a_self_contained_page(self, tmp_path):
        out = build_gallery(
            [GalleryEntry(name="A", category="resistor_chip")], tmp_path / "g.html"
        )
        html = out.read_text(encoding="utf-8")
        assert html.startswith("<!DOCTYPE html>")
        assert "<script>" in html

        # The page must fetch nothing. The check is on a reference that would cause a
        # request, not on the literal text `http://`: the vendored three.js bundle carries
        # the XHTML namespace URI, and a namespace is an identifier, not an address.
        fetching = re.findall(NETWORK_REFERENCE, html)
        assert not fetching, f"a gallery must open from file:// with no network: {fetching}"
        assert "cdn." not in html, "a gallery must carry its own dependencies"

    def test_it_carries_the_viewer_and_its_controls(self, tmp_path: Path) -> None:
        """The 3D panel is inert without the bundle, the view strip, and the switches."""
        out = build_gallery([GalleryEntry(name="A", category="c")], tmp_path / "g.html")
        html = out.read_text(encoding="utf-8")

        assert "globalThis.EEDESIGNFOOTPRINTS3D" in html, "the three.js bundle must be inlined"
        for token in ("function mount3d", "function frameView", "function setView"):
            assert token in html, token
        assert "data-view=" in html, "each view needs an attribute the binder can find"
        listed = re.search(r"const VIEWS = \[(.*?)\]", html, re.S)
        assert listed is not None
        assert set(re.findall(r'"(\w+)"', listed.group(1))) == {
            "iso",
            "top",
            "bottom",
            "front",
            "back",
            "left",
            "right",
        }

    def test_the_projection_defaults_to_orthographic(self, tmp_path: Path) -> None:
        """A land pattern is measured. Parallel edges must stay parallel."""
        out = build_gallery([GalleryEntry(name="A", category="c")], tmp_path / "g.html")
        html = out.read_text(encoding="utf-8")
        assert 'VIEW_STATE = { view: "iso", orthographic: true }' in html

    def test_svg_paths_are_relative_to_the_page(self, tmp_path):
        """The tree must keep working if it moves as a unit."""
        svg = tmp_path / "svg" / "A.svg"
        svg.parent.mkdir()
        svg.write_text("<svg/>", encoding="utf-8")

        out = build_gallery(
            [GalleryEntry(name="A", category="c", svg_path=svg)], tmp_path / "g.html"
        )
        data = categories_in(out)
        assert data[0]["items"][0]["svg_path"] == "svg/A.svg"

    def test_entries_group_by_category(self, tmp_path):
        out = build_gallery(
            [
                GalleryEntry(name="A", category="resistor_chip"),
                GalleryEntry(name="B", category="capacitor_chip"),
                GalleryEntry(name="C", category="resistor_chip"),
            ],
            tmp_path / "g.html",
        )
        data = categories_in(out)
        by_name = {c["name"]: len(c["items"]) for c in data}
        assert by_name == {"resistor_chip": 2, "capacitor_chip": 1}

    def test_facts_and_findings_reach_the_page(self, tmp_path):
        out = build_gallery(
            [
                GalleryEntry(
                    name="A",
                    category="c",
                    facts={"courtyard": {"extent": "+/- 0.930 x +/- 0.470 mm"}},
                    findings=["a check finding"],
                    model_name="A.step",
                )
            ],
            tmp_path / "g.html",
        )
        html = out.read_text(encoding="utf-8")
        assert "0.930" in html
        assert "courtyard" in html, "the section heading reaches the page"
        assert "a check finding" in html
        assert "A.step" in html

    def test_the_millimetre_size_reaches_the_page_for_the_ruler(self, tmp_path):
        """The ruler reads in real millimetres, so the page needs the true extent."""
        out = build_gallery(
            [GalleryEntry(name="A", category="c", width_mm=1.905, height_mm=0.9652)],
            tmp_path / "g.html",
        )
        item = categories_in(out)[0]["items"][0]
        assert item["width_mm"] == pytest.approx(1.905)
        assert item["height_mm"] == pytest.approx(0.9652)

    def test_an_export_error_is_visible_rather_than_absent(self, tmp_path):
        out = build_gallery(
            [GalleryEntry(name="A", category="c", error="it exploded")], tmp_path / "g.html"
        )
        assert "it exploded" in out.read_text(encoding="utf-8")

    def test_the_stamp_reaches_the_page(self, tmp_path):
        out = build_gallery(
            [GalleryEntry(name="A", category="c")], tmp_path / "g.html", stamp="AT-SOME-TIME"
        )
        assert "AT-SOME-TIME" in out.read_text(encoding="utf-8")

    def test_it_creates_the_parent_directory(self, tmp_path):
        out = build_gallery([GalleryEntry(name="A", category="c")], tmp_path / "deep" / "g.html")
        assert out.is_file()


class TestGeneratorWiring:
    def test_a_run_builds_the_gallery_by_default(self, tmp_path):
        from importlib import resources

        from eedesignfootprints.generators.chip import generate

        config = resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        preview = tmp_path / "preview"
        generate(
            str(config),
            output_dir=tmp_path,
            category=CATEGORY,
            preview_dir=preview,
            stamp="test",
        )
        assert (preview / "gallery.html").is_file()

    def test_no_preview_skips_it(self, tmp_path):
        from importlib import resources

        from eedesignfootprints.generators.chip import generate

        config = resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        preview = tmp_path / "preview"
        generate(
            str(config),
            output_dir=tmp_path,
            category=CATEGORY,
            preview=False,
            preview_dir=preview,
        )
        assert not preview.exists()

    def test_a_dry_run_builds_no_gallery(self, tmp_path):
        from importlib import resources

        from eedesignfootprints.generators.chip import generate

        config = resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        preview = tmp_path / "preview"
        generate(
            str(config),
            output_dir=tmp_path,
            category=CATEGORY,
            dry_run=True,
            preview_dir=preview,
        )
        assert not preview.exists()

    def test_the_preview_directory_may_not_be_the_library(self, tmp_path):
        """A preview never goes into the footprint folder."""
        from importlib import resources

        from eedesignfootprints.generators.chip import generate

        config = resources.files("eedesignfootprints.descriptions").joinpath("chip_resistors.yaml")
        library = tmp_path / CATEGORY
        with pytest.raises(ValueError, match="is the footprint directory"):
            generate(
                str(config),
                output_dir=tmp_path,
                category=CATEGORY,
                preview_dir=library,
            )
