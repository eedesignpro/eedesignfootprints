"""Render a footprint in 3D, by placing it on a throwaway board and calling `kicad-cli`.

WHY A BOARD

**KiCad has no footprint 3D render.** `kicad-cli fp export` writes SVG and nothing else, and
`kicad-cli pcb render` is the only 3D path there is. So a footprint is placed on a one-part
board that lives for the length of the call and is never written anywhere durable.

The board is not a compromise. It shows the part as fabricated, with copper, solder mask and
real material colours, which no model viewer can show.

THE BOARD IS BUILT WITH `eedesigncore`, NOT WITH TEXT

`inject_footprint` places the footprint and `write_board` serialises. A hand-written
s-expression would be a second, worse implementation of a format `eedesigncore` already owns,
and it would drift from what KiCad accepts. `CLAUDE.md`, Architecture Principle 1.

MULTIPROCESSING

**A :class:`RenderJob` is a frozen dataclass and :func:`render` is a free function, so a job
pickles and a pool can run it.** Every job builds its own board in its own temporary
directory and shares nothing. `kicad-cli` is a separate process per call.

Nothing here holds a lock, a cache or a module-level handle.

THE MODEL POINTER RESOLVES THROUGH `-D`

A generated footprint points at its model through a path pattern, by default
`${EEDESIGNFOOTPRINTS_3DMODEL_DIR}/<stem>.step`. `pcb render` takes `--define-var`, so the
job passes that variable, set to its model folder, per call, and no environment variable is set. A
footprint built with another pattern names its own variables, and a job passes them in
``define``.

COLOURS COME FROM THE STACKUP, AS LITERAL HEX

A KiCad source audit, 2026-09-01, settles where each pipeline reads colour from:

- `pcb render` blends every dielectric layer, resolving a name through a compiled-in preset
  table, and falls back to the `3d_viewer.board` theme key.
- The STEP family reads **only** the dielectric layer explicitly typed ``core``. A prepreg
  layer is ignored, which is a real behavioural difference from the render.
- VRML blends every dielectric layer through its own separate table, forked from the
  render's and drifted from it.

**A literal ``#RRGGBB`` bypasses every preset table in all three pipelines.** That is why
the colours below are hex and not names such as ``FR4 natural``: a name resolves through
three different hardcoded tables that have already diverged, and a hex value does not
resolve at all.

The dielectric is typed ``core`` for the same reason. Typed anything else, the STEP export
silently loses the body colour while the render keeps it.

``--use-board-stackup-colors`` defaults to true, so the stackup wins. **Passing it false
crashes KiCad** with `bad_any_cast`, reproduced 2026-09-01, so it is not an escape hatch.

THE PRESET IS NOT OPTIONAL

`pcb render` defaults to ``--preset follow_plot_settings``, which reads
``pcbplotparams/layerselection`` from the board. **`eedesigncore` writes that field as all
zeros**, meaning no layers selected, so the render comes out as a bare black slab with no
solder mask and no pads. A hand-written board omits `pcbplotparams` and KiCad supplies its
own default instead, which is why a text template appeared to work and a built board did not.

``follow_pcb_editor`` ignores plot settings, so the render no longer depends on a field this
package does not set. Diagnosed 2026-09-01: the boards open correctly in PCBnew, and only
`pcb render` was affected.
"""

from __future__ import annotations

import json
import shutil
import string
import struct
import subprocess
import tempfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from eedesigncore import (
    Board,
    BoardGeneral,
    BoardLayer,
    BoardStackup,
    BoardStackupLayer,
    BoardStackupSubLayer,
    Footprint,
    LayerTypeToken,
    PcbLine,
    Setup,
    Stroke,
    inject_footprint,
    write_board,
)

from eedesignfootprints.output import MODEL_DIR_VARIABLE

__all__ = [
    "DEFAULT_CLI",
    "ExportJob",
    "ExportResult",
    "RenderJob",
    "RenderResult",
    "View",
    "base_colour_factor",
    "build_board",
    "export_glb",
    "recolour_glb",
    "render",
    "views_for",
]

