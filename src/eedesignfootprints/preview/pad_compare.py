"""Overlay the F.Cu pads of a legacy footprint on a generated one, and tabulate the deltas.

WHY THIS IS ITS OWN GALLERY

`eedesignfootprints.preview.gallery` reviews one footprint at a time, and it renders every layer
through `kicad-cli`. That answers "is this footprint right". It cannot answer "how does this
footprint differ from the one we already ship", because two full renders side by side hide a
0.02 mm pad difference among the silkscreen, the fabrication outline and the courtyard.

This module answers the second question and nothing else. It draws copper and copper only,
two footprints in one coordinate frame, each at half opacity. Where the two agree the colors
mix evenly. Where they disagree one color shows through alone, and that edge is the finding.

THE DRAWING IS NOT A RENDER

`kicad-cli` is not involved. Every pad is drawn from its parsed position, size, angle and
corner radius. That matters for a comparison: the two footprints must share one coordinate
frame and one scale exactly, and two independent `kicad-cli` exports do not.

KiCad and SVG both grow Y downward, so a pad position maps straight through with no flip.

**A comparison gallery never goes into a footprint folder.**
"""

from __future__ import annotations

import html
import math
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from eedesigncore import Footprint
from eedesigncore.mod import Pad

COPPER_LAYER = "F.Cu"
"""The one layer this comparison reads. A pad reaches it directly or through a wildcard."""

LEGACY_COLOR = "#d62728"
KICAD_COLOR = "#1f77b4"
GENERATED_COLOR = "#2ca02c"
OVERLAY_OPACITY = 0.5

REFERENCE_COLORS = {"legacy": LEGACY_COLOR, "kicad": KICAD_COLOR}
"""One color per reference library. Generated copper is always green.

A card overlays exactly two footprints, never three. Three half-opacity fills give a color
no reader can decompose, so the KiCad reference gets its own card rather than a third layer.
"""

MARGIN_MM = 0.35
"""Blank space around the union bounding box, so a pad edge never touches the frame."""

MATCH_TOLERANCE_MM = 5e-4
"""Below this a difference is rounding, not a real disagreement.

A `.kicad_mod` carries six decimal places, and this package rounds once at the write. Half a
micron is a decade below anything a fabricator can hold.
"""

APPROXIMATED_SHAPES = ("custom", "trapezoid", "roundrect_chamfered", "chamfered_rect")
"""Shapes this module draws as their bounding rectangle. The card says so when it happens."""

DEGENERATE_PAD_MM = 0.05
"""A pad with a side below this is a conversion artifact, not copper.

The Altium import left zero-size anchor pads behind. `RESC1005_CFGA` carries a `custom` pad
sized 0.000001 by 0.000001 mm, and `RESC0603L_CFGA` carries a 0.0254 mm circle. Neither can
be fabricated, and both drag the bounding box and the copper area away from the truth.

The threshold sits at 0.05 mm, which is half the smallest real pad dimension in either
library. A dropped pad is counted and reported, never removed in silence.
"""

TWO_TERMINAL = 2
"""How many distinct pad numbers a chip resistor has."""


@dataclass(frozen=True)
class PadOutline:
    """One copper pad, reduced to what it takes to draw and to measure it."""

    number: str
    center_x_mm: float
    center_y_mm: float
    width_mm: float
    height_mm: float
    angle_deg: float
    corner_radius_mm: float
    shape: str
    approximated: bool

    @property
    def area_mm2(self) -> float:
        """Area of the pad, with the four corner cut-outs removed for a rounded shape.

        A rectangle is width times height. Each rounded corner removes the difference
        between a square of side ``r`` and a quarter disc of radius ``r``.
        """
        radius = min(self.corner_radius_mm, self.width_mm / 2, self.height_mm / 2)
        return self.width_mm * self.height_mm - (4 - math.pi) * radius**2

    def bounds(self) -> tuple[float, float, float, float]:
        """Axis-aligned bounds as ``(min_x, min_y, max_x, max_y)``, rotation included."""
        half_w = self.width_mm / 2
        half_h = self.height_mm / 2
        radians = math.radians(self.angle_deg)
        cos_a = abs(math.cos(radians))
        sin_a = abs(math.sin(radians))
        extent_x = half_w * cos_a + half_h * sin_a
        extent_y = half_w * sin_a + half_h * cos_a
        return (
            self.center_x_mm - extent_x,
            self.center_y_mm - extent_y,
            self.center_x_mm + extent_x,
            self.center_y_mm + extent_y,
        )


@dataclass(frozen=True)
class PadMetrics:
    """The measurements a reviewer compares between two land patterns.

    A field is ``None`` when the footprint cannot answer it. ``pad_width_mm`` is ``None``
    when the pads are not all one size, and the pitch and the gap are ``None`` unless the
    footprint holds exactly two pads.

    ``separation_axis`` names the axis the two pads sit apart on. A chip resistor separates
    along X, but the legacy library holds a two-pad part that separates along Y, and
    measuring its gap along X returns a negative number that means nothing.
    """

    pad_count: int
    terminal_count: int
    pad_width_mm: float | None
    pad_height_mm: float | None
    corner_radius_mm: float | None
    pitch_mm: float | None
    gap_mm: float | None
    separation_axis: str
    span_x_mm: float
    span_y_mm: float
    copper_area_mm2: float
    shapes: str


