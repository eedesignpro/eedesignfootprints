"""Generate a parametric fiducial footprint, from a size table. No 3D model.

RERUN THIS GENERATOR
--------------------
Every entry in the size table is generated::

    .venv\\Scripts\\python.exe -m eedesignfootprints.generators.fiducial \\
        --output-dir "path/to/library"

The footprints go into ``<output-dir>/<category>``, and the category defaults to the
fiducial `.pretty`. A fiducial gets no 3D model: it is bare copper, not a purchased part,
and the official KiCad library ships no 3D model for one either.

Add ``--dry-run`` to report what a run would do and write nothing.

A real run renders every footprint it wrote and builds an HTML gallery, under
``.preview/`` by default. Pass ``--no-preview`` to skip it, or ``--preview-dir`` to write
it somewhere else. The preview folder must not be the footprint folder.

WHAT THIS MODULE DECIDES, AND WHAT IT DOES NOT

Every dimension comes from `eedesignfootprints.descriptions.fiducial`, a flat size table with no
tolerancing (there is no datasheet to tolerance against). This module derives the mask
opening, the clearance, and the fabrication and courtyard geometry from two numbers, and
composes the footprint name.

**The courtyard is a plain circle at the mask opening diameter, drawn directly and not
through `eedesignfootprints.courtyard`.** ADR-006 gives that engine every polygon *derivation*: an
offset computed from a body silhouette. A fiducial courtyard is not derived, it is stated
directly as the mask opening with no offset, so there is no derivation for that engine to
own. Operator instruction, 2026-09-10. This departs from the official KiCad convention,
which adds 0.5 mm.

**The pad clearance is the keepout.** `clearance` on the pad is measured from the copper
edge and pushes every other copper feature away by that distance. This does the same job
the provisional (Altium-converted) footprints did with a separate `F.Cu` keepout zone,
using the mechanism the official KiCad footprints already use instead. Operator
instruction, 2026-09-10.

A magic number in this file is a defect. `CLAUDE.md`, Architecture Principles.
"""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from eedesigncore import Footprint
from eedesigncore.common.models import Property, Stroke, TextAttributes
from eedesigncore.mod import Pad, PadShape, PadType, PcbCircle, PcbText

from eedesignfootprints.conventions import GENERATOR_FIELD, generator_stamp, set_hidden_field
from eedesignfootprints.courtyard.generate import DEFAULT_COURTYARD_LAYER
from eedesignfootprints.descriptions.fiducial import (
    DescriptionError,
    FiducialDescription,
    default_description_path,
    load_fiducial_descriptions,
)
from eedesignfootprints.geometry.text import WIDEST_UPPERCASE_ADVANCE, fit_text_height_mm
from eedesignfootprints.ipc.nomenclature import compose_base
from eedesignfootprints.output import FOOTPRINT_EXTENSION, write_footprint
from eedesignfootprints.preview import (
    GalleryEntry,
    KicadCliNotFound,
    SvgExtent,
    build_gallery,
    render_library,
)
from eedesignfootprints.version import tree_version

TOOL = "eedesignfootprints"
GENERATOR_NAME = "fiducial"

DEFAULT_PREVIEW_DIRNAME = ".preview"
"""Preview output lands here. Never the footprint folder."""

DEFAULT_CATEGORY = "Fiducial.pretty"
"""The `.pretty` directory a fiducial lands in, relative to the output folder."""

COPPER_LAYERS = ["F.Cu", "F.Mask"]
"""No `F.Paste`. A fiducial gets no solder, and the official KiCad set omits the layer
entirely rather than opening a zero-area aperture. Operator instruction, 2026-09-10."""

FAB_LAYER = "F.Fab"
SILK_LAYER = "F.SilkS"
COURTYARD_LAYER = DEFAULT_COURTYARD_LAYER

FAB_LINE_WIDTH_MM = 0.10
"""KLC F5.2: a fabrication outline uses 0.10 to 0.15 mm, and recommends 0.10."""
COURTYARD_LINE_WIDTH_MM = 0.05
TEXT_SIZE_MM = 1.0
TEXT_THICKNESS_MM = 0.15
TEXT_GAP_MM = 0.2
FAB_REFERENCE_CHARACTERS = 6
"""`FID###`, the widest reference a fiducial designator takes. Operator instruction,
2026-09-10."""

PAD_CLEARANCE_OUTSET_MM = 0.10
"""Added to the mask margin to get the pad clearance, which is also the keepout distance
from the copper edge. Matches the official KiCad generator's own data file
(`kicad-footprint-generator/data/fiducial/fiducial_sizes.yaml`, `pad_clearance_outset: 0.1`),
confirmed against every official Fiducial.pretty footprint on 2026-09-10."""


@dataclass(frozen=True)
class GeneratedFiducial:
    """One fiducial footprint, built but not yet written. No 3D model."""

    name: str
    footprint: Footprint
    description: FiducialDescription

    @property
    def footprint_filename(self) -> str:
        return f"{self.name}{FOOTPRINT_EXTENSION}"