DEFAULT_CLI = Path(r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe")
"""Where `kicad-cli` lives on this machine. A job may name another."""

BOARD_THICKNESS_MM = 0.4
"""Thinner than a real board, deliberately.

A 1.6 mm substrate under a 0.4 mm chip dominates the frame and the part becomes a detail on
a slab. The board is scenery here, not the subject.
"""

MARGIN_MM = 1.0
"""Board edge beyond the footprint extent."""

TIMEOUT_S = 300

LAYERS: tuple[tuple[int, str, LayerTypeToken, str | None], ...] = (
    (0, "F.Cu", "signal", None),
    (31, "B.Cu", "signal", None),
    (36, "B.SilkS", "user", "B.Silkscreen"),
    (37, "F.SilkS", "user", "F.Silkscreen"),
    (38, "B.Mask", "user", None),
    (39, "F.Mask", "user", None),
    (44, "Edge.Cuts", "user", None),
    (45, "Margin", "user", None),
    (46, "B.CrtYd", "user", "B.Courtyard"),
    (47, "F.CrtYd", "user", "F.Courtyard"),
    (48, "B.Fab", "user", None),
    (49, "F.Fab", "user", None),
)


class View(str, Enum):
    """A camera, and whether the part is present.

    ``PADS_TOP`` and ``PADS_ISO`` omit the 3D model rather than making it transparent.
    **`pcb render` has no transparency control.** Layer opacity lives in a saved appearance
    preset, and a preset lives in a project file, which a throwaway board does not have.
    Dropping the model answers the same question, which is what the copper looks like where
    the part sits.
    """

    ISO = "iso"
    TOP = "top"
    BOTTOM = "bottom"
    FRONT = "front"
    PADS_TOP = "pads_top"
    PADS_ISO = "pads_iso"

    @property
    def side(self) -> str:
        return "bottom" if self is View.BOTTOM else "top"

    @property
    def rotate(self) -> str:
        if self in (View.ISO, View.PADS_ISO):
            return "-60,0,-30"
        if self is View.FRONT:
            return "-90,0,0"
        return "0,0,0"

    @property
    def with_model(self) -> bool:
        return self not in (View.PADS_TOP, View.PADS_ISO)


def views_for(name: str) -> tuple[View, ...]:
    """A named set, so a caller states intent rather than assembling a list."""
    if name == "full":
        return tuple(View)
    if name == "review":
        return (View.ISO, View.TOP, View.PADS_TOP, View.BOTTOM)
    return (View.ISO,)


MASK_COLOUR = "#14332499"
"""KiCad's own default solder mask green, as literal hex.

`3d_viewer.soldermask_top` in a KiCad colour theme reads `rgba(20, 51, 36, 0.600)`.
Written as hex so no preset table is consulted, per the source audit.
"""

DIELECTRIC_COLOUR = "#6E734DF2"
"""KiCad's own default board body, as literal hex.

`3d_viewer.board` reads `rgba(110, 115, 77, 0.949)`, and the audit gives the compiled-in
fallback as `g_DefaultBoardBody = (0.43, 0.45, 0.30, 0.90)`. The two agree, so this is
the colour KiCad would use if it reached its own default.

**It does not reach it.** Without a stackup the substrate renders pure black, which is a
zero being read rather than a default being applied.
"""


def _stackup() -> BoardStackup:
    """The stackup, which is the only place a board colour can come from.

    The dielectric is typed ``core``. The STEP family reads that type alone, so a prepreg
    would render correctly and export colourless.
    """
    core = round(BOARD_THICKNESS_MM - 0.09, 3)

    def layer(
        name: str,
        kind: str,
        *,
        color: str | None = None,
        thickness: float | None = None,
        material: str | None = None,
        epsilon_r: float | None = None,
        loss_tangent: float | None = None,
    ) -> BoardStackupLayer:
        carries = color is not None or thickness is not None or material is not None
        sub_layers = (
            [
                BoardStackupSubLayer(
                    color=color,
                    thickness=thickness,
                    material=material,
                    epsilon_r=epsilon_r,
                    loss_tangent=loss_tangent,
                )
            ]
            if carries
            else []
        )
        return BoardStackupLayer(name=name, layer_type=kind, sublayers=sub_layers)

    return BoardStackup(
        layers=[
            layer("F.SilkS", "Top Silk Screen"),
            layer("F.Mask", "Top Solder Mask", color=MASK_COLOUR, thickness=0.01),
            layer("F.Cu", "copper", thickness=0.035),
            layer(
                "dielectric 1",
                "core",
                thickness=core,
                material="FR4",
                color=DIELECTRIC_COLOUR,
                epsilon_r=4.5,
                loss_tangent=0.02,
            ),
            layer("B.Cu", "copper", thickness=0.035),
            layer("B.Mask", "Bottom Solder Mask", color=MASK_COLOUR, thickness=0.01),
            layer("B.SilkS", "Bottom Silk Screen"),
        ],
        copper_finish="ENIG",
        dielectric_constraints=False,
    )


COPPER_COLOUR = "#BF9C3B"
"""KiCad's own default copper, `3d_viewer.copper` rgb(191, 156, 59)."""

SILKSCREEN_COLOUR = "#F0F0F0"
"""KiCad's own default silkscreen, `3d_viewer.silkscreen_top` rgb(240, 240, 240)."""

GLB_COLOURS: dict[str, str] = {
    "pad": COPPER_COLOUR,
    "via": COPPER_COLOUR,
    "track": COPPER_COLOUR,
    "zone": COPPER_COLOUR,
    "silkscreen": SILKSCREEN_COLOUR,
    "soldermask": MASK_COLOUR,
    "PCB": DIELECTRIC_COLOUR,
}
"""The colour each generated board mesh must carry, keyed by the layer token.

**The key is the token, not the whole mesh name.** KiCad names a board mesh
``<board stem>_<layer>``, so the same pad mesh is ``board_pad`` from `board.kicad_pcb` and
``one_pad`` from `one.kicad_pcb`. A table keyed on the full name matched nothing as soon as
the throwaway board was renamed, and the recolour silently did nothing. Found 2026-09-01,
by reading the exported material list rather than trusting the call.

A model's own materials are absent from this table on purpose. ``ceramic``, ``film``, and
``terminations`` carry no layer token, so they never match, which is what leaves the part
model's own colours intact.
"""


MESH_GROUPS: dict[str, str] = {
    "PCB": "board",
    "soldermask": "board",
    "silkscreen": "board",
    "pad": "pads",
    "via": "pads",
    "track": "pads",
    "zone": "pads",
}
"""The display group each board layer belongs to, keyed by the same token as `GLB_COLOURS`."""

DEFAULT_GROUP = "part"
"""Where a mesh with no layer token goes. A part model's mesh lands here."""

GROUP_FIELD = "partGroup"
"""The `extras` key that carries the group. glTF `extras` reaches three.js as `userData`."""


def group_of(mesh_name: str) -> str:
    """Which display group a mesh belongs to."""
    return MESH_GROUPS.get(mesh_name.rsplit("_", 1)[-1], DEFAULT_GROUP)


def _to_linear(channel: float) -> float:
    """Apply the sRGB electro-optical transfer function to one colour channel.

    IEC 61966-2-1. A viewer applies the inverse on the way to the screen, so a value put
    through this function displays as the sRGB value it came from.
    """
    if channel <= 0.04045:
        return channel / 12.92
    return float(((channel + 0.055) / 1.055) ** 2.4)


def base_colour_factor(colour: str) -> list[float]:
    """Turn ``#RRGGBB`` or ``#RRGGBBAA`` into the four floats glTF wants.

    **The three colour channels come out linear, and alpha does not.** glTF 2.0 defines
    ``baseColorFactor`` in linear space, and every colour here is written as an sRGB hex
    because that is what KiCad's theme file and its stackup both use.

    KiCad writes the sRGB value into that field unconverted. A spec-correct renderer, which
    includes three.js and FreeCAD, then treats an sRGB number as linear and the whole board
    displays washed out. The default board green arrives as ``175,181,146`` rather than
    ``110,115,77``.

    Converting here makes the file correct against the specification, which is what a
    browser viewer needs. The cost is that the numbers no longer match what KiCad's own
    exporter writes. Operator decision, 2026-09-01: correctness against the specification
    wins, because the target is a WebGL viewer.

    Alpha is a coverage fraction, not a colour, so no transfer function applies to it.
    """
    digits = colour.lstrip("#")
    # The length alone is not enough. "nonsense" is eight characters and int() then fails
    # with a message that names neither the argument nor the expected form.
    if len(digits) not in (6, 8) or any(c not in string.hexdigits for c in digits):
        raise ValueError(f"a colour must be #RRGGBB or #RRGGBBAA, not {colour!r}")
    channels = [int(digits[i : i + 2], 16) / 255.0 for i in range(0, len(digits), 2)]
    alpha = channels[3] if len(channels) == 4 else 1.0
    return [*(_to_linear(c) for c in channels[:3]), alpha]


def recolour_glb(path: Path, *, colours: dict[str, str] | None = None) -> dict[str, str]:
    """Rewrite each board material in a GLB to the colour it was asked for.

    WHY THIS EXISTS

    KiCad's glTF writer does not carry the stackup colours through faithfully, measured
    2026-09-01 against a board whose stackup named both colours as literal hex.

    - ``board_PCB`` arrives correct.
    - ``board_soldermask`` arrives multiplied by 0.8, so the green reads too dark.
    - ``board_pad`` arrives as flat ``0.5`` grey, losing the copper colour entirely.

    That last one is the visible defect: a viewer shows grey pads rather than gold. The
    same board renders and exports to VRML with the correct values, so this is specific to
    the glTF path, not to the stackup.

    Rewriting after the fact is safe and cheap. A GLB is a JSON chunk followed by a binary
    chunk, and every material lives in the JSON. This function never touches the binary
    chunk, so no vertex, index, or accessor changes. Only the JSON chunk is rebuilt, and it
    is re-padded to the 4-byte boundary the container requires.

    A mesh this function does not know is left alone, which is what keeps a part model's
    own materials intact.

    Returns the mesh name mapped to the colour applied, so a caller can report the change.
    """
    table = GLB_COLOURS if colours is None else colours
    raw = path.read_bytes()
    magic, _version, _total = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF":
        raise ValueError(f"{path} is not a GLB")

    chunks: list[tuple[bytes, bytes]] = []
    offset = 12
    while offset < len(raw):
        length, kind = struct.unpack_from("<I4s", raw, offset)
        chunks.append((kind, raw[offset + 8 : offset + 8 + length]))
        offset += 8 + length

    json_index = next(i for i, (kind, _) in enumerate(chunks) if kind == b"JSON")
    document = json.loads(chunks[json_index][1])

    # A material is reachable only through the primitive that uses it, so walk the meshes.
    applied: dict[str, str] = {}
    for mesh in document.get("meshes", []):
        name = mesh.get("name", "")
        # The layer token is the tail of `<board stem>_<layer>`. A part model's mesh has no
        # such token, so it falls through and keeps the colour its author gave it.
        colour = table.get(name.rsplit("_", 1)[-1])
        for primitive in mesh.get("primitives", []):
            index = primitive.get("material")
            if index is None:
                continue
            material = document["materials"][index]

            # THE GROUP IS STAMPED HERE, NOT DERIVED IN THE BROWSER.
            #
            # three.js names a mesh from the glTF *node*, and KiCad writes a node name of
            # `=>[0:1:1:7]` for a board layer. Only the *mesh* carries `board_pad`. A
            # viewer that split the name it was given therefore put every board layer in
            # the part group, and one checkbox hid the whole board. Found 2026-09-01.
            #
            # `extras` survives the loader and arrives as `userData`, so the decision is
            # made once, here, where the mesh name is the one KiCad wrote.
            material.setdefault("extras", {})[GROUP_FIELD] = group_of(name)

            if colour is None:
                continue
            factor = base_colour_factor(colour)
            material.setdefault("pbrMetallicRoughness", {})["baseColorFactor"] = factor
            material["alphaMode"] = "BLEND" if factor[3] < 1.0 else "OPAQUE"
            if factor[3] < 1.0:
                material["doubleSided"] = True
            applied[name] = colour

    chunks[json_index] = (b"JSON", _padded(json.dumps(document).encode("utf-8"), b" "))
    body = b"".join(struct.pack("<I4s", len(payload), kind) + payload for kind, payload in chunks)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body)
    return applied