def _reaches_copper(pad: Pad) -> bool:
    """True when the pad puts metal on the front copper layer.

    A pad names its layers explicitly, or names a wildcard such as ``*.Cu``. Both reach
    front copper, and a comparison that read only the literal string would drop every
    through-hole pad in the legacy library.
    """
    for layer in pad.layers:
        if layer == COPPER_LAYER or layer == "*.Cu":
            return True
        if layer.startswith("*.") and layer.endswith(".Cu"):
            return True
    return False


def pad_outlines(footprint: Footprint, *, drop_degenerate: bool = True) -> list[PadOutline]:
    """Extract every front-copper pad from ``footprint``, in file order.

    ``drop_degenerate`` removes a pad smaller than :data:`DEGENERATE_PAD_MM` on either side.
    Those are Altium conversion anchors and they are not copper. Pass ``False`` to see the
    file exactly as it is.
    """
    outlines: list[PadOutline] = []

    for pad in footprint.pads:
        if not _reaches_copper(pad):
            continue

        shape = str(getattr(pad.shape, "value", pad.shape))
        width_mm, height_mm = pad.size

        if drop_degenerate and min(width_mm, height_mm) < DEGENERATE_PAD_MM:
            continue

        if shape == "circle":
            height_mm = width_mm if height_mm == 0 else height_mm
            radius_mm = min(width_mm, height_mm) / 2
        elif shape == "oval":
            radius_mm = min(width_mm, height_mm) / 2
        elif shape == "roundrect":
            ratio = pad.roundrect_rratio if pad.roundrect_rratio is not None else 0.0
            radius_mm = ratio * min(width_mm, height_mm)
        else:
            radius_mm = 0.0

        outlines.append(
            PadOutline(
                number=pad.number,
                center_x_mm=pad.position[0],
                center_y_mm=pad.position[1],
                width_mm=width_mm,
                height_mm=height_mm,
                angle_deg=pad.angle,
                corner_radius_mm=radius_mm,
                shape=shape,
                approximated=shape in APPROXIMATED_SHAPES,
            )
        )

    return outlines


def _uniform(values: Sequence[float]) -> float | None:
    """Return the shared value, or ``None`` when the values differ."""
    if not values:
        return None
    first = values[0]
    if all(abs(value - first) <= MATCH_TOLERANCE_MM for value in values):
        return first
    return None


def measure(outlines: Sequence[PadOutline]) -> PadMetrics:
    """Reduce a set of pads to the metrics a land pattern review compares."""
    if not outlines:
        return PadMetrics(
            pad_count=0,
            terminal_count=0,
            pad_width_mm=None,
            pad_height_mm=None,
            corner_radius_mm=None,
            pitch_mm=None,
            gap_mm=None,
            separation_axis="none",
            span_x_mm=0.0,
            span_y_mm=0.0,
            copper_area_mm2=0.0,
            shapes="",
        )

    bounds = [outline.bounds() for outline in outlines]
    min_x = min(b[0] for b in bounds)
    min_y = min(b[1] for b in bounds)
    max_x = max(b[2] for b in bounds)
    max_y = max(b[3] for b in bounds)

    pitch_mm: float | None = None
    gap_mm: float | None = None
    separation_axis = "none"

    # A two-pad chip is the case this comparison exists for, and it is the only case where
    # a pitch and an inner gap are unambiguous. Anything else leaves both unanswered.
    #
    # The axis is measured, not assumed. Whichever axis the two centers sit further apart on
    # is the one the pads separate along.
    if len(outlines) == 2:
        first, second = outlines
        apart_x = abs(second.center_x_mm - first.center_x_mm)
        apart_y = abs(second.center_y_mm - first.center_y_mm)

        if apart_x >= apart_y:
            separation_axis = "X"
            low, high = sorted(outlines, key=lambda o: o.center_x_mm)
            pitch_mm = high.center_x_mm - low.center_x_mm
            gap_mm = high.bounds()[0] - low.bounds()[2]
        else:
            separation_axis = "Y"
            low, high = sorted(outlines, key=lambda o: o.center_y_mm)
            pitch_mm = high.center_y_mm - low.center_y_mm
            gap_mm = high.bounds()[1] - low.bounds()[3]

    return PadMetrics(
        pad_count=len(outlines),
        terminal_count=len({o.number for o in outlines}),
        pad_width_mm=_uniform([o.width_mm for o in outlines]),
        pad_height_mm=_uniform([o.height_mm for o in outlines]),
        corner_radius_mm=_uniform([o.corner_radius_mm for o in outlines]),
        pitch_mm=pitch_mm,
        gap_mm=gap_mm,
        separation_axis=separation_axis,
        span_x_mm=max_x - min_x,
        span_y_mm=max_y - min_y,
        copper_area_mm2=sum(o.area_mm2 for o in outlines),
        shapes=", ".join(sorted({o.shape for o in outlines})),
    )


