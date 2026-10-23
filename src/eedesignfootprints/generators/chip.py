"""Generate a two-terminal chip footprint and its 3D model, from a package description.

RERUN THIS GENERATOR
--------------------
Every entry in the description file is generated, once per land protrusion level it names::

    .venv\\Scripts\\python.exe -m eedesignfootprints.generators.chip \\
        --config chip_resistors \\
        --output-dir "path/to/library"

The footprints go into ``<output-dir>/<category>``, and the category defaults to the chip
resistor `.pretty`. The models go into ``<output-dir>/3dmodels`` unless ``--model-dir``
names another folder. ``--model-path-pattern`` sets the model path each footprint holds.
`eedesignfootprints.output` states the default.

Add ``--dry-run`` to report what a run would do and write nothing.

A real run renders every footprint it wrote and builds an HTML gallery, under
``.preview/`` by default. Pass ``--no-preview`` to skip it, or ``--preview-dir`` to write
it somewhere else. The preview folder must not be the footprint folder.

WHAT THIS MODULE DECIDES, AND WHAT IT DOES NOT

It decides nothing. Every number comes from somewhere else, and this module wires the
pieces together:

- `eedesignfootprints.descriptions.chip` reads the toleranced body from a datasheet entry.
- `eedesignfootprints.ipc` derives the land pattern and the IPC name.
- `eedesignfootprints.models.chip` builds the 3D body.
- `eedesignfootprints.courtyard.generate` derives the courtyard from the pads, the body and
  the model.

A magic number in this file is a defect.

THE WRITE

Each footprint is written as ``<name>.kicad_mod`` and its model as ``<name>.step``. A file
of the same name is replaced. The capacitor, inductor and ferrite bead commands use these
same calculations and write steps with their own bodies.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from eedesigncore import Footprint
from eedesigncore.common.models import Property, Stroke, TextAttributes
from eedesigncore.mod import Model3D, Pad, PadShape, PadType, PcbRect, PcbText

from eedesignfootprints.conventions import (
    GENERATOR_FIELD,
    HEIGHT_BASIS_FIELD,
    MODEL_DIMENSIONS_FIELD,
    ModelDimensions,
    generator_stamp,
    set_hidden_field,
)
from eedesignfootprints.courtyard.generate import (
    CornerStyle,
    CourtyardPolicy,
    CourtyardShape,
    add_courtyard,
)
from eedesignfootprints.descriptions.chip import (
    ChipDescription,
    DescriptionError,
    load_chip_descriptions,
    packaged_descriptions,
    resolve_description,
)
from eedesignfootprints.geometry.text import fit_text_height_mm
from eedesignfootprints.ipc.nomenclature import compose_base, ipc_base_name
from eedesignfootprints.ipc.pads import LandPattern, TolerancedSize, two_terminal_land_pattern
from eedesignfootprints.ipc.rules import IpcTable, LandProtrusion, load_table
from eedesignfootprints.models.capacitor import build_capacitor_body
from eedesignfootprints.models.chip import ChipBody, build_chip_body
from eedesignfootprints.models.ferrite_bead import build_ferrite_bead_body
from eedesignfootprints.models.inductor import build_inductor_body
from eedesignfootprints.output import (
    DEFAULT_MODEL_DIRNAME,
    DEFAULT_MODEL_PATH_PATTERN,
    FOOTPRINT_EXTENSION,
    MODEL_EXTENSION,
    model_pointer,
    write_footprint,
)
from eedesignfootprints.preview import (
    GalleryEntry,
    KicadCliNotFound,
    SvgExtent,
    build_gallery,
    render_library,
)
from eedesignfootprints.preview.render3d import ExportJob, export_glb
from eedesignfootprints.version import tree_version

TOOL = "eedesignfootprints"
GENERATOR_NAME = "chip"


DEFAULT_PREVIEW_DIRNAME = ".preview"
"""Preview output lands here. Never the footprint folder."""

MODEL_DIMENSIONS = ModelDimensions.MAXIMUM
"""Which part dimensions this generator builds its 3D model from.

**The maximum body, not the nominal one.** A chip resistor body is a range, and the
largest part that ships is the one a neighbouring component has to clear. A model built
at nominal would under-report the space the part occupies, and the courtyard is derived
from the model silhouette, so the courtyard would under-report it too.