def _padded(payload: bytes, filler: bytes) -> bytes:
    """Pad a GLB chunk to the 4-byte boundary the container requires."""
    remainder = -len(payload) % 4
    return payload + filler * remainder


def _extent_mm(footprint: Footprint) -> float:
    """Half-width of a square board that contains the footprint, with a margin.

    **A pad reaches half its size from its own centre, not a full size.** Adding the whole
    width produced a board about twice as wide as it needed to be, and the part became a
    speck on a slab. Corrected 2026-09-01, after a WebGL capture made the framing obvious.

    A drawing is measured from the origin, because a courtyard or a fabrication outline is
    already stated as absolute corner coordinates.
    """
    reach = 0.0
    for pad in footprint.pads:
        reach = max(
            reach,
            abs(pad.position[0]) + pad.size[0] / 2,
            abs(pad.position[1]) + pad.size[1] / 2,
        )
    for item in footprint.drawings:
        for point in (getattr(item, "start", None), getattr(item, "end", None)):
            if point is not None:
                reach = max(reach, abs(point[0]), abs(point[1]))
    return reach + MARGIN_MM


def build_board(footprint: Footprint, *, with_model: bool = True) -> Board:
    """A one-part board holding ``footprint`` at the origin, ready to serialise."""
    board = Board(
        generator="eedesignfootprints",
        generator_version="10.0",
        general=BoardGeneral(thickness=BOARD_THICKNESS_MM),
        layers=[
            BoardLayer(ordinal=n, canonical_name=name, layer_type=kind, user_name=user)
            for n, name, kind, user in LAYERS
        ],
        setup=Setup(stackup=_stackup(), pad_to_mask_clearance=0.0),
    )

    placed = footprint.model_copy(deep=True)
    if not with_model:
        placed.models = []

    half = _extent_mm(placed)
    corners = [(-half, -half), (half, -half), (half, half), (-half, half)]
    for start, end in zip(corners, corners[1:] + corners[:1], strict=True):
        board.drawings.append(
            PcbLine(start=start, end=end, layer="Edge.Cuts", stroke=Stroke(width=0.05))
        )

    inject_footprint(board, placed, at=(0.0, 0.0))
    return board