def asset_base_name(description: FiducialDescription) -> str:
    """Compose the footprint name. It is the description key, with no version number."""
    composed = compose_base(ipc_base=description.key)
    return composed.base


def _format_mm(value_mm: float) -> str:
    """Format a millimeter value for the description sentence. This is a write, so it
    rounds. `CLAUDE.md` forbids rounding in an intermediate step."""
    text = f"{value_mm:.4f}".rstrip("0")
    return f"{text}0" if text.endswith(".") else text


def build_asset(description: FiducialDescription) -> GeneratedFiducial:
    """Build one fiducial footprint. Write nothing."""
    name = asset_base_name(description)
    mask_dia = description.mask_diameter_mm
    clearance = round(description.mask_margin_mm + PAD_CLEARANCE_OUTSET_MM, 4)

    text = (
        f"Fiducial, {_format_mm(description.copper_diameter_mm)} mm bare copper, "
        f"{_format_mm(mask_dia)} mm soldermask opening"
    )

    # `tree_version()` names the commit this footprint was built from, in the shape
    # `<version>+g<sha>[.dirty]`, so the `Generator` field identifies the source tree.
    version = tree_version()
    fp = Footprint(fp_id=name, generator=TOOL, generator_version=version)
    fp.description = text
    fp.keywords = "fiducial"
    fp.attributes.smd = True
    fp.attributes.exclude_from_bom = True

    fp.pads.append(
        Pad(
            number="",
            pad_type=PadType.smd,
            shape=PadShape.circle,
            position=(0.0, 0.0),
            size=(description.copper_diameter_mm, description.copper_diameter_mm),
            layers=list(COPPER_LAYERS),
            solder_mask_margin=description.mask_margin_mm,
            solder_paste_margin=0.0,
            clearance=clearance,
        )
    )

    fp.drawings.append(
        PcbCircle(
            center=(0.0, 0.0),
            end=(mask_dia / 2, 0.0),
            layer=FAB_LAYER,
            stroke=Stroke(width=FAB_LINE_WIDTH_MM),
        )
    )

    # The largest square a circle can hold, so the rectangle-fitting solver in
    # `geometry.text` applies to a circular fab mark. `advance` uses the upper-case
    # figure because a reference designator mixes letters and digits and upper case is
    # the wider of the two.
    square_side = mask_dia / math.sqrt(2)
    fitted = fit_text_height_mm(
        outline_length_mm=square_side,
        outline_width_mm=square_side,
        outline_stroke_mm=FAB_LINE_WIDTH_MM,
        characters=FAB_REFERENCE_CHARACTERS,
        advance=WIDEST_UPPERCASE_ADVANCE,
    )
    fp.drawings.append(
        PcbText(
            text_type="user",
            content="${REFERENCE}",
            position=(0.0, 0.0),
            layer=FAB_LAYER,
            attributes=TextAttributes(
                font_size=(fitted.height_mm, fitted.height_mm),
                font_thickness=fitted.thickness_mm,
            ),
        )
    )

    # Exact mask opening diameter, no offset. See the module docstring for why this
    # departs from `eedesignfootprints.courtyard` and from the official KiCad convention.
    fp.drawings.append(
        PcbCircle(
            center=(0.0, 0.0),
            end=(mask_dia / 2, 0.0),
            layer=COURTYARD_LAYER,
            stroke=Stroke(width=COURTYARD_LINE_WIDTH_MM),
        )
    )

    text_y = round(mask_dia / 2 + TEXT_SIZE_MM / 2 + TEXT_GAP_MM, 3)
    attributes = TextAttributes(
        font_size=(TEXT_SIZE_MM, TEXT_SIZE_MM), font_thickness=TEXT_THICKNESS_MM
    )
    # Hidden, matching this package's own convention (`generators.chip`): the fab layer
    # already carries `${REFERENCE}` inside the mask circle.
    fp.properties.append(
        Property(
            name="Reference",
            value="REF**",
            position=(0.0, -text_y),
            layer=SILK_LAYER,
            attributes=attributes,
            visible=False,
        )
    )
    fp.properties.append(
        Property(
            name="Value",
            value=name,
            position=(0.0, text_y),
            layer=FAB_LAYER,
            attributes=attributes,
        )
    )
    fp.properties.append(
        Property(
            name="Datasheet",
            value="",
            position=(0.0, 0.0),
            layer=FAB_LAYER,
            visible=False,
            attributes=attributes,
        )
    )
    fp.properties.append(
        Property(
            name="Description",
            value=text,
            position=(0.0, 0.0),
            layer=FAB_LAYER,
            visible=False,
            attributes=attributes,
        )
    )

    set_hidden_field(fp, GENERATOR_FIELD, generator_stamp(TOOL, GENERATOR_NAME, version))

    return GeneratedFiducial(name=name, footprint=fp, description=description)