The fabrication outline stays at the nominal size, because KLC F5.2 requires it there.
The two are different questions: the outline documents the typical part and the model
bounds the worst one.

The choice is written into the footprint as the `Model Dimensions` field.
"""

DEFAULT_CATEGORY = "Resistor_SMD.pretty"
"""The `.pretty` directory a chip resistor lands in, relative to the output folder."""

DEFAULT_DESCRIPTIONS = "chip_resistors"
"""The packaged description set a plain run uses.

**A plain run reads nothing from outside this repository.** The set ships inside the
package, so the dimensions that produced a footprint are the dimensions in the tag.
"""

COPPER_LAYERS = ["F.Cu", "F.Mask", "F.Paste"]
FAB_LAYER = "F.Fab"
SILK_LAYER = "F.SilkS"
ROUNDRECT_RATIO = 0.25
"""Corner radius as a fraction of the shorter pad edge, before the cap below."""

ROUNDRECT_MAX_RADIUS_MM = 0.25
"""The absolute cap on a rounded pad corner, in millimeters.

KLC F6.3, citing IPC-7351C: the radius is 25 percent of the shorter pad edge **or 0.25 mm,
whichever is smaller**. Without the cap every pad whose shorter edge exceeds 1.0 mm gets an
over-rounded corner. That is 0805 and every larger size this package generates, and KiCad's
own library shows the cap in action: `R_1206_3216Metric` carries `roundrect_rratio 0.222222`,
which is 0.25 mm on a 1.125 mm pad.

Found on 2026-08-31 by comparing generated copper against `Resistor_SMD.pretty`.
"""


ROUNDRECT_RATIO_DECIMALS = 6
"""Decimals kept in the ratio. KiCad writes six, so a diff against its library is clean."""


def roundrect_ratio(pad_width_mm: float, pad_height_mm: float) -> float:
    """The `roundrect_rratio` for a pad, with the KLC F6.3 cap applied.

    KiCad stores the corner radius as a fraction of the shorter edge, so the cap has to be
    converted back into a ratio for the pad it applies to.
    """
    shorter_mm = min(pad_width_mm, pad_height_mm)
    if shorter_mm <= 0:
        raise ValueError(f"a pad edge of {shorter_mm} mm has no corner radius")

    radius_mm = min(ROUNDRECT_RATIO * shorter_mm, ROUNDRECT_MAX_RADIUS_MM)

    # Rounded here because this is the write. KiCad writes six decimals for this field, and
    # matching it keeps a diff against the reference library readable. `CLAUDE.md`: round
    # once, at the write.
    return round(radius_mm / shorter_mm, ROUNDRECT_RATIO_DECIMALS)


FAB_LINE_WIDTH_MM = 0.10
"""KLC F5.2: a fabrication outline uses 0.10 to 0.15 mm, and recommends 0.10."""
COURTYARD_LINE_WIDTH_MM = 0.05
TEXT_SIZE_MM = 1.0
TEXT_THICKNESS_MM = 0.15
TEXT_GAP_MM = 0.2
FAB_REFERENCE_CHARACTERS = 4
"""How many of the widest stroke-font characters the fabrication reference must fit.