@dataclass(frozen=True)
class RenderJob:
    """One image to produce. Picklable, so a pool may carry it to a worker."""

    footprint: Path
    output: Path
    model_dir: Path
    view: View = View.ISO
    width: int = 1400
    height: int = 1000
    zoom: str = "0.9"
    cli: Path = DEFAULT_CLI
    define: dict[str, str] = field(default_factory=dict)

    def with_view(self, view: View, output: Path) -> RenderJob:
        """A sibling job for another camera. The dataclass is frozen, so this copies."""
        return RenderJob(
            footprint=self.footprint,
            output=output,
            model_dir=self.model_dir,
            view=view,
            width=self.width,
            height=self.height,
            zoom=self.zoom,
            cli=self.cli,
            define=dict(self.define),
        )


@dataclass(frozen=True)
class RenderResult:
    """What one job produced. ``error`` is None on success."""

    job: RenderJob
    output: Path | None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def render(job: RenderJob) -> RenderResult:
    """Produce one image. Safe to call from a worker process.

    Returns a result rather than raising, because a pool that loses one image should report
    it and keep the rest.
    """
    if not job.cli.is_file():
        return RenderResult(job, None, f"kicad-cli not found at {job.cli}")
    if not job.footprint.is_file():
        return RenderResult(job, None, f"footprint not found: {job.footprint}")

    define = {MODEL_DIR_VARIABLE: job.model_dir.as_posix(), **job.define}

    try:
        board = build_board(Footprint.from_file(job.footprint), with_model=job.view.with_model)
        with tempfile.TemporaryDirectory(prefix="eedesignfootprints_render_") as scratch:
            pcb = Path(scratch) / "one.kicad_pcb"
            pcb.write_text(write_board(board), encoding="utf-8")
            job.output.parent.mkdir(parents=True, exist_ok=True)

            command = [
                str(job.cli),
                "pcb",
                "render",
                str(pcb),
                "-o",
                str(job.output),
                "--width",
                str(job.width),
                "--height",
                str(job.height),
                "--side",
                job.view.side,
                "--rotate",
                job.view.rotate,
                "--zoom",
                job.zoom,
                "--quality",
                "basic",
                # Not optional. See "the preset is not optional" in the module docstring.
                "--preset",
                "follow_pcb_editor",
                "--background",
                "opaque",
            ]
            for key, value in define.items():
                command += ["-D", f"{key}={value}"]

            done = subprocess.run(command, capture_output=True, text=True, timeout=TIMEOUT_S)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return RenderResult(job, None, f"{type(exc).__name__}: {exc}")

    if done.returncode != 0 or not job.output.is_file():
        detail = (done.stderr or done.stdout or "").strip().splitlines()
        return RenderResult(job, None, detail[-1] if detail else f"rc={done.returncode}")

    return RenderResult(job, job.output)