def gallery_entry(
    asset: GeneratedFiducial, *, svg_dir: Path, stem: str, extent: SvgExtent | None
) -> GalleryEntry:
    """Describe one asset for the gallery, with the facts a reviewer checks."""
    d = asset.description
    svg = svg_dir / f"{stem}.svg"

    return GalleryEntry(
        name=stem,
        category="fiducial",
        svg_path=svg if svg.is_file() else None,
        width_mm=extent.width_mm if extent else None,
        height_mm=extent.height_mm if extent else None,
        content_width_mm=extent.content_width_mm if extent else None,
        content_height_mm=extent.content_height_mm if extent else None,
        margin_mm=extent.margin_mm if extent else None,
        facts={
            "package": {
                "description key": d.key,
                "official level": d.official_level or "none",
                "notes": d.notes or "none",
            },
            "pad": {
                "copper diameter": f"{d.copper_diameter_mm:.3f} mm",
                "mask margin": f"{d.mask_margin_mm:.3f} mm",
                "mask opening": f"{d.mask_diameter_mm:.3f} mm",
                "clearance, from the copper edge": (
                    f"{d.mask_margin_mm + PAD_CLEARANCE_OUTSET_MM:.3f} mm (the keepout)"
                ),
                "paste": "excluded, margin 0.0 mm",
            },
            "fabrication": {
                "F.Fab circle": f"{d.mask_diameter_mm:.3f} mm",
                "F.CrtYd circle": f"{d.mask_diameter_mm:.3f} mm, exact mask opening",
            },
        },
    )


def write_preview(
    assets: Sequence[GeneratedFiducial],
    *,
    footprint_dir: Path,
    preview_dir: Path,
    stamp: str,
    stems: dict[str, str],
) -> Path | None:
    """Render every written footprint and build the gallery. Returns the gallery path.

    Returns ``None`` when the render produced nothing, which happens when `kicad-cli` is
    absent. A missing preview never fails a generator run.
    """
    svg_dir = preview_dir / "svg"
    try:
        result = render_library(footprint_dir, svg_dir)
    except KicadCliNotFound as exc:
        print(f"    preview skipped: {exc}")
        return None

    if result.error:
        print(f"    preview render failed: {result.error}")
    for stem in result.missing:
        print(f"    preview missing for {stem}")

    entries = [
        gallery_entry(
            a, svg_dir=svg_dir, stem=stems[a.name], extent=result.extents.get(stems[a.name])
        )
        for a in assets
        if a.name in stems
    ]
    gallery = build_gallery(
        entries,
        preview_dir / "gallery.html",
        title="Fiducial Preview Gallery",
        stamp=f"{len(entries)} footprint(s), generated {stamp}",
    )
    print(f"    preview {gallery}")
    return gallery


def generate(
    config: Path | str | None,
    *,
    output_dir: Path,
    category: str,
    dry_run: bool = False,
    preview: bool = True,
    preview_dir: Path | None = None,
    stamp: str | None = None,
) -> list[GeneratedFiducial]:
    """Generate every asset the size table names. Returns what was built.

    ``output_dir`` is the library folder. ``category`` is the `.pretty` directory relative
    to it. There is no 3D model, so no model folder is used.
    """
    footprint_dir = Path(output_dir) / category
    descriptions = load_fiducial_descriptions(config)

    built: list[GeneratedFiducial] = []
    stems: dict[str, str] = {}

    for description in descriptions.values():
        asset = build_asset(description)
        built.append(asset)
        print(asset.name)

        if not dry_run:
            path = write_footprint(asset.footprint, footprint_dir)
            stems[asset.name] = path.stem
            print(f"    wrote: {path}")

    if dry_run:
        print(f"\nDry run. {len(built)} asset(s) built, nothing written.")
        return built

    print(f"\n{len(built)} asset(s) written.")

    if preview and built:
        target = preview_dir if preview_dir is not None else Path(DEFAULT_PREVIEW_DIRNAME)
        if target.resolve() == footprint_dir.resolve():
            raise ValueError(
                "the preview directory is the footprint directory. Write the preview "
                "somewhere else"
            )
        when = (
            stamp
            if stamp is not None
            else datetime.now().astimezone().isoformat(timespec="seconds")
        )
        write_preview(
            built,
            footprint_dir=footprint_dir,
            preview_dir=target,
            stamp=when,
            stems=stems,
        )

    return built


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, add_help=True)
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help=f"a fiducial size table. Defaults to {default_description_path()}",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="the library folder. The footprints go into --category under it",
    )
    parser.add_argument(
        "--category",
        default=DEFAULT_CATEGORY,
        help=f"the .pretty directory, relative to --output-dir. Defaults to {DEFAULT_CATEGORY}",
    )
    parser.add_argument("--dry-run", action="store_true", help="write nothing")
    parser.add_argument(
        "--no-preview", action="store_true", help="skip the render and the gallery"
    )
    parser.add_argument(
        "--preview-dir",
        type=Path,
        help=f"where the gallery lands. Defaults to {DEFAULT_PREVIEW_DIRNAME}/",
    )
    args = parser.parse_args(argv)

    if args.output_dir is None:
        parser.error("--output-dir is required")

    try:
        generate(
            args.config,
            output_dir=args.output_dir,
            category=args.category,
            dry_run=args.dry_run,
            preview=not args.no_preview,
            preview_dir=args.preview_dir,
        )
    except DescriptionError as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