@dataclass(frozen=True)
class Delta:
    """One measured row of the comparison table."""

    label: str
    unit: str
    legacy: float | str | int | None
    generated: float | str | int | None

    @property
    def difference(self) -> float | None:
        """Generated minus legacy, or ``None`` when either side is not a number."""
        legacy_is_number = isinstance(self.legacy, int | float)
        generated_is_number = isinstance(self.generated, int | float)
        if legacy_is_number and generated_is_number:
            return float(self.generated) - float(self.legacy)  # type: ignore[arg-type]
        return None

    @property
    def matches(self) -> bool | None:
        """True when the two sides agree. ``None`` when either side is missing."""
        if self.legacy is None or self.generated is None:
            return None
        difference = self.difference
        if difference is None:
            return self.legacy == self.generated
        return abs(difference) < MATCH_TOLERANCE_MM


@dataclass(frozen=True)
class Comparison:
    """One legacy footprint set against one generated footprint."""

    case_size: str
    generated_name: str
    legacy_name: str
    generated_pads: tuple[PadOutline, ...]
    legacy_pads: tuple[PadOutline, ...]
    generated_metrics: PadMetrics
    legacy_metrics: PadMetrics
    notes: tuple[str, ...] = ()
    reference_kind: str = "legacy"
    """Which library the reference footprint came from. Keys :data:`REFERENCE_COLORS`."""

    @property
    def reference_color(self) -> str:
        return REFERENCE_COLORS.get(self.reference_kind, LEGACY_COLOR)

    @property
    def deltas(self) -> list[Delta]:
        """Every comparable metric, in review order."""
        legacy = self.legacy_metrics
        generated = self.generated_metrics
        return [
            Delta("Pad count", "", legacy.pad_count, generated.pad_count),
            Delta("Terminal count", "", legacy.terminal_count, generated.terminal_count),
            Delta("Pad shape", "", legacy.shapes, generated.shapes),
            Delta("Pad width, X", "mm", legacy.pad_width_mm, generated.pad_width_mm),
            Delta("Pad height, Y", "mm", legacy.pad_height_mm, generated.pad_height_mm),
            Delta("Corner radius", "mm", legacy.corner_radius_mm, generated.corner_radius_mm),
            Delta("Pad separation axis", "", legacy.separation_axis, generated.separation_axis),
            Delta("Pitch, center to center", "mm", legacy.pitch_mm, generated.pitch_mm),
            Delta("Inner gap, G", "mm", legacy.gap_mm, generated.gap_mm),
            Delta("Land span, Z", "mm", legacy.span_x_mm, generated.span_x_mm),
            Delta("Land extent, Y", "mm", legacy.span_y_mm, generated.span_y_mm),
            Delta("Copper area", "mm2", legacy.copper_area_mm2, generated.copper_area_mm2),
        ]

    @property
    def mismatch_count(self) -> int:
        return sum(1 for delta in self.deltas if delta.matches is False)


def _pad_svg(outline: PadOutline, color: str) -> str:
    """One pad as an SVG element, positioned and rotated in millimeters."""
    x = outline.center_x_mm - outline.width_mm / 2
    y = outline.center_y_mm - outline.height_mm / 2
    radius = min(outline.corner_radius_mm, outline.width_mm / 2, outline.height_mm / 2)

    transform = ""
    if outline.angle_deg:
        # KiCad rotates a pad counter-clockwise about its own center. SVG rotates clockwise,
        # so the angle is negated.
        transform = (
            f' transform="rotate({-outline.angle_deg:.6g} '
            f'{outline.center_x_mm:.6g} {outline.center_y_mm:.6g})"'
        )

    return (
        f'<rect x="{x:.6g}" y="{y:.6g}" '
        f'width="{outline.width_mm:.6g}" height="{outline.height_mm:.6g}" '
        f'rx="{radius:.6g}" ry="{radius:.6g}" fill="{color}" '
        f'fill-opacity="{OVERLAY_OPACITY}" stroke="{color}" stroke-width="0.012" '
        f'stroke-opacity="0.85"{transform}/>'
    )