@dataclass(frozen=True)
class ExportJob:
    """One GLB to produce. Picklable, so a pool may carry it to a worker."""

    footprint: Path
    output: Path
    model_dir: Path
    cli: Path = DEFAULT_CLI
    define: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ExportResult:
    """What one export produced. ``error`` is None on success."""

    job: ExportJob
    output: Path | None
    applied: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def export_glb(job: ExportJob) -> ExportResult:
    """Produce one GLB, then correct its colours. Safe to call from a worker process.

    The board carries the part model, so the GLB holds both the land pattern and the body.
    ``recolour_glb`` runs immediately after the export, because a caller has no reason to
    ever want the uncorrected file.

    Returns a result rather than raising, for the same reason ``render`` does.
    """
    if not job.cli.is_file():
        return ExportResult(job, None, error=f"kicad-cli not found at {job.cli}")
    if not job.footprint.is_file():
        return ExportResult(job, None, error=f"footprint not found: {job.footprint}")

    define = {MODEL_DIR_VARIABLE: job.model_dir.as_posix(), **job.define}

    try:
        board = build_board(Footprint.from_file(job.footprint), with_model=True)
        with tempfile.TemporaryDirectory(prefix="eedesignfootprints_export_") as scratch:
            pcb = Path(scratch) / "one.kicad_pcb"
            pcb.write_text(write_board(board), encoding="utf-8")
            job.output.parent.mkdir(parents=True, exist_ok=True)

            # THE EXPORT LANDS IN THE SCRATCH DIRECTORY, THEN MOVES.
            #
            # `pcb export glb` writes a fixed intermediate named `$tempfile$.glb` and
            # `$tempfile$.bin.tmp` beside its output. Two workers exporting into one
            # directory therefore fight over the same two names, and 15 of 16 exports
            # failed with "the process cannot access the file". Measured 2026-09-01.
            #
            # Giving each job its own directory removes the collision without serialising
            # the pool, which is the whole point of the job being picklable.
            staged = Path(scratch) / job.output.name
            command = [
                str(job.cli),
                "pcb",
                "export",
                "glb",
                str(pcb),
                "-o",
                str(staged),
                "--include-pads",
                "--include-silkscreen",
                "--include-soldermask",
                "--include-tracks",
                "--include-zones",
            ]
            for key, value in define.items():
                command += ["-D", f"{key}={value}"]

            done = subprocess.run(
                command, capture_output=True, text=True, timeout=TIMEOUT_S, cwd=scratch
            )
            if done.returncode != 0 or not staged.is_file():
                detail = (done.stderr or done.stdout or "").strip().splitlines()
                reason = detail[-1] if detail else f"rc={done.returncode}"
                return ExportResult(job, None, error=reason)
            shutil.move(str(staged), str(job.output))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return ExportResult(job, None, error=f"{type(exc).__name__}: {exc}")

    try:
        applied = recolour_glb(job.output)
    except (OSError, ValueError, KeyError, struct.error) as exc:
        return ExportResult(job, job.output, error=f"recolour failed: {type(exc).__name__}: {exc}")

    return ExportResult(job, job.output, applied=applied)
