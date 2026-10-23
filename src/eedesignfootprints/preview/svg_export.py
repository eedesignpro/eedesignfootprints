"""Render a footprint library to SVG through ``kicad-cli``.

Simpler than the symbol path. ``kicad-cli fp export svg`` takes a `.pretty` directory
directly and writes one SVG per footprint, so no wrapper file and no process pool is needed.
The symbol path wraps each symbol into a throwaway schematic because
``kicad-cli sym export svg`` has no font control. No such workaround applies here.

Two things about the footprint path cost a run if you do not know them.

- **The output directory is not created.** ``kicad-cli`` reports "Failed to create file" and
  still exits zero. This module creates the directory first and checks that an SVG appeared.
- **There is no ``--default-font``.** The footprint exporter has no font option at all, so a
  render uses whatever KiCad resolves. The symbol path passes a font and this one cannot.

**A preview never goes into a footprint folder.** The caller passes an output directory
under `.preview/`, and nothing here defaults to the library it rendered.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CLI_PATH = Path(r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe")

DEFAULT_LAYERS = ("F.Cu", "F.Mask", "F.Paste", "F.SilkS", "F.Fab", "F.CrtYd")
"""Every layer a generated footprint draws on. `kicad-cli` renders nothing without this."""

DEFAULT_HIDDEN_FIELDS = ("Reference", "Value")
"""Fields hidden before a preview render, because they set the frame and dwarf the part.

`kicad-cli` sizes an SVG to everything it draws, and it offers no option to omit a field.
The Reference and the Value are 1 mm text placed clear of the courtyard, and the Value holds
a full asset name with a 13-digit suffix. On a 1005 chip they take the frame from 1.9 mm
wide to 31.3 mm, measured 2026-08-31, so the land pattern renders at about three percent of
the image and a reviewer can see nothing.

Hiding them changes no library file. `render_library` stages a copy. Every field position
still reaches the reviewer through the gallery's facts table.
"""

HIDDEN_TEXT_SUBSTITUTIONS: tuple[str, ...] = ()
"""Text drawings dropped before a preview render. Empty by default.

**The fabrication-layer reference stays.** Operator ruling, 2026-08-31: it matters to a
review, so the render keeps it. A generator sizes that text to the body, which is where an
oversized designator gets fixed, not here.