def overlay_svg(comparison: Comparison) -> str:
    """Draw both pad sets in one frame, legacy under generated.

    Both carry the same opacity, so an agreed region reads as one blended color and a
    disagreed region reads as one pure color. That is the whole diagnostic.
    """
    outlines = list(comparison.legacy_pads) + list(comparison.generated_pads)

    if outlines:
        bounds = [o.bounds() for o in outlines]
        min_x = min(b[0] for b in bounds) - MARGIN_MM
        min_y = min(b[1] for b in bounds) - MARGIN_MM
        max_x = max(b[2] for b in bounds) + MARGIN_MM
        max_y = max(b[3] for b in bounds) + MARGIN_MM
    else:
        min_x, min_y, max_x, max_y = -1.0, -1.0, 1.0, 1.0

    width_mm = max_x - min_x
    height_mm = max_y - min_y

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="overlay" '
        f'viewBox="{min_x:.6g} {min_y:.6g} {width_mm:.6g} {height_mm:.6g}" '
        f'preserveAspectRatio="xMidYMid meet">'
    ]

    # A 1 mm grid gives the eye a scale without a ruler, and the origin cross states where
    # the footprint anchor sits. Both are drawn under the copper.
    parts.append('<g class="grid" fill="none" stroke-width="0.006">')
    for step in range(math.floor(min_x), math.ceil(max_x) + 1):
        parts.append(f'<line x1="{step}" y1="{min_y:.6g}" x2="{step}" y2="{max_y:.6g}"/>')
    for step in range(math.floor(min_y), math.ceil(max_y) + 1):
        parts.append(f'<line x1="{min_x:.6g}" y1="{step}" x2="{max_x:.6g}" y2="{step}"/>')
    parts.append("</g>")

    parts.append(
        f'<g class="axis" fill="none" stroke-width="0.014">'
        f'<line x1="{min_x:.6g}" y1="0" x2="{max_x:.6g}" y2="0"/>'
        f'<line x1="0" y1="{min_y:.6g}" x2="0" y2="{max_y:.6g}"/>'
        f"</g>"
    )

    reference_color = comparison.reference_color
    for outline in comparison.legacy_pads:
        parts.append(_pad_svg(outline, reference_color))
    for outline in comparison.generated_pads:
        parts.append(_pad_svg(outline, GENERATED_COLOR))

    # The pad number, legacy above the center and generated below it. A three-terminal
    # footprint filed under a chip resistor name reads as "2" and "3" here, at a glance.
    # One reached the gallery before these labels existed.
    span = max(width_mm, height_mm)
    font_mm = span * 0.05
    for outlines_set, color, offset in (
        (comparison.legacy_pads, reference_color, -font_mm * 0.3),
        (comparison.generated_pads, GENERATED_COLOR, font_mm * 1.2),
    ):
        for outline in outlines_set:
            parts.append(
                f'<text x="{outline.center_x_mm:.6g}" '
                f'y="{outline.center_y_mm + offset:.6g}" '
                f'font-size="{font_mm:.6g}" fill="{color}" text-anchor="middle" '
                f'font-family="ui-monospace, Consolas, monospace">'
                f"{html.escape(outline.number)}</text>"
            )

    parts.append("</svg>")
    return "".join(parts)


@dataclass
class ComparisonGallery:
    """Every comparison, grouped by case size, plus the run facts a reader needs."""

    comparisons: list[Comparison] = field(default_factory=list)
    legacy_dir: str = ""
    generated_dir: str = ""
    reference_kind: str = "legacy"
    reference_dirs: dict[str, str] = field(default_factory=dict)
    unpaired_legacy: list[str] = field(default_factory=list)
    unpaired_generated: list[str] = field(default_factory=list)
    excluded_legacy: list[tuple[str, str]] = field(default_factory=list)
    """Legacy footprints set aside before pairing, each with the reason."""


def _fmt(value: float | str | int | None, unit: str) -> str:
    if value is None:
        return "&mdash;"
    if isinstance(value, str):
        return html.escape(value) if value else "&mdash;"
    if isinstance(value, int):
        return str(value)
    suffix = f" {unit}" if unit else ""
    return f"{value:.4f}{suffix}"


def _delta_cell(delta: Delta) -> str:
    difference = delta.difference
    if difference is None:
        if delta.matches is None:
            return '<td class="d-na">&mdash;</td>'
        return f'<td class="{"d-ok" if delta.matches else "d-bad"}">&mdash;</td>'
    css = "d-ok" if abs(difference) < MATCH_TOLERANCE_MM else "d-bad"
    sign = "+" if difference > 0 else ""
    return f'<td class="{css}">{sign}{difference:.4f}</td>'


def _comparison_html(comparison: Comparison) -> str:
    color = comparison.reference_color
    reference_swatch = f"background:{color};outline:1px solid {color}"
    reference_label = (
        f"{html.escape(comparison.legacy_name)} <em>{html.escape(comparison.reference_kind)}</em>"
    )
    rows: list[str] = []
    for delta in comparison.deltas:
        rows.append(
            "<tr>"
            f"<th>{html.escape(delta.label)}</th>"
            f"<td>{_fmt(delta.legacy, delta.unit)}</td>"
            f"<td>{_fmt(delta.generated, delta.unit)}</td>"
            f"{_delta_cell(delta)}"
            "</tr>"
        )

    notes = ""
    if comparison.notes:
        items = "".join(f"<li>{html.escape(note)}</li>" for note in comparison.notes)
        notes = f'<ul class="notes">{items}</ul>'

    verdict_class = "clean" if comparison.mismatch_count == 0 else "differs"
    verdict = (
        "identical copper"
        if comparison.mismatch_count == 0
        else f"{comparison.mismatch_count} metric(s) differ"
    )

    return f"""
    <section class="card">
      <header>
        <h3>{html.escape(comparison.generated_name)}</h3>
        <span class="badge {verdict_class}">{verdict}</span>
      </header>
      <div class="pair">
        <span class="swatch" style="{reference_swatch}"></span>{reference_label}
        <span class="sep">vs</span>
        <span class="swatch generated"></span>{html.escape(comparison.generated_name)}
      </div>
      <div class="figure">{overlay_svg(comparison)}</div>
      {notes}
      <table class="deltas">
        <thead>
          <tr><th>Metric</th><th>Legacy</th><th>Generated</th><th>Delta</th></tr>
        </thead>
        <tbody>{"".join(rows)}</tbody>
      </table>
    </section>"""


