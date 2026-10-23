"""Generate parametric QFN footprints, STEP models, and review galleries.

RERUN THIS GENERATOR
--------------------
    .venv\\Scripts\\python.exe -m eedesignfootprints.generators.qfn \\
        --output-dir "path/to/library"

The footprints go into ``<output-dir>/<category>``. The models go into
``<output-dir>/3dmodels`` unless ``--model-dir`` names another folder.
``--model-path-pattern`` sets the model path each footprint holds. `eedesignfootprints.output`
states the default.

Add --dry-run to validate and build without writing footprints, models or previews.
Only flush contacts and one centered exposed pad are supported.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from eedesigncore import Footprint
from eedesigncore.common.models import Fill, FillType, Property, Stroke, TextAttributes
from eedesigncore.mod import Model3D, Pad, PadShape, PadType, PcbCircle, PcbLine, PcbText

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
from eedesignfootprints.descriptions.qfn import QfnDescription, load_qfn_descriptions
from eedesignfootprints.generators.chip import (
    COURTYARD_LINE_WIDTH_MM,
    FAB_REFERENCE_CHARACTERS,
    TEXT_GAP_MM,
    TEXT_SIZE_MM,
    TEXT_THICKNESS_MM,
    roundrect_ratio,
)
from eedesignfootprints.geometry.text import fit_text_height_mm
from eedesignfootprints.ipc.nomenclature import compose_base
from eedesignfootprints.ipc.qfn import QfnLand, derive_qfn_land
from eedesignfootprints.ipc.rules import IpcTable, LandProtrusion, load_table
from eedesignfootprints.models.qfn import QfnBody, build_qfn_body
from eedesignfootprints.output import (
    DEFAULT_MODEL_DIRNAME,
    DEFAULT_MODEL_PATH_PATTERN,
    FOOTPRINT_EXTENSION,
    MODEL_EXTENSION,
    model_pointer,
    write_footprint,
)
from eedesignfootprints.preview import GalleryEntry, build_gallery, render_library
from eedesignfootprints.preview.render3d import ExportJob, RenderJob, export_glb, render
from eedesignfootprints.preview.svg_export import find_kicad_cli
from eedesignfootprints.version import tree_version

TOOL = "eedesignfootprints"
GENERATOR_NAME = "qfn"
DEFAULT_CATEGORY = "Package_DFN_QFN.pretty"
DEFAULT_CONFIG = Path(__file__).parents[1] / "descriptions" / "qfn_packages.yaml"
SILK_WIDTH_MM = 0.12
SILK_COPPER_CLEARANCE_MM = 0.20
FAB_WIDTH_MM = 0.10
PIN_ONE_RADIUS_MM = 0.10
MIN_SILK_SEGMENT_MM = 0.10
MAX_SILK_SEGMENT_MM = 0.50
FAB_CHAMFER_HALF_BODY_RATIO = 0.25
"""Graphic proportions chosen for a visible corner mark, not package dimensions."""


@dataclass(frozen=True)
class QfnAsset:
    """One derived footprint and its model."""

    name: str
    footprint: Footprint
    body: QfnBody
    land: QfnLand
    description: QfnDescription
    level: LandProtrusion


def asset_base_name(description: QfnDescription, level: LandProtrusion) -> str:
    """Include pitch, envelope, contact count, exposed copper, and density in the name."""
    d = description

    def code(mm: float) -> int:
        return round(mm * 100)

    base = (
        f"QFN{code(d.pitch_mm)}P{code(d.body_x.effective_nominal_mm)}"
        f"X{code(d.body_y.effective_nominal_mm)}X{code(d.body_height.maximum_mm)}"
        f"-{d.peripheral_count + 1}{level.name_suffix}"
    )
    return compose_base(
        ipc_base=base,
        semantic=(
            f"EP{code(d.exposed_x.maximum_mm)}X{code(d.exposed_y.maximum_mm)}"
            f"R{d.pins_x}X{d.pins_y}"
            f"{('-' + d.variant) if d.variant else ''}"
        ),
    ).base


def perimeter_pads(d: QfnDescription, land: QfnLand) -> list[Pad]:
    """Number contacts counterclockwise from the upper left in a top view."""
    pads: list[Pad] = []
    sides = (
        (d.pins_y, -land.x.pad_centre_x_mm, 0),
        (d.pins_x, land.y.pad_centre_x_mm, 1),
        (d.pins_y, land.x.pad_centre_x_mm, 2),
        (d.pins_x, -land.y.pad_centre_x_mm, 3),
    )
    for count, normal_mm, side in sides:
        along = land.x if side in (0, 2) else land.y
        for index in range(count):
            tangent_mm = (index - (count - 1) / 2) * d.pitch_mm
            if side >= 2:
                tangent_mm = -tangent_mm
            position = (normal_mm, tangent_mm) if side % 2 == 0 else (tangent_mm, normal_mm)
            size = (along.pad_width_mm, along.pad_height_mm)
            if side % 2:
                size = (size[1], size[0])
            pads.append(
                Pad(
                    number=str(len(pads) + 1),
                    pad_type=PadType.smd,
                    shape=PadShape.roundrect,
                    position=position,
                    size=size,
                    layers=["F.Cu", "F.Mask", "F.Paste"],
                    roundrect_rratio=roundrect_ratio(*size),
                )
            )
    return pads


def _graphics(fp: Footprint, d: QfnDescription, land: QfnLand) -> None:
    """Draw the nominal body, fabrication chamfer, and copper-clear silk corners."""
    hx = d.body_x.effective_nominal_mm / 2
    hy = d.body_y.effective_nominal_mm / 2
    bevel_mm = min(hx, hy) * FAB_CHAMFER_HALF_BODY_RATIO
    outline = [(-hx + bevel_mm, -hy), (hx, -hy), (hx, hy), (-hx, hy), (-hx, -hy + bevel_mm)]
    for start, end in zip(outline, [*outline[1:], outline[0]], strict=True):
        fp.drawings.append(
            PcbLine(start=start, end=end, layer="F.Fab", stroke=Stroke(width=FAB_WIDTH_MM))
        )
    # Clearance measures from the stroke edge to copper. Corner lengths end before
    # either peripheral row. No polygon clipping or second courtyard engine is used.
    clear_mm = SILK_COPPER_CLEARANCE_MM + SILK_WIDTH_MM / 2
    top_extent_mm = (d.pins_x - 1) * d.pitch_mm / 2 + land.y.pad_height_mm / 2
    left_extent_mm = (d.pins_y - 1) * d.pitch_mm / 2 + land.x.pad_height_mm / 2
    sx = max(
        d.body_x.maximum_mm / 2 + SILK_WIDTH_MM, top_extent_mm + clear_mm + MIN_SILK_SEGMENT_MM
    )
    sy = max(
        d.body_y.maximum_mm / 2 + SILK_WIDTH_MM, left_extent_mm + clear_mm + MIN_SILK_SEGMENT_MM
    )
    length_x_mm = min(MAX_SILK_SEGMENT_MM, sx - top_extent_mm - clear_mm)
    length_y_mm = min(MAX_SILK_SEGMENT_MM, sy - left_extent_mm - clear_mm)
    for xsign, ysign in ((1, -1), (1, 1), (-1, 1)):
        corner = (xsign * sx, ysign * sy)
        for end in (
            (xsign * (sx - length_x_mm), ysign * sy),
            (xsign * sx, ysign * (sy - length_y_mm)),
        ):
            fp.drawings.append(
                PcbLine(start=corner, end=end, layer="F.SilkS", stroke=Stroke(width=SILK_WIDTH_MM))
            )
    # The upper-left circle identifies pad one and remains visible beyond the body.
    marker_x = max(sx, top_extent_mm + clear_mm + PIN_ONE_RADIUS_MM)
    marker_y = max(sy, left_extent_mm + clear_mm + PIN_ONE_RADIUS_MM)
    fp.drawings.append(
        PcbCircle(
            center=(-marker_x, -marker_y),
            end=(-marker_x + PIN_ONE_RADIUS_MM, -marker_y),
            layer="F.SilkS",
            stroke=Stroke(width=SILK_WIDTH_MM),
            fill=Fill(type=FillType.outline),
        )
    )
    fitted = fit_text_height_mm(
        outline_length_mm=2 * hx,
        outline_width_mm=2 * hy,
        outline_stroke_mm=FAB_WIDTH_MM,
        characters=FAB_REFERENCE_CHARACTERS,
    )
    fp.drawings.append(
        PcbText(
            text_type="user",
            content="${REFERENCE}",
            position=(0, 0),
            layer="F.Fab",
            attributes=TextAttributes(
                font_size=(fitted.height_mm, fitted.height_mm), font_thickness=fitted.thickness_mm
            ),
        )
    )


def _build_body(d: QfnDescription) -> QfnBody:
    """Build the physical model, which is independent of copper density."""
    return build_qfn_body(
        body_x_mm=d.body_x.maximum_mm,
        body_y_mm=d.body_y.maximum_mm,
        height_mm=d.body_height.maximum_mm,
        lead_length_mm=d.lead_length.effective_nominal_mm,
        lead_width_mm=d.lead_width.effective_nominal_mm,
        pitch_mm=d.pitch_mm,
        pins_x=d.pins_x,
        pins_y=d.pins_y,
        exposed_x_mm=d.exposed_x.effective_nominal_mm,
        exposed_y_mm=d.exposed_y.effective_nominal_mm,
    )


def build_asset(
    d: QfnDescription,
    level: LandProtrusion,
    *,
    table: IpcTable,
    scratch_dir: Path,
    model_path_pattern: str = DEFAULT_MODEL_PATH_PATTERN,
) -> QfnAsset:
    """Derive a footprint and its matching physical model from one description."""
    body = _build_body(d)
    return _build_asset_with_model(
        d,
        level,
        table,
        body,
        body.to_step_bytes(scratch_dir),
        model_path_pattern=model_path_pattern,
    )


def _build_asset_with_model(
    d: QfnDescription,
    level: LandProtrusion,
    table: IpcTable,
    body: QfnBody,
    model_step: bytes,
    model_path_pattern: str = DEFAULT_MODEL_PATH_PATTERN,
) -> QfnAsset:
    """Use the model built for this description by the internal generation loop."""
    land = derive_qfn_land(d, level, table)
    name = asset_base_name(d, level)
    version = tree_version()
    fp = Footprint(fp_id=name, generator=TOOL, generator_version=version)
    fp.attributes.smd = True
    fp.description = f"{d.key}, QFN with exposed pad, {level.value} land protrusion"
    fp.keywords = "QFN exposed pad integrated circuit"
    fp.pads.extend(perimeter_pads(d, land))
    fp.pads.append(
        Pad(
            number=str(d.peripheral_count + 1),
            pad_type=PadType.smd,
            shape=PadShape.rect,
            position=(0, 0),
            size=(land.exposed_x_mm, land.exposed_y_mm),
            layers=["F.Cu", "F.Mask"],
        )
    )
    for position in land.paste_positions_mm:
        fp.pads.append(
            Pad(
                number="",
                pad_type=PadType.smd,
                shape=PadShape.rect,
                position=position,
                size=(land.paste_width_mm, land.paste_height_mm),
                layers=["F.Paste"],
            )
        )
    _graphics(fp, d, land)
    fp.models.append(Model3D(path=model_pointer(name, model_path_pattern)))
    result = add_courtyard(
        fp,
        policy=CourtyardPolicy(
            clearance_mm=table.get("flat_no_lead").offsets(level).courtyard,
            line_width_mm=COURTYARD_LINE_WIDTH_MM,
            shape=CourtyardShape.RECTANGLE,
            corner_style=CornerStyle.SHARP,
        ),
        model_step=model_step,
    )
    text_y = result.bounds_mm[3] + TEXT_SIZE_MM / 2 + TEXT_GAP_MM
    for field_name, value, y_mm, layer, visible in (
        ("Reference", "REF**", -text_y, "F.SilkS", False),
        ("Value", name, text_y, "F.Fab", True),
        ("Datasheet", d.datasheet, 0.0, "F.Fab", False),
        ("Description", fp.description, 0.0, "F.Fab", False),
    ):
        fp.properties.append(
            Property(
                name=field_name,
                value=value,
                position=(0, y_mm),
                layer=layer,
                visible=visible,
                attributes=TextAttributes(
                    font_size=(TEXT_SIZE_MM, TEXT_SIZE_MM), font_thickness=TEXT_THICKNESS_MM
                ),
            )
        )
    for key, value in {
        GENERATOR_FIELD: generator_stamp(TOOL, GENERATOR_NAME, version),
        MODEL_DIMENSIONS_FIELD: ModelDimensions.MAXIMUM.value,
        HEIGHT_BASIS_FIELD: "maximum",
    }.items():
        set_hidden_field(fp, key, value)
    return QfnAsset(name, fp, body, land, d, level)


def write_preview(
    assets: Sequence[QfnAsset],
    *,
    stems: dict[str, str],
    footprint_dir: Path,
    model_dir: Path,
    preview_dir: Path,
) -> Path:
    """Use the shared KiCad SVG, board-model export, and interactive gallery tools."""
    svg_dir = preview_dir / "svg"
    glb_dir = preview_dir / "glb"
    # Stage only this run's footprints. Other IC assets do not belong in this review.
    with tempfile.TemporaryDirectory(prefix="qfn_preview_") as temporary:
        selected = Path(temporary) / "QFN.pretty"
        selected.mkdir()
        for stem in stems.values():
            filename = f"{stem}{FOOTPRINT_EXTENSION}"
            shutil.copyfile(footprint_dir / filename, selected / filename)
        rendered = render_library(selected, svg_dir)
    if rendered.error:
        raise RuntimeError(rendered.error)
    cli = find_kicad_cli()
    glb_dir.mkdir(parents=True, exist_ok=True)
    png_dir = preview_dir / "png"
    png_dir.mkdir(parents=True, exist_ok=True)
    jobs = [
        ExportJob(
            footprint=footprint_dir / f"{stem}{FOOTPRINT_EXTENSION}",
            output=glb_dir / f"{stem}.glb",
            model_dir=model_dir,
            cli=cli,
        )
        for stem in stems.values()
    ]
    # Each job launches KiCad. Threads avoid extra Python processes importing CadQuery.
    with ThreadPoolExecutor(max_workers=2) as pool:
        exports = list(pool.map(export_glb, jobs))
    exported = {
        result.output.stem: result.output
        for result in exports
        if result.ok and result.output is not None
    }
    for result in exports:
        if result.error:
            print(f"3D export failed: {result.error}", file=sys.stderr)
    for asset in assets:
        if asset.level != LandProtrusion.NOMINAL:
            continue
        stem = stems[asset.name]
        rendered_model = render(
            RenderJob(
                footprint=footprint_dir / f"{stem}{FOOTPRINT_EXTENSION}",
                output=png_dir / f"{stem}.png",
                model_dir=model_dir,
                cli=cli,
                width=1200,
                height=900,
            )
        )
        if rendered_model.error:
            raise RuntimeError(rendered_model.error)
    entries = []
    facts_by_name = {}
    for asset in assets:
        d, land = asset.description, asset.land
        stem = stems[asset.name]
        extent = rendered.extents.get(stem)
        facts = {
            "Package and source": {
                "package": d.key,
                "drawing": d.datasheet,
                "source note": d.source_note,
                "contacts": str(d.peripheral_count),
                "exposed pad number": str(d.peripheral_count + 1),
                "body nominal mm": (
                    f"{d.body_x.effective_nominal_mm:g} x {d.body_y.effective_nominal_mm:g}"
                ),
                "height maximum mm": f"{d.body_height.maximum_mm:g}",
                "pitch mm": f"{d.pitch_mm:g}",
            },
            "Derived copper": {
                "density": asset.level.board_density,
                "left/right pad mm": f"{land.x.pad_width_mm:.4f} x {land.x.pad_height_mm:.4f}",
                "top/bottom pad mm": f"{land.y.pad_height_mm:.4f} x {land.y.pad_width_mm:.4f}",
                "exposed copper mm": f"{land.exposed_x_mm:g} x {land.exposed_y_mm:g}",
                "minimum EP clearance mm": f"{d.minimum_copper_gap_mm:g}",
                "heel shortened for EP clearance": str(land.ep_clearance_limited),
            },
            "Paste and assembly": {
                "EP coverage percent": f"{100 * d.paste_fraction:g}",
                "window grid": f"{d.paste_columns} x {d.paste_rows}",
                "window mm": f"{land.paste_width_mm:.4f} x {land.paste_height_mm:.4f}",
                "thermal vias": "None. Add application-specific vias in the board design.",
                "orientation": (
                    "Pad 1 upper left. Numbers run down left, across bottom, up right, across top."
                ),
                "3D dimensions": "Maximum body envelope. Nominal contacts and exposed metal.",
            },
        }
        facts_by_name[stem] = facts
        entries.append(
            GalleryEntry(
                name=stem,
                category=(
                    f"{d.body_x.effective_nominal_mm:g} x {d.body_y.effective_nominal_mm:g} mm, "
                    f"{d.pitch_mm:g} mm pitch, {d.peripheral_count} contacts"
                ),
                svg_path=svg_dir / f"{stem}.svg",
                glb_path=exported.get(stem),
                model_name=f"{stem}{MODEL_EXTENSION}",
                facts=facts,
                width_mm=extent.width_mm if extent else None,
                height_mm=extent.height_mm if extent else None,
                content_width_mm=extent.content_width_mm if extent else None,
                content_height_mm=extent.content_height_mm if extent else None,
                margin_mm=extent.margin_mm if extent else None,
            )
        )
    preview_dir.mkdir(parents=True, exist_ok=True)
    (preview_dir / "dimensions.json").write_text(
        json.dumps(facts_by_name, indent=2), encoding="utf-8"
    )
    gallery = build_gallery(
        entries,
        preview_dir / "gallery.html",
        title="QFN footprint and 3D review",
        stamp=f"{len(entries)} footprints. Generator {tree_version()}",
    )
    if len(exported) != len(entries) or any(
        not entry.svg_path or not entry.svg_path.is_file() for entry in entries
    ):
        raise RuntimeError(f"Preview incomplete. Inspect {gallery}")
    return gallery


def generate(
    config: Path,
    *,
    output_dir: Path,
    category: str = DEFAULT_CATEGORY,
    model_dir: Path | None = None,
    model_path_pattern: str = DEFAULT_MODEL_PATH_PATTERN,
    dry_run: bool = False,
    preview: bool = True,
    preview_dir: Path = Path(".preview/qfn"),
) -> list[QfnAsset]:
    """Validate the full set, then write each footprint and its model.

    ``output_dir`` is the library folder. ``category`` is the `.pretty` directory relative
    to it. ``model_dir`` is the folder the `.step` files go into, and it defaults to
    ``<output_dir>/3dmodels``. ``model_path_pattern`` sets the model path each footprint
    holds.
    """
    output_dir = output_dir.resolve()
    category_path = Path(category)
    if category_path.is_absolute() or not category.endswith(".pretty"):
        raise ValueError("The category must be a relative .pretty directory")
    if not (output_dir / category_path).resolve().is_relative_to(output_dir):
        raise ValueError("The footprint category must stay inside the output folder")
    if preview_dir.resolve().is_relative_to(output_dir):
        raise ValueError("Preview artifacts must stay outside the output folder")
    footprint_dir = output_dir / category_path
    models = (
        Path(model_dir).resolve() if model_dir is not None else output_dir / DEFAULT_MODEL_DIRNAME
    )
    descriptions = load_qfn_descriptions(config)
    table = load_table()
    names = [asset_base_name(d, level) for d in descriptions.values() for level in d.densities]
    if len(set(names)) != len(names):
        raise ValueError("The descriptions produce duplicate footprint names")
    stems: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="qfn_") as scratch:
        scratch_dir = Path(scratch)
        assets = []
        model_paths: dict[str, Path] = {}
        for index, d in enumerate(descriptions.values()):
            body = _build_body(d)
            model_step = body.to_step_bytes(scratch_dir)
            model_path = scratch_dir / f"model_{index}.step"
            if not dry_run:
                model_path.write_bytes(model_step)
            for level in d.densities:
                asset = _build_asset_with_model(
                    d,
                    level,
                    table=table,
                    body=body,
                    model_step=model_step,
                    model_path_pattern=model_path_pattern,
                )
                assets.append(asset)
                model_paths[asset.name] = model_path
            # STEP payloads stay on disk between descriptions, not in a global cache.
            del model_step
            print(f"Built model {index + 1}/{len(descriptions)}: {d.key}", flush=True)
        if dry_run:
            print(f"Validated {len(assets)} QFN assets. No files written.")
            return assets
        models.mkdir(parents=True, exist_ok=True)
        for asset in assets:
            # Each footprint names its own model file, so each density gets a copy of the
            # one model built for its description.
            shutil.copyfile(model_paths[asset.name], models / f"{asset.name}{MODEL_EXTENSION}")
            path = write_footprint(asset.footprint, footprint_dir)
            stems[asset.name] = path.stem
            print(f"wrote: {path.name}")
    if preview:
        print(
            write_preview(
                assets,
                stems=stems,
                footprint_dir=footprint_dir,
                model_dir=models,
                preview_dir=preview_dir,
            )
        )
    return assets


def main(argv: Sequence[str] | None = None) -> int:
    """Run the reproducible packaged set or an explicit custom description file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--category", default=DEFAULT_CATEGORY)
    parser.add_argument("--model-dir", type=Path, default=None)
    parser.add_argument("--model-path-pattern", default=DEFAULT_MODEL_PATH_PATTERN)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-preview", action="store_true")
    parser.add_argument("--preview-dir", type=Path, default=Path(".preview/qfn"))
    args = parser.parse_args(argv)
    try:
        generate(
            args.config,
            output_dir=args.output_dir,
            category=args.category,
            model_dir=args.model_dir,
            model_path_pattern=args.model_path_pattern,
            dry_run=args.dry_run,
            preview=not args.no_preview,
            preview_dir=args.preview_dir,
        )
    except (ValueError, OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