The hook remains for a caller that needs it. Pass a substitution token such as
``"${VALUE}"`` to drop the drawing holding it.
"""

DEFAULT_MARGIN_FRACTION = 0.06
"""Margin added around a rendered footprint, as a fraction of its larger dimension."""

MINIMUM_MARGIN_MM = 0.10
"""Floor for the margin, so a very small part still gets a visible border."""

FOOTPRINT_EXTENSION = ".kicad_mod"
SVG_EXTENSION = ".svg"


@dataclass(frozen=True)
class SvgExtent:
    """What one rendered SVG covers, after the margin is added.

    ``content_*`` is the drawing. ``margin_mm`` sits on every side. A ruler places its zero
    at the content edge, so it measures the footprint rather than the border.
    """

    width_mm: float
    height_mm: float
    content_width_mm: float
    content_height_mm: float
    margin_mm: float


def add_margin(
    svg: Path,
    *,
    fraction: float = DEFAULT_MARGIN_FRACTION,
    minimum_mm: float = MINIMUM_MARGIN_MM,
) -> SvgExtent | None:
    """Widen an exported SVG's viewBox in place, and report what it now covers.

    **`kicad-cli` offers no margin, page-size or zoom option.** Its whole option list is
    output, layers, define-var, theme, footprint, four DNP and sketch switches, and
    black-and-white. Verified against KiCad 10.0.3 on 2026-08-31.

    It also sizes the viewBox from the path geometry without the full stroke, so the outer
    half of a courtyard line falls outside the viewport and renders clipped. Padding the
    displayed image cannot repair that, because the crop already happened.

    Widening the viewBox does repair it. The path data is complete and the viewBox only
    crops, so a larger viewBox reveals the clipped stroke and adds the border in one step.
    The margin is real millimeters, so a ruler stays exact.

    Returns:
        The new extent, or ``None`` when the file declares no readable size.
    """
    text = svg.read_text(encoding="utf-8")

    size = re.search(
        r'width="([0-9.]+)mm"\s+height="([0-9.]+)mm"\s+viewBox="'
        r"([-0-9.]+) ([-0-9.]+) ([0-9.]+) ([0-9.]+)\"",
        text,
    )
    if size is None:
        return None

    width, height, min_x, min_y, box_w, box_h = (float(g) for g in size.groups())
    margin = max(minimum_mm, max(box_w, box_h) * fraction)

    replacement = (
        f'width="{box_w + 2 * margin:.6f}mm" height="{box_h + 2 * margin:.6f}mm" '
        f'viewBox="{min_x - margin:.6f} {min_y - margin:.6f} '
        f'{box_w + 2 * margin:.6f} {box_h + 2 * margin:.6f}"'
    )
    svg.write_text(text[: size.start()] + replacement + text[size.end() :], encoding="utf-8")

    return SvgExtent(
        width_mm=box_w + 2 * margin,
        height_mm=box_h + 2 * margin,
        content_width_mm=box_w,
        content_height_mm=box_h,
        margin_mm=margin,
    )


class KicadCliNotFound(FileNotFoundError):
    """`kicad-cli` is neither on PATH nor at the default KiCad 10 install location."""


@dataclass
class RenderResult:
    """One footprint library rendered, or the failure that stopped it."""

    library: Path
    output_dir: Path
    svg_paths: list[Path] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    error: str | None = None
    extents: dict[str, SvgExtent] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.error is None and not self.missing


def find_kicad_cli() -> Path:
    """Return the path to ``kicad-cli``.

    Checks PATH first, then the default KiCad 10 install location on Windows.

    Raises:
        KicadCliNotFound: Neither location holds it.
    """
    found = shutil.which("kicad-cli")
    if found:
        return Path(found)
    if DEFAULT_CLI_PATH.is_file():
        return Path(DEFAULT_CLI_PATH)
    raise KicadCliNotFound(
        f"kicad-cli is not on PATH and not at {DEFAULT_CLI_PATH}. A preview render needs it."
    )


def stage_without_fields(
    library: Path,
    scratch_dir: Path,
    hidden_fields: Sequence[str],
    hidden_text: Sequence[str] = HIDDEN_TEXT_SUBSTITUTIONS,
) -> Path:
    """Copy every footprint in ``library`` into ``scratch_dir``, stripped for rendering.

    Two things are removed, and both only from the copy. A named field is hidden. A text
    drawing holding one of ``hidden_text`` is dropped, because a property rule does not
    reach a `fp_text` and KiCad substitutes it into something wider than the part.

    The copies exist only to be rendered. Nothing in ``library`` is touched, and the caller
    deletes the scratch directory.

    Returns:
        The staged directory, which takes the place of ``library`` in the render.
    """
    from eedesigncore import Footprint
    from eedesigncore.exceptions import KicadParseError
    from eedesigncore.mod import PcbText
    from pydantic import ValidationError

    staged = scratch_dir / library.name
    staged.mkdir(parents=True, exist_ok=True)
    wanted = set(hidden_fields)
    substitutions = tuple(hidden_text)

    for source in sorted(library.glob(f"*{FOOTPRINT_EXTENSION}")):
        target = staged / source.name
        try:
            footprint = Footprint.from_file(source)
        except (KicadParseError, OSError, ValidationError):
            # A file that will not parse still gets rendered, so `kicad-cli` reports on it
            # rather than the preview vanishing. Never log the exception detail here: a
            # ValidationError carries the input value untruncated. `CLAUDE.md`, Coding
            # Conventions.
            shutil.copyfile(source, target)
            continue

        for prop in footprint.properties:
            if prop.name in wanted:
                prop.visible = False

        footprint.drawings = [
            drawing
            for drawing in footprint.drawings
            if not (
                isinstance(drawing, PcbText)
                and any(token in drawing.content for token in substitutions)
            )
        ]
        footprint.to_file(target)

    return staged


def render_library(
    library: Path | str,
    output_dir: Path | str,
    *,
    layers: Sequence[str] = DEFAULT_LAYERS,
    hidden_fields: Sequence[str] = DEFAULT_HIDDEN_FIELDS,
    hidden_text: Sequence[str] = HIDDEN_TEXT_SUBSTITUTIONS,
    black_and_white: bool = False,
    kicad_cli: Path | None = None,
    define_vars: dict[str, str] | None = None,
    margin_fraction: float = DEFAULT_MARGIN_FRACTION,
) -> RenderResult:
    """Render every footprint in ``library`` to an SVG under ``output_dir``.

    Args:
        library: A `.pretty` directory, or one `.kicad_mod` file.
        output_dir: Where the SVGs land. Created if absent, which `kicad-cli` will not do.
        layers: The layers to draw. The default covers everything a generator writes.
        hidden_fields: Fields to hide before rendering. See `DEFAULT_HIDDEN_FIELDS` for why
            the Reference and the Value are hidden by default. Pass an empty sequence to
            render the footprint exactly as it sits on disk.
        black_and_white: Pass through to `kicad-cli`.
        kicad_cli: Override the resolved binary. A test passes one.
        define_vars: Project variables, for a model pointer such as
            ``EEDESIGNFOOTPRINTS_3DMODEL_DIR``.
        margin_fraction: Border added around each render, as a fraction of its larger
            dimension. This also recovers the stroke `kicad-cli` clips. See `add_margin`.

    Returns:
        A `RenderResult`. A footprint whose SVG never appeared is listed in ``missing``
        rather than raising, so one bad footprint does not hide the rest of the gallery.
    """
    library_path = Path(library)
    out = Path(output_dir)
    cli = Path(kicad_cli) if kicad_cli else find_kicad_cli()

    # Clear first. A renamed or removed footprint would otherwise leave its old SVG behind,
    # and the gallery would show a render of something that no longer exists.
    if out.exists():
        for stale in out.glob(f"*{SVG_EXTENSION}"):
            stale.unlink()

    # kicad-cli reports "Failed to create file" and still exits zero when this is absent.
    out.mkdir(parents=True, exist_ok=True)

    # The staged copy exists only for the render. The library is never modified.
    staging: tempfile.TemporaryDirectory[str] | None = None
    render_target = library_path
    if (hidden_fields or hidden_text) and library_path.is_dir():
        staging = tempfile.TemporaryDirectory(prefix="eedesignfootprints_preview_")
        render_target = stage_without_fields(
            library_path, Path(staging.name), hidden_fields, hidden_text
        )

    try:
        return _run_export(
            cli,
            render_target,
            library_path,
            out,
            layers=layers,
            black_and_white=black_and_white,
            define_vars=define_vars,
            margin_fraction=margin_fraction,
        )
    finally:
        if staging is not None:
            staging.cleanup()


def _run_export(
    cli: Path,
    render_target: Path,
    library_path: Path,
    out: Path,
    *,
    layers: Sequence[str],
    black_and_white: bool,
    define_vars: dict[str, str] | None,
    margin_fraction: float,
) -> RenderResult:
    """Invoke `kicad-cli` and check that every expected SVG appeared."""
    command = [
        str(cli),
        "fp",
        "export",
        "svg",
        "-o",
        str(out),
        "--layers",
        ",".join(layers),
    ]
    if black_and_white:
        command.append("--black-and-white")
    for key, value in (define_vars or {}).items():
        command += ["--define-var", f"{key}={value}"]
    # Render the staged copy. Report against the real library, so a caller sees its own
    # paths and never the scratch directory.
    command.append(str(render_target))

    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        return RenderResult(library_path, out, error=f"{cli} did not run: {exc}")

    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()[:500]
        return RenderResult(library_path, out, error=detail or "kicad-cli exited non-zero")

    expected = (
        [p.stem for p in sorted(library_path.glob(f"*{FOOTPRINT_EXTENSION}"))]
        if library_path.is_dir()
        else [library_path.stem]
    )
    svg_paths = []
    missing = []
    for stem in expected:
        candidate = out / f"{stem}{SVG_EXTENSION}"
        if candidate.is_file():
            svg_paths.append(candidate)
        else:
            missing.append(stem)

    # kicad-cli exits zero on a write failure, so the file check is the real test.
    error = None
    if missing and not svg_paths:
        error = (completed.stdout or "").strip()[:500] or "no SVG was written"

    # kicad-cli clips the outer half of a stroke and offers no margin option, so the
    # viewBox is widened here. See `add_margin`.
    extents = {}
    for svg in svg_paths:
        extent = add_margin(svg, fraction=margin_fraction)
        if extent is not None:
            extents[svg.stem] = extent

    return RenderResult(
        library_path,
        out,
        svg_paths=svg_paths,
        missing=missing,
        error=error,
        extents=extents,
    )