_STYLE = """
:root {
  --bg: #f7f7f8; --fg: #1c1c1e; --panel: #ffffff; --line: #d8d8dc;
  --muted: #6b6b70; --grid: #d0d0d6; --axis: #9a9aa2;
  --ok: #1a7f37; --bad: #b32020; --ok-bg: #e8f5eb; --bad-bg: #fdeaea;
}
:root:not([data-theme="light"]) { }
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #16171a; --fg: #e8e8ea; --panel: #202126; --line: #34353b;
    --muted: #9a9aa2; --grid: #34353b; --axis: #5a5b62;
    --ok: #4ec26f; --bad: #ef6a6a; --ok-bg: #1c2c21; --bad-bg: #33201f;
  }
}
:root[data-theme="dark"] {
  --bg: #16171a; --fg: #e8e8ea; --panel: #202126; --line: #34353b;
  --muted: #9a9aa2; --grid: #34353b; --axis: #5a5b62;
  --ok: #4ec26f; --bad: #ef6a6a; --ok-bg: #1c2c21; --bad-bg: #33201f;
}
* { box-sizing: border-box; }
body {
  margin: 0; padding: 24px; background: var(--bg); color: var(--fg);
  font: 14px/1.5 "Segoe UI", system-ui, sans-serif;
}
h1 { font-size: 20px; margin: 0 0 4px; }
h2 { font-size: 16px; margin: 32px 0 12px; padding-bottom: 6px;
     border-bottom: 1px solid var(--line); }
h3 { font-size: 14px; margin: 0; font-family: ui-monospace, Consolas, monospace; }
.sub { color: var(--muted); margin: 0 0 8px; }
.legend { display: flex; gap: 20px; align-items: center; flex-wrap: wrap;
          background: var(--panel); border: 1px solid var(--line);
          border-radius: 8px; padding: 10px 14px; margin: 14px 0 4px; }
.swatch { display: inline-block; width: 14px; height: 14px; border-radius: 3px;
          vertical-align: -2px; margin-right: 6px; }
.swatch.legacy { background: #d62728; opacity: 0.5; outline: 1px solid #d62728; }
.swatch.kicad { background: #1f77b4; opacity: 0.5; outline: 1px solid #1f77b4; }
.swatch.generated { background: #2ca02c; opacity: 0.5; outline: 1px solid #2ca02c; }
.pair em { font-style: normal; opacity: 0.65; }
.grid-cards { display: grid; gap: 16px;
              grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); }
.card { background: var(--panel); border: 1px solid var(--line);
        border-radius: 10px; padding: 14px; }
.card header { display: flex; justify-content: space-between; align-items: center;
               gap: 10px; margin-bottom: 6px; }
.badge { font-size: 11px; padding: 2px 8px; border-radius: 999px; white-space: nowrap; }
.badge.clean { background: var(--ok-bg); color: var(--ok); }
.badge.differs { background: var(--bad-bg); color: var(--bad); }
.pair { font-size: 12px; color: var(--muted); margin-bottom: 10px;
        font-family: ui-monospace, Consolas, monospace; }
.pair .sep { margin: 0 8px; }
.figure { background: var(--bg); border: 1px solid var(--line); border-radius: 6px;
          padding: 8px; margin-bottom: 10px; }
svg.overlay { display: block; width: 100%; height: 210px; }
svg.overlay .grid { stroke: var(--grid); }
svg.overlay .axis { stroke: var(--axis); }
table { border-collapse: collapse; width: 100%; font-size: 12px; }
table.deltas th, table.deltas td { padding: 3px 6px; text-align: right;
                                   border-bottom: 1px solid var(--line); }
table.deltas thead th { text-align: right; color: var(--muted); font-weight: 600; }
table.deltas thead th:first-child, table.deltas tbody th { text-align: left;
                                   font-weight: 500; white-space: nowrap; }
td.d-ok { color: var(--ok); }
td.d-bad { color: var(--bad); font-weight: 600; }
td.d-na { color: var(--muted); }
.notes { margin: 0 0 10px; padding-left: 18px; font-size: 12px; color: var(--muted); }
.unpaired { background: var(--panel); border: 1px solid var(--line); border-radius: 8px;
            padding: 12px 16px; font-size: 12px; }
.unpaired code { font-family: ui-monospace, Consolas, monospace; }
table.excluded { margin-top: 6px; }
table.excluded td { padding: 3px 10px 3px 0; border-bottom: 1px solid var(--line);
                    text-align: left; }
"""