Operator ruling, 2026-08-31. `eedesignfootprints.geometry.text` derives the height from KiCad's
own font metrics, so the text is guaranteed to clear the fabrication outline stroke.
"""


@dataclass(frozen=True)
class GeneratedAsset:
    """One footprint and its model, built but not yet written."""

    name: str
    footprint: Footprint
    body: ChipBody
    land: LandPattern
    description: ChipDescription
    level: LandProtrusion
    courtyard_limited_by: str

    @property
    def footprint_filename(self) -> str:
        return f"{self.name}{FOOTPRINT_EXTENSION}"

    @property
    def model_filename(self) -> str:
        return f"{self.name}{MODEL_EXTENSION}"


def asset_base_name(description: ChipDescription, level: LandProtrusion) -> str:
    """Compose the footprint name for one description at one level.

    The name is the IPC name, followed by the description's semantic suffix when it has one.
    It carries no version number, so a rerun writes over the same file.
    """
    ipc = ipc_base_name(
        family=description.family,
        body_length_mm=description.body_length.effective_nominal_mm,
        body_width_mm=description.body_width.effective_nominal_mm,
        body_height_mm=(
            description.body_height.maximum_mm
            if description.family in {"capacitor_chip", "inductor_chip", "ferrite_bead_chip"}
            else description.body_height.effective_nominal_mm
        ),
        level=level,
    )
    composed = compose_base(ipc_base=ipc, semantic=description.semantic_suffix)
    return composed.base


def _text_attributes() -> TextAttributes:
    return TextAttributes(font_size=(TEXT_SIZE_MM, TEXT_SIZE_MM), font_thickness=TEXT_THICKNESS_MM)


def build_asset(
    description: ChipDescription,
    level: LandProtrusion,
    *,
    table: IpcTable,
    scratch_dir: Path,
    model_path_pattern: str = DEFAULT_MODEL_PATH_PATTERN,
) -> GeneratedAsset:
    """Build one footprint and its 3D model. Write nothing.

    The courtyard comes from `eedesignfootprints.courtyard.generate`, which reads the pads, the
    fabrication outline and the model silhouette. This function supplies the IPC clearance
    and makes no courtyard decision of its own.

    ``model_path_pattern`` sets the model path the footprint holds. `eedesignfootprints.output`
    states the default and the ``{name}`` placeholder.
    """
    ipc_class = table.get(description.ipc_class)
    land = two_terminal_land_pattern(
        table=table,
        ipc_class=ipc_class,
        level=level,
        lead_span=description.body_length,
        lead_gap=description.terminal_gap,
        lead_width=description.body_width,
        body_width=description.body_width,
    )

    # The model is the largest part that ships. MODEL_DIMENSIONS says why, and the
    # choice reaches the footprint as the `Model Dimensions` field below.
    body_builder = {
        "capacitor_chip": build_capacitor_body,
        "inductor_chip": build_inductor_body,
        "ferrite_bead_chip": build_ferrite_bead_body,
    }.get(description.family, build_chip_body)
    body = body_builder(
        body_length_mm=MODEL_DIMENSIONS.of(description.body_length),
        body_width_mm=MODEL_DIMENSIONS.of(description.body_width),
        body_height_mm=MODEL_DIMENSIONS.of(description.body_height),
        terminal_band_mm=description.terminal_band_mm,
    )

    name = asset_base_name(description, level)
    text = (
        f"{description.description_text}, IPC {level.value.title()} Land Protrusion, "
        f"{level.board_density.title()} Density"
    )

    # `tree_version()` names the commit this footprint was built from, in the shape
    # `<version>+g<sha>[.dirty]`, so the `Generator` field identifies the source tree.
    version = tree_version()
    fp = Footprint(fp_id=name, generator=TOOL, generator_version=version)
    fp.description = text
    family_keywords = (
        "ferrite bead"
        if description.family == "ferrite_bead_chip"
        else description.family.split("_")[0]
    )
    fp.keywords = f"{family_keywords} chip"
    fp.attributes.smd = True

    for pad_number, sign in (("1", -1), ("2", 1)):
        fp.pads.append(
            Pad(
                number=pad_number,
                pad_type=PadType.smd,
                shape=PadShape.roundrect,
                position=(sign * land.pad_centre_x_mm, 0.0),
                size=(land.pad_width_mm, land.pad_height_mm),
                layers=list(COPPER_LAYERS),
                roundrect_rratio=roundrect_ratio(land.pad_width_mm, land.pad_height_mm),
            )
        )

    # KLC F5.2: "For outlines based on the component body shape, the nominal size is
    # used." This drew the maximum until 2026-08-31, which oversized every outline by the
    # tolerance and misreported the body a reviewer measures against.
    half_length = description.body_length.effective_nominal_mm / 2
    half_width = description.body_width.effective_nominal_mm / 2
    fp.drawings.append(
        PcbRect(
            start=(-half_length, -half_width),
            end=(half_length, half_width),
            layer=FAB_LAYER,
            stroke=Stroke(width=FAB_LINE_WIDTH_MM),
        )
    )

    # The height is derived from KiCad's stroke font metrics, not from a ratio. A ratio
    # put a five-character designator across both pads twice. `geometry.text` states the
    # citations.
    fitted = fit_text_height_mm(
        outline_length_mm=description.body_length.effective_nominal_mm,
        outline_width_mm=description.body_width.effective_nominal_mm,
        outline_stroke_mm=FAB_LINE_WIDTH_MM,
        characters=FAB_REFERENCE_CHARACTERS,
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

    # The model path comes from the caller's pattern, so each library keeps its models
    # where it wants them. `eedesignfootprints.output` holds the default.
    fp.models.append(Model3D(path=model_pointer(name, model_path_pattern)))

    # The courtyard needs the model, so it runs after the model exists.
    step_bytes = body.to_step_bytes(scratch_dir)
    result = add_courtyard(
        fp,
        policy=CourtyardPolicy(
            clearance_mm=ipc_class.offsets(level).courtyard,
            line_width_mm=COURTYARD_LINE_WIDTH_MM,
            # A two-terminal chip is rectangular by construction: two pads and a plain
            # body, nothing overhanging and no keying. AUTO rather than RECTANGLE, so the
            # engine still measures: a description that produced a genuinely contoured
            # outline would keep its contour instead of being silently squared off.
            #
            # A family whose courtyard is not a rectangle picks CONTOUR. The engine holds
            # no default, because it cannot tell a chip from a latched connector.
            shape=CourtyardShape.AUTO,
            corner_style=CornerStyle.SHARP,
        ),
        model_step=step_bytes,
    )

    # Text sits clear of the courtyard, so its position waits on the courtyard.
    text_y = round(result.bounds_mm[3] + TEXT_SIZE_MM / 2 + TEXT_GAP_MM, 3)
    attributes = _text_attributes()
    # **The silkscreen reference is hidden, not absent.** KiCad requires a footprint to
    # carry a Reference property, so it cannot be dropped. It is written hidden because the
    # fabrication layer already carries a `${REFERENCE}` inside the body outline, and a
    # second designator floating outside the courtyard adds nothing a reader needs and
    # clutters every 3D render and every board plot.
    #
    # A designer who wants it on the board turns it on per instance, which is the normal
    # KiCad workflow and is not a decision this generator should make for them.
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
            value=description.datasheet,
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

    generator_name = {
        "capacitor_chip": "capacitor",
        "inductor_chip": "inductor",
        "ferrite_bead_chip": "ferrite_bead",
    }.get(description.family, GENERATOR_NAME)
    set_hidden_field(fp, GENERATOR_FIELD, generator_stamp(TOOL, generator_name, version))
    if description.family in {"capacitor_chip", "inductor_chip", "ferrite_bead_chip"}:
        set_hidden_field(fp, HEIGHT_BASIS_FIELD, "maximum")
    set_hidden_field(fp, MODEL_DIMENSIONS_FIELD, MODEL_DIMENSIONS.value)

    return GeneratedAsset(
        name=name,
        footprint=fp,
        body=body,
        land=land,
        description=description,
        level=level,
        courtyard_limited_by=result.limiting_input,
    )


@dataclass(frozen=True)
class WrittenAsset:
    """The two files one asset wrote."""

    footprint: Path
    model: Path


def write_asset(asset: GeneratedAsset, *, footprint_dir: Path, model_dir: Path) -> WrittenAsset:
    """Write the footprint into ``footprint_dir`` and its model into ``model_dir``.

    The footprint is ``<name>.kicad_mod`` and the model is ``<name>.step``. Both folders are
    made when absent, and a file of the same name is replaced.
    """
    model_dir.mkdir(parents=True, exist_ok=True)
    model = asset.body.to_step(model_dir / asset.model_filename)
    footprint = write_footprint(asset.footprint, footprint_dir)
    return WrittenAsset(footprint=footprint, model=model)


def _field_position(asset: GeneratedAsset, name: str) -> str:
    """Return one field's placement, for the gallery facts table.

    The render hides the Reference and the Value, so their positions reach the reviewer
    here instead. See `eedesignfootprints.preview.svg_export.DEFAULT_HIDDEN_FIELDS`.
    """
    for prop in asset.footprint.properties:
        if prop.name == name:
            return f"({prop.position[0]:.3f}, {prop.position[1]:.3f}) mm on {prop.layer}"
    return "absent"


def _dim(size: TolerancedSize) -> str:
    """Render one toleranced dimension for the facts table."""
    return f"{size.minimum_mm:.3f} .. {size.maximum_mm:.3f} mm  (C {size.range_mm:.3f})"


def gallery_entry(
    asset: GeneratedAsset,
    *,
    svg_dir: Path,
    model_dir: Path,
    glb_dir: Path,
    stem: str,
    extent: SvgExtent | None = None,
) -> GalleryEntry:
    """Describe one asset for the gallery, with the facts a reviewer checks.

    The table is grouped so the input to each step sits beside its output. A land pattern
    cannot be read off an SVG, and neither can the body the model was built from, so both
    input sets are stated in full.

    ``stem`` is the stem of the written file. The rendered SVG and the model on disk are
    both named for it.
    """
    land = asset.land
    body = asset.body
    svg = svg_dir / f"{stem}.svg"
    glb = glb_dir / f"{stem}.glb"
    model = model_dir / f"{stem}{MODEL_EXTENSION}"

    return GalleryEntry(
        name=stem,
        category=asset.description.family,
        svg_path=svg if svg.is_file() else None,
        glb_path=glb if glb.is_file() else None,
        model_name=model.name if model.is_file() else None,
        width_mm=extent.width_mm if extent else None,
        height_mm=extent.height_mm if extent else None,
        content_width_mm=extent.content_width_mm if extent else None,
        content_height_mm=extent.content_height_mm if extent else None,
        margin_mm=extent.margin_mm if extent else None,
        facts={
            "package": {
                "description key": asset.description.key,
                "imperial / metric": (
                    f"{asset.description.code_imperial or '-'} / "
                    f"{asset.description.code_metric or '-'}"
                ),
                "IPC class": land.ipc_class_name,
                "land protrusion": (f"{asset.level.value} (IPC level {asset.level.ipc_letter})"),
                "board density": (
                    f"{asset.level.board_density}. Least protrusion gives the highest "
                    "density, so the two words run opposite"
                ),
                "datasheet": asset.description.datasheet or "none",
            },
            "pad inputs, from the datasheet": {
                "L, lead span": _dim(land.lead_span),
                "S, lead gap": _dim(land.lead_gap),
                "W, lead width": _dim(land.lead_width),
            },
            "pad inputs, from the IPC class": {
                "JT, toe": f"{land.toe_mm:.3f} mm",
                "JH, heel": f"{land.heel_mm:.3f} mm",
                "JS, side": f"{land.side_mm:.3f} mm",
                "courtyard excess": f"{land.courtyard_excess_mm:.3f} mm",
                "F, manufacturing": f"{land.manufacturing_tolerance_mm:.3f} mm",
                "P, placement": f"{land.placement_tolerance_mm:.3f} mm",
            },
            "pad output": {
                "Zmax, outer span": f"{land.z_max_mm:.3f} mm",
                "Gmin, inner gap": f"{land.g_min_mm:.3f} mm",
                "Xmax, land width": f"{land.x_max_mm:.3f} mm",
                "pad size": f"{land.pad_width_mm:.3f} x {land.pad_height_mm:.3f} mm",
                "pad centre": f"+/- {land.pad_centre_x_mm:.4f} mm",
                "pad outer edge": f"+/- {land.pad_outer_x_mm:.4f} mm",
            },
            "3D model inputs": {
                "body length, maximum": f"{body.length_mm:.3f} mm",
                "body width, maximum": f"{body.width_mm:.3f} mm",
                "body height, maximum": f"{body.height_mm:.3f} mm",
                "terminal band": f"{body.terminal_band_mm:.3f} mm",
                "termination metal": f"{body.pin_thickness_mm:.3f} mm",
                "edge fillet": f"{body.edge_fillet_mm:.3f} mm",
            },
            "3D model output": {
                "overall L x W x H": (
                    f"{body.length_mm:.3f} x {body.overall_width_mm:.3f} x "
                    f"{body.overall_height_mm:.3f} mm"
                ),
                "seating plane": "Z = 0",
                "file": model.name if model.is_file() else "not written",
            },
            "courtyard": {
                "extent": (
                    f"+/- {land.courtyard_half_x_mm:.3f} x +/- {land.courtyard_half_y_mm:.3f} mm"
                ),
                "limited by": asset.courtyard_limited_by,
                "engine": "eedesignfootprints.courtyard.generate",
            },
            "hidden in the render": {
                "Reference": _field_position(asset, "Reference"),
                "Value": _field_position(asset, "Value"),
            },
        },
    )


def export_glbs(
    stems: Sequence[str],
    *,
    footprint_dir: Path,
    model_dir: Path,
    glb_dir: Path,
    workers: int | None = None,
) -> dict[str, Path]:
    """Export one GLB per footprint, in parallel. Returns the stem mapped to its file.

    `kicad-cli` is one process per call and it holds no shared state, so a pool scales
    almost linearly. Each worker builds its own throwaway board in its own temporary
    directory.

    A failed export is reported and skipped. The gallery then shows that footprint without
    a 3D panel, which is the same degradation a missing SVG produces.
    """
    jobs = [
        ExportJob(
            footprint=footprint_dir / f"{stem}{FOOTPRINT_EXTENSION}",
            output=glb_dir / f"{stem}.glb",
            model_dir=model_dir,
        )
        for stem in stems
    ]
    jobs = [job for job in jobs if job.footprint.is_file()]
    if not jobs:
        return {}

    glb_dir.mkdir(parents=True, exist_ok=True)
    # One worker per core is wasteful here, because each one spawns kicad-cli underneath.
    count = workers if workers is not None else min(len(jobs), (os.cpu_count() or 4))
    produced: dict[str, Path] = {}
    with ProcessPoolExecutor(max_workers=count) as pool:
        for result in pool.map(export_glb, jobs):
            if result.ok and result.output is not None:
                produced[result.output.stem] = result.output
            else:
                print(f"    glb failed for {result.job.output.stem}: {result.error}")
    return produced


def write_preview(
    assets: Sequence[GeneratedAsset],
    *,
    footprint_dir: Path,
    model_dir: Path,
    preview_dir: Path,
    stamp: str,
    stems: dict[str, str],
) -> Path | None:
    """Render every written footprint and build the gallery. Returns the gallery path.

    Returns ``None`` when the render produced nothing, which happens when `kicad-cli` is
    absent. A missing preview never fails a generator run: the assets are already written
    and correct, and a render is a review aid.
    """
    svg_dir = preview_dir / "svg"
    glb_dir = preview_dir / "glb"
    try:
        result = render_library(footprint_dir, svg_dir)
    except KicadCliNotFound as exc:
        print(f"    preview skipped: {exc}")
        return None

    if result.error:
        print(f"    preview render failed: {result.error}")
    for stem in result.missing:
        print(f"    preview missing for {stem}")

    exported = export_glbs(
        sorted(stems.values()),
        footprint_dir=footprint_dir,
        model_dir=model_dir,
        glb_dir=glb_dir,
    )
    print(f"    3D {len(exported)}/{len(stems)} exported")

    entries = [
        gallery_entry(
            a,
            svg_dir=svg_dir,
            model_dir=model_dir,
            glb_dir=glb_dir,
            stem=stems[a.name],
            extent=result.extents.get(stems[a.name]),
        )
        for a in assets
        if a.name in stems
    ]
    gallery = build_gallery(
        entries,
        preview_dir / "gallery.html",
        title="Footprint Preview Gallery",
        stamp=f"{len(entries)} footprint(s), generated {stamp}",
    )
    print(f"    preview {gallery}")
    return gallery


def generate(
    config: Path | str,
    *,
    output_dir: Path,
    category: str,
    model_dir: Path | None = None,
    model_path_pattern: str = DEFAULT_MODEL_PATH_PATTERN,
    dry_run: bool = False,
    table: IpcTable | None = None,
    preview: bool = True,
    preview_dir: Path | None = None,
    stamp: str | None = None,
    expected_family: str | None = None,
    only: Sequence[str] | None = None,
) -> list[GeneratedAsset]:
    """Generate every asset the description file names. Returns what was built.

    ``output_dir`` is the library folder. ``category`` is the `.pretty` directory relative
    to it, and the footprints go there. ``model_dir`` is the folder the `.step` files go
    into. It defaults to ``<output_dir>/3dmodels``. ``model_path_pattern`` sets the model
    path each footprint holds. `eedesignfootprints.output` states the default.

    A real run builds the preview gallery, always, unless ``preview`` is false.
    ``preview_dir`` defaults to `.preview/`. It must not be the footprint folder.

    ``only`` names description keys. When given, the run builds and writes those entries
    and leaves every other file in the folder untouched.
    """
    footprint_dir = Path(output_dir) / category
    models = Path(model_dir) if model_dir is not None else Path(output_dir) / DEFAULT_MODEL_DIRNAME
    ipc_table = table if table is not None else load_table()
    descriptions = load_chip_descriptions(config)
    if only:
        unknown = sorted(set(only) - set(descriptions))
        if unknown:
            raise DescriptionError(f"No description named {', '.join(unknown)}")
        descriptions = {key: descriptions[key] for key in only}
    if expected_family is not None and any(
        description.family != expected_family for description in descriptions.values()
    ):
        raise DescriptionError(f"This generator requires {expected_family} descriptions")
    names = [asset_base_name(d, level) for d in descriptions.values() for level in d.densities]
    if len(names) != len(set(names)):
        raise DescriptionError("The description set produces duplicate footprint names")

    built: list[GeneratedAsset] = []
    stems: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="eedesignfootprints_") as scratch:
        scratch_dir = Path(scratch)
        for description in descriptions.values():
            for level in description.densities:
                asset = build_asset(
                    description,
                    level,
                    table=ipc_table,
                    scratch_dir=scratch_dir,
                    model_path_pattern=model_path_pattern,
                )
                built.append(asset)
                print(asset.name)

                if not dry_run:
                    written = write_asset(asset, footprint_dir=footprint_dir, model_dir=models)
                    stems[asset.name] = written.footprint.stem
                    print(f"    wrote: {written.footprint}")
                    print(f"    wrote: {written.model}")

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
            model_dir=models,
            preview_dir=target,
            stamp=when,
            stems=stems,
        )

    return built


def main(
    argv: Sequence[str] | None = None,
    *,
    default_descriptions: str = DEFAULT_DESCRIPTIONS,
    default_category: str = DEFAULT_CATEGORY,
    expected_family: str = "resistor_chip",
) -> int:
    parser = argparse.ArgumentParser(description=__doc__, add_help=True)
    parser.add_argument(
        "--config",
        default=default_descriptions,
        help=(
            "a packaged description set by name, or a path to one. Packaged: "
            + ", ".join(packaged_descriptions())
        ),
    )
    parser.add_argument(
        "--list-configs",
        action="store_true",
        help="list the packaged description sets and exit",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="the library folder. The footprints go into --category under it",
    )
    parser.add_argument(
        "--category",
        default=default_category,
        help=(f"the .pretty directory, relative to --output-dir. Defaults to {default_category}"),
    )
    parser.add_argument(
        "--model-dir",
        type=Path,
        help=f"where the .step files go. Defaults to <output-dir>/{DEFAULT_MODEL_DIRNAME}",
    )
    parser.add_argument(
        "--model-path-pattern",
        default=DEFAULT_MODEL_PATH_PATTERN,
        help=(
            "the model path each footprint holds. {name} becomes the footprint name. "
            f"Defaults to {DEFAULT_MODEL_PATH_PATTERN}"
        ),
    )
    parser.add_argument(
        "--only",
        action="append",
        metavar="KEY",
        help="generate only this description key. Repeat for more than one",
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

    if args.list_configs:
        for name, path in packaged_descriptions().items():
            print(f"{name:24} {path}")
        return 0

    if args.output_dir is None:
        parser.error("--output-dir is required")

    try:
        config, packaged = resolve_description(args.config)
    except DescriptionError as exc:
        parser.error(str(exc))

    # A footprint built from a description outside this package cannot be reproduced from a
    # tag, because the tag does not carry the description. That is allowed for a one-off and
    # it is never silent.
    if not packaged:
        print(f"WARNING: {config} is not packaged with this repository.")
        print("WARNING: the footprints from this run are not reproducible from a tag alone.")

    generate(
        config,
        output_dir=args.output_dir,
        category=args.category,
        model_dir=args.model_dir,
        model_path_pattern=args.model_path_pattern,
        dry_run=args.dry_run,
        preview=not args.no_preview,
        preview_dir=args.preview_dir,
        expected_family=expected_family,
        only=args.only,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