def render_comparison_gallery(gallery: ComparisonGallery, out_path: Path) -> Path:
    """Write the comparison gallery as one self-contained HTML file.

    Every SVG is inline, so the file opens from ``file://`` with nothing beside it.
    """
    by_size: dict[str, list[Comparison]] = {}
    for comparison in gallery.comparisons:
        by_size.setdefault(comparison.case_size, []).append(comparison)

    sections: list[str] = []
    for case_size in sorted(by_size):
        cards = "".join(_comparison_html(c) for c in by_size[case_size])
        sections.append(f'<h2>{html.escape(case_size)}</h2><div class="grid-cards">{cards}</div>')

    unpaired = ""
    if gallery.unpaired_legacy or gallery.unpaired_generated or gallery.excluded_legacy:
        blocks: list[str] = []
        if gallery.excluded_legacy:
            rows = "".join(
                f"<tr><td><code>{html.escape(name)}</code></td><td>{html.escape(reason)}</td></tr>"
                for name, reason in gallery.excluded_legacy
            )
            blocks.append(
                "<p><strong>Legacy, not comparable:</strong> a chip resistor has two "
                "terminals, and these do not.</p>"
                f'<table class="excluded">{rows}</table>'
            )
        if gallery.unpaired_generated:
            names = ", ".join(f"<code>{html.escape(n)}</code>" for n in gallery.unpaired_generated)
            blocks.append(f"<p><strong>Generated, no legacy match:</strong> {names}</p>")
        if gallery.unpaired_legacy:
            names = ", ".join(f"<code>{html.escape(n)}</code>" for n in gallery.unpaired_legacy)
            blocks.append(f"<p><strong>Legacy, no generated match:</strong> {names}</p>")
        unpaired = f'<h2>Unpaired</h2><div class="unpaired">{"".join(blocks)}</div>'

    total = len(gallery.comparisons)
    clean = sum(1 for c in gallery.comparisons if c.mismatch_count == 0)

    dirs = gallery.reference_dirs or {"legacy": gallery.legacy_dir}
    source_lines = [
        f'<p class="sub">{html.escape(kind)}: <code>{html.escape(path)}</code></p>'
        for kind, path in dirs.items()
    ]
    source_lines.append(
        f'<p class="sub">generated: <code>{html.escape(gallery.generated_dir)}</code></p>'
    )
    sources = "\n".join(source_lines)

    body = f"""<title>Legacy and generated pad comparison</title>
<h1>Legacy and generated pad comparison</h1>
<p class="sub">F.Cu pads only. {total} comparison(s), {clean} with identical copper.</p>
{sources}
<div class="legend">
  <span><span class="swatch legacy"></span>legacy, 50 percent</span>
  <span><span class="swatch kicad"></span>KiCad, 50 percent</span>
  <span><span class="swatch generated"></span>generated, 50 percent</span>
  <span>Grid 1 mm. A number is the pad number. Delta is generated minus reference.</span>
</div>
{"".join(sections)}
{unpaired}
"""

    document = (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<style>{_STYLE}</style>\n</head>\n<body>\n{body}\n</body>\n</html>\n"
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(document, encoding="utf-8")
    return out_path


# ---------------------------------------------------------------------------
# Reading two libraries and pairing them
# ---------------------------------------------------------------------------

CHIP_PREFIX = "RESC"
"""The one family this comparison covers. A resistor array or a pot is a different problem."""

GENERATOR_TOOL = "eedesignfootprints"
"""The ``generator`` value in the file header of a footprint this package generated.

The output folder can hold footprints from other sources. A comparison that swept the whole
folder would set a hand-built footprint against a legacy one and label the result
"generated", which is false. Every footprint this package writes carries this value in its
header, so the test is exact.
"""

NAME_PATTERN = re.compile(
    r"^(?P<prefix>[A-Z]+)(?P<plane>\d+)(?:X(?P<height>\d+))?(?P<letter>[LNM]?)(?P<rest>.*)$"
)
"""The IPC convention: a family prefix, a plane code, an optional height, a level letter."""

KICAD_NAME_PATTERN = re.compile(
    r"^R_(?P<imperial>\d{4})_(?P<plane>\d{3,4})Metric(?:_(?P<rest>.+))?$"
)
"""KiCad's own convention, as used throughout `Resistor_SMD.pretty`.

`R_0402_1005Metric` names the imperial code first and the metric code second. It carries no
land protrusion letter, because KiCad ships one land pattern per size at IPC nominal, and it
puts every deviation in a trailing tag such as `_HandSolder` or `_Pad0.72x0.64mm`.

A KiCad name is normalised onto :data:`CHIP_PREFIX` so it groups with every other library by
case size. Its trailing tag becomes the variant, so `_HandSolder` is filtered out by the
same rule that drops a vendor one-off from the legacy library.
"""

STANDARD_PLANE_DIGITS = 4
"""An IPC plane code is four digits. A legacy name with any other count is flagged."""


@dataclass(frozen=True)
class ParsedName:
    """What a footprint name states about its package, as far as the name can be trusted."""

    raw: str
    prefix: str
    plane_code: str
    height_code: str | None
    letter: str
    variant: str

    @property
    def is_standard_plane(self) -> bool:
        return len(self.plane_code) == STANDARD_PLANE_DIGITS

    @property
    def label(self) -> str:
        return f"{self.prefix}{self.plane_code}"


def parse_name(name: str) -> ParsedName | None:
    """Split a footprint name into its package fields. ``None`` when it does not fit.

    Two conventions are recognised. KiCad's is tried first, because `R_0402_1005Metric`
    also matches the IPC pattern and would otherwise be read as family `R` with plane code
    `0402`, which is the imperial code rather than the metric one. That would file KiCad's
    0402 alongside a 01005 and compare the wrong parts.
    """
    kicad = KICAD_NAME_PATTERN.match(name)
    if kicad is not None:
        return ParsedName(
            raw=name,
            prefix=CHIP_PREFIX,
            plane_code=kicad["plane"],
            height_code=None,
            letter="",
            variant=(kicad["rest"] or "").lstrip("_"),
        )

    match = NAME_PATTERN.match(name)
    if match is None:
        return None
    return ParsedName(
        raw=name,
        prefix=match["prefix"],
        plane_code=match["plane"],
        height_code=match["height"],
        letter=match["letter"],
        variant=match["rest"].lstrip("_"),
    )


def ipc_base(stem: str) -> str:
    """The IPC portion of a file stem. A generated name can carry a suffix after it."""
    return stem.split("_", 1)[0]


@dataclass
class LoadedFootprint:
    """One footprint read from disk, with its name parsed and its pads measured."""

    path: Path
    name: str
    parsed: ParsedName
    footprint: Footprint
    metrics: PadMetrics
    pads: tuple[PadOutline, ...]
    declared_terminals: int = 0
    """Distinct pad numbers in the file, counted before any pad is dropped.

    **This must not be counted after the degenerate drop.** `RESC0603L_CFGA` declares pads
    1, 2 and 3, and both of its number 1 pads are zero-size conversion artifacts. Counting
    after the drop leaves numbers 2 and 3, which looks like a two-terminal part and is not
    one. It reached the gallery that way once.
    """

    dropped_pads: int = 0
    """Conversion artifacts removed. See :data:`DEGENERATE_PAD_MM`."""

    @property
    def is_two_terminal(self) -> bool:
        """True when this footprint is a single two-terminal part.

        The legacy library holds `_CFGA` and `_CFGB` entries under a chip resistor name, and
        every one of them declares three pad numbers. Those are multi-terminal configuration
        footprints, not chip resistors, and setting one against a two-pad generated footprint
        produces a picture that means nothing.
        """
        return self.declared_terminals == TWO_TERMINAL and self.metrics.pad_count == TWO_TERMINAL

    @property
    def exclusion_reason(self) -> str:
        """Why this footprint is not comparable. Empty when it is."""
        if self.declared_terminals != TWO_TERMINAL:
            return f"{self.declared_terminals} terminals declared, not a two-terminal chip"
        if self.metrics.pad_count != TWO_TERMINAL:
            return f"{self.metrics.pad_count} copper pads across two terminals"
        return ""


def load_library(directory: Path, *, generated: bool) -> tuple[list[LoadedFootprint], list[str]]:
    """Read every chip footprint in ``directory``. Returns the loaded set and the skipped.

    ``generated`` selects how a name is read. A generated name can carry a semantic suffix
    after the IPC base, and only a file whose header names :data:`GENERATOR_TOOL` counts. A
    legacy name is taken whole.
    """
    loaded: list[LoadedFootprint] = []
    skipped: list[str] = []

    for path in sorted(directory.glob("*.kicad_mod")):
        name = ipc_base(path.stem) if generated else path.stem
        parsed = parse_name(name)

        if parsed is None or parsed.prefix != CHIP_PREFIX:
            skipped.append(path.stem)
            continue

        try:
            footprint = Footprint.from_file(path)
        except Exception as exc:  # noqa: BLE001 - a legacy file may be anything
            skipped.append(f"{path.stem} (unreadable: {type(exc).__name__})")
            continue

        if generated and footprint.generator != GENERATOR_TOOL:
            skipped.append(path.stem)
            continue

        every = tuple(pad_outlines(footprint, drop_degenerate=False))
        outlines = tuple(pad_outlines(footprint))
        loaded.append(
            LoadedFootprint(
                path=path,
                name=path.stem,
                parsed=parsed,
                footprint=footprint,
                metrics=measure(outlines),
                pads=outlines,
                declared_terminals=len({o.number for o in every}),
                dropped_pads=len(every) - len(outlines),
            )
        )

    return loaded, skipped


def build_comparisons(
    legacy: list[LoadedFootprint],
    generated: list[LoadedFootprint],
    *,
    reference_kind: str = "legacy",
    generic_only: bool = True,
) -> ComparisonGallery:
    """Pair every generated footprint with every reference footprint of the same case size.

    Args:
        legacy: The reference library, already loaded and measured.
        generated: What this package wrote.
        reference_kind: Keys :data:`REFERENCE_COLORS` and labels the card.
        generic_only: Drop a reference footprint whose name carries a variant tag.

    **``generic_only`` is the default because a one-off is not a counter-example.**
    `RESC1608L_Vishay_WSLP` is a current-sense part with a datasheet land pattern of its
    own, and `RESC3216_WIDE` is deliberately not an IPC land. Comparing a generic generated
    footprint against either one produces a large delta that means nothing, and it buries
    the deltas that do mean something. Operator ruling 2026-08-31.
    """
    gallery = ComparisonGallery()

    # A reference is set aside before pairing, with its reason, rather than compared and
    # left for a reader to notice.
    comparable: list[LoadedFootprint] = []
    for item in legacy:
        if not item.is_two_terminal:
            gallery.excluded_legacy.append((item.name, item.exclusion_reason))
        elif generic_only and item.parsed.variant:
            gallery.excluded_legacy.append(
                (item.name, f"one-off variant {item.parsed.variant!r}, not a generic part")
            )
        else:
            comparable.append(item)

    by_size: dict[str, list[LoadedFootprint]] = defaultdict(list)
    for item in comparable:
        by_size[item.parsed.plane_code].append(item)

    matched: set[str] = set()

    for item in sorted(generated, key=lambda g: (g.parsed.plane_code, g.parsed.letter)):
        candidates = by_size.get(item.parsed.plane_code, [])

        if not candidates:
            gallery.unpaired_generated.append(item.name)
            continue

        for candidate in candidates:
            matched.add(candidate.name)
            gallery.comparisons.append(
                Comparison(
                    case_size=_case_label(item.parsed),
                    generated_name=item.name,
                    legacy_name=candidate.name,
                    generated_pads=item.pads,
                    legacy_pads=candidate.pads,
                    generated_metrics=item.metrics,
                    legacy_metrics=candidate.metrics,
                    notes=_notes(item, candidate),
                    reference_kind=reference_kind,
                )
            )

    for item in comparable:
        if item.name not in matched:
            gallery.unpaired_legacy.append(item.name)

    return gallery


def merge_galleries(*galleries: ComparisonGallery) -> ComparisonGallery:
    """Combine several reference libraries into one gallery.

    Each library is paired independently, so a generated footprint carries one card per
    reference. The unpaired and excluded lists are prefixed with their reference kind,
    because "unpaired" means a different thing against each library.
    """
    merged = ComparisonGallery()
    for gallery in galleries:
        merged.comparisons.extend(gallery.comparisons)
        kind = gallery.reference_kind
        merged.unpaired_generated.extend(
            f"{name} (no {kind} match)" for name in gallery.unpaired_generated
        )
        merged.unpaired_legacy.extend(f"{kind}: {name}" for name in gallery.unpaired_legacy)
        merged.excluded_legacy.extend(
            (f"{kind}: {name}", reason) for name, reason in gallery.excluded_legacy
        )
    return merged


def _case_label(parsed: ParsedName) -> str:
    return f"{parsed.prefix}{parsed.plane_code}"


def _notes(generated: LoadedFootprint, legacy: LoadedFootprint) -> tuple[str, ...]:
    """Everything a reviewer must know before trusting this card."""
    notes: list[str] = []

    if generated.parsed.letter and legacy.parsed.letter:
        if generated.parsed.letter != legacy.parsed.letter:
            notes.append(
                f"Different land protrusion level in the name: legacy "
                f"{legacy.parsed.letter}, generated {generated.parsed.letter}. "
                f"A difference here is expected."
            )
    elif not legacy.parsed.letter:
        notes.append("The legacy name states no land protrusion level.")

    if legacy.parsed.variant:
        notes.append(f"Legacy variant tag: {legacy.parsed.variant}")

    for side, item in (("Legacy", legacy), ("Generated", generated)):
        if item.dropped_pads:
            notes.append(
                f"{side} carries {item.dropped_pads} zero-size pad(s), dropped as a "
                f"conversion artifact."
            )

    if not legacy.parsed.is_standard_plane:
        notes.append(
            f"Legacy plane code {legacy.parsed.plane_code} is not four digits, so the case "
            f"size read from the name may be wrong."
        )

    approximated = {p.shape for p in legacy.pads + generated.pads if p.approximated}
    if approximated:
        notes.append(
            f"Drawn as a bounding rectangle, so the outline is approximate: "
            f"{', '.join(sorted(approximated))}"
        )

    return tuple(notes)
