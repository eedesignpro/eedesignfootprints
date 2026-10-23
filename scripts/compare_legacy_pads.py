"""Compare the F.Cu pads of the legacy footprint library against the generated one.

RERUN THIS SCRIPT
-----------------

::

    .venv\\Scripts\\python.exe scripts\\compare_legacy_pads.py \\
        --legacy "path/to/legacy/Resistors.pretty" \\
        --generated "path/to/library/Resistor_SMD.pretty"

KiCad's own library is picked up automatically. Pass ``--kicad`` to point elsewhere.

It writes two artifacts, both under ``.preview/`` and both gitignored:

- ``pad-comparison.html``, the overlay gallery. One card per legacy and generated pair.
- ``legacy-ipc-assessment.md``, how each legacy footprint sits against IPC-7351B.

WHAT IT PAIRS, AND WHY IT IS A CROSS PRODUCT

**The legacy library is not consistent, and this script does not pretend otherwise.** One
case size carries a plain entry, a ``_CFGA`` and a ``_CFGB`` variant, a vendor-specific
entry, and sometimes a ``_WIDE`` one. This package generates two footprints per case size,
one per land protrusion level.

So the pairing is every generated footprint against every legacy footprint of the same case
size. A reviewer needs to see which legacy variant the generated one actually resembles, and
picking one legacy entry in advance would decide that question instead of answering it.

The case size is the leading digit run in the name, which is the IPC plane code. Nothing
else in a legacy name is reliable enough to key on.

**This script reads two libraries and writes neither.** Both paths are opened read-only.
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PREVIEW_DIR = REPO_ROOT / ".preview"
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))


from eedesignfootprints.descriptions.chip import (  # noqa: E402
    ChipDescription,
    load_chip_descriptions,
)
from eedesignfootprints.ipc.pads import LandPattern, two_terminal_land_pattern  # noqa: E402
from eedesignfootprints.ipc.rules import LandProtrusion, load_table  # noqa: E402
from eedesignfootprints.preview.pad_compare import (  # noqa: E402
    CHIP_PREFIX,
    LoadedFootprint,
    build_comparisons,
    load_library,
    merge_galleries,
    render_comparison_gallery,
)

DEFAULT_KICAD_LIBRARY = Path(
    "C:/Program Files/KiCad/10.0/share/kicad/footprints/Resistor_SMD.pretty"
)
"""KiCad's own resistor library, the second reference.

It is generated from IPC-SM-782 body dimensions and the IPC-7351B fillet table, which are
the two inputs this package uses. Six of the seven generated sizes therefore reproduce it
exactly, and a card that shows any blue at all is a finding.
"""

# ---------------------------------------------------------------------------
# The IPC assessment
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class IpcFit:
    """One legacy footprint measured against the three IPC land protrusion levels."""

    legacy: LoadedFootprint
    description: ChipDescription
    patterns: dict[LandProtrusion, LandPattern]

    def error_mm(self, level: LandProtrusion) -> float | None:
        """Root-mean-square distance from the legacy pads to this level, over three axes.

        The three axes are the pad center offset, the pad width and the pad height. A single
        number lets the report name one best fit instead of leaving a reader to weigh three
        columns.
        """
        pattern = self.patterns[level]
        metrics = self.legacy.metrics

        if metrics.pitch_mm is None or metrics.pad_width_mm is None:
            return None
        if metrics.pad_height_mm is None:
            return None

        errors = (
            metrics.pitch_mm / 2 - pattern.pad_centre_x_mm,
            metrics.pad_width_mm - pattern.pad_width_mm,
            metrics.pad_height_mm - pattern.pad_height_mm,
        )
        return math.sqrt(sum(e * e for e in errors) / len(errors))

    @property
    def best_level(self) -> LandProtrusion | None:
        scored = [
            (error, level)
            for level, error in ((lvl, self.error_mm(lvl)) for lvl in self.patterns)
            if error is not None
        ]
        if not scored:
            return None
        return min(scored)[1]


def assess_against_ipc(
    legacy: list[LoadedFootprint], descriptions: dict[str, ChipDescription]
) -> tuple[list[IpcFit], list[LoadedFootprint]]:
    """Compute the three IPC land patterns for every legacy footprint that has a description.

    A legacy footprint with no package description cannot be assessed, because IPC works
    from the toleranced body and this package does not have one for that case size. Those
    are returned separately rather than guessed at.
    """
    by_metric_code = {d.code_metric: d for d in descriptions.values() if d.code_metric}
    table = load_table()

    fits: list[IpcFit] = []
    unassessed: list[LoadedFootprint] = []

    for item in legacy:
        description = by_metric_code.get(item.parsed.plane_code)
        if description is None or not item.is_two_terminal:
            unassessed.append(item)
            continue

        ipc_class = table.classes[description.ipc_class]
        patterns = {
            level: two_terminal_land_pattern(
                table=table,
                ipc_class=ipc_class,
                level=level,
                lead_span=description.body_length,
                lead_gap=description.terminal_gap,
                lead_width=description.body_width,
                body_width=description.body_width,
            )
            for level in LandProtrusion
        }
        fits.append(IpcFit(legacy=item, description=description, patterns=patterns))

    return fits, unassessed


def _md_number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def _md_delta(measured: float | None, reference: float) -> str:
    if measured is None:
        return "n/a"
    difference = measured - reference
    sign = "+" if difference > 0 else ""
    return f"{sign}{difference:.4f}"


def write_ipc_report(
    fits: list[IpcFit],
    unassessed: list[LoadedFootprint],
    skipped: list[str],
    out_path: Path,
    legacy_dir: Path,
) -> Path:
    """Write the legacy against IPC-7351B assessment as Markdown."""
    lines: list[str] = [
        "# The legacy resistor footprints, measured against IPC-7351B",
        "",
        "This report states how each legacy chip resistor land pattern compares to the three",
        "IPC-7351B land protrusion levels. It reports a measurement. It recommends nothing,",
        "and it does not say a legacy footprint is wrong.",
        "",
        "## How to read it",
        "",
        "`eedesignfootprints.ipc.pads` computes each IPC level from the toleranced body",
        "dimensions in `src/eedesignfootprints/descriptions/chip_resistors.yaml`. Those",
        "dimensions come from a datasheet, and a legacy footprint may have been built to a",
        "different datasheet. A",
        "delta therefore has two possible causes, and this report cannot separate them:",
        "",
        "1. The legacy pattern targeted a different protrusion level.",
        "2. The legacy pattern targeted a different part.",
        "",
        "**Best fit** is the level with the smallest root-mean-square error across three",
        "axes: the pad center offset, the pad width along X, and the pad height along Y.",
        "",
        "Every dimension is in millimeters. A delta is legacy minus IPC.",
        "",
        "| Column | Meaning |",
        "|---|---|",
        "| Center X | Pad center offset from the origin, so half the pitch |",
        "| Pad X | Pad size along the toe-to-heel axis |",
        "| Pad Y | Pad size along the lead width axis |",
        "| Z | Land span, outer edge to outer edge |",
        "| G | Land gap, inner edge to inner edge |",
        "",
        f"Legacy library: `{legacy_dir}`",
        "",
        f"Assessed: {len(fits)}. Not assessed: {len(unassessed)}. "
        f"Not a chip resistor: {len(skipped)}.",
        "",
        "A pad smaller than 0.05 mm on either side is dropped before any measurement. The",
        "Altium import left zero-size anchor pads behind, and they are not copper. Every",
        "drop is counted on the comparison card that shows the footprint.",
        "",
        "## Summary",
        "",
        "| Legacy footprint | Case | Name level | Best fit | RMS error | Verdict |",
        "|---|---|---|---|---|---|",
    ]

    for fit in sorted(fits, key=lambda f: (f.legacy.parsed.plane_code, f.legacy.name)):
        best = fit.best_level
        error = fit.error_mm(best) if best is not None else None
        named = fit.legacy.parsed.letter or "none"
        best_text = "n/a" if best is None else f"{best.name_suffix} ({best.value})"

        if best is None:
            verdict = "not measurable"
        elif error is not None and error < 0.005:
            verdict = "matches IPC"
        elif named != "none" and best.name_suffix != named:
            verdict = f"name says {named}, geometry says {best.name_suffix}"
        else:
            verdict = "closest level, not an exact match"

        lines.append(
            f"| `{fit.legacy.name}` | {fit.legacy.parsed.plane_code} | {named} "
            f"| {best_text} | {_md_number(error)} | {verdict} |"
        )

    lines += ["", "## Every footprint, against all three levels", ""]

    for fit in sorted(fits, key=lambda f: (f.legacy.parsed.plane_code, f.legacy.name)):
        metrics = fit.legacy.metrics
        centre = None if metrics.pitch_mm is None else metrics.pitch_mm / 2

        lines += [
            f"### `{fit.legacy.name}`",
            "",
            f"Package description: `{fit.description.key}`, IPC class "
            f"`{fit.description.ipc_class}`. Body "
            f"{fit.description.body_length.effective_nominal_mm:g} by "
            f"{fit.description.body_width.effective_nominal_mm:g} mm nominal.",
            "",
            "| Metric | Legacy | Most (M) | delta | Nominal (N) | delta | Least (L) | delta |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]

        rows: list[tuple[str, float | None, str]] = [
            ("Center X", centre, "pad_centre_x_mm"),
            ("Pad X", metrics.pad_width_mm, "pad_width_mm"),
            ("Pad Y", metrics.pad_height_mm, "pad_height_mm"),
            ("Z", metrics.span_x_mm, "z_max_mm"),
            ("G", metrics.gap_mm, "g_min_mm"),
        ]

        for label, measured, attribute in rows:
            cells: list[str] = [label, _md_number(measured)]
            for level in (LandProtrusion.MOST, LandProtrusion.NOMINAL, LandProtrusion.LEAST):
                reference = float(getattr(fit.patterns[level], attribute))
                cells += [f"{reference:.4f}", _md_delta(measured, reference)]
            lines.append("| " + " | ".join(cells) + " |")

        errors = [
            f"{level.name_suffix} {_md_number(fit.error_mm(level))}" for level in LandProtrusion
        ]
        lines += ["", f"RMS error by level: {', '.join(errors)}.", ""]

        if fit.legacy.parsed.variant:
            lines += [f"Variant tag in the name: `{fit.legacy.parsed.variant}`.", ""]

    if unassessed:
        lines += [
            "## Not assessed",
            "",
            "A footprint reaches this table for one of two reasons. Either this package",
            "holds no toleranced package description for its case size, so IPC has no body",
            "to work from and nothing is guessed. Or the footprint is not a two-terminal",
            "chip at all, in which case the IPC two-terminal formulas do not apply.",
            "",
            "Every `_CFGA` and `_CFGB` entry carries three pad numbers. Those are",
            "multi-terminal configuration footprints filed under a chip resistor name.",
            "",
            "| Legacy footprint | Case | Terminals | Pads | Pad X | Pad Y | Z | G | Axis | Why |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for item in sorted(unassessed, key=lambda i: (i.parsed.plane_code, i.name)):
            m = item.metrics
            lines.append(
                f"| `{item.name}` | {item.parsed.plane_code} | {m.terminal_count} "
                f"| {m.pad_count} "
                f"| {_md_number(m.pad_width_mm)} | {_md_number(m.pad_height_mm)} "
                f"| {_md_number(m.span_x_mm)} | {_md_number(m.gap_mm)} | {m.separation_axis} "
                f"| {item.exclusion_reason or 'no package description'} |"
            )
        lines.append("")

    if skipped:
        lines += [
            "## Out of scope",
            "",
            f"These {len(skipped)} files are not `{CHIP_PREFIX}` chip footprints. A resistor",
            "array, a potentiometer, an axial part and a power package each need their own",
            "generator and their own assessment.",
            "",
            ", ".join(f"`{name}`" for name in sorted(skipped)),
            "",
        ]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("RERUN")[0].strip())
    parser.add_argument("--legacy", required=True, type=Path, help="The legacy .pretty folder")
    parser.add_argument(
        "--kicad",
        type=Path,
        default=DEFAULT_KICAD_LIBRARY,
        help="KiCad's own Resistor_SMD.pretty. Skipped when it is not present",
    )
    parser.add_argument(
        "--include-variants",
        action="store_true",
        help=(
            "Compare one-off reference footprints too. Off by default: a vendor-specific "
            "or deliberately non-IPC land produces a large delta that means nothing"
        ),
    )
    parser.add_argument(
        "--generated", required=True, type=Path, help="The generated .pretty folder"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=REPO_ROOT / "src" / "eedesignfootprints" / "descriptions" / "chip_resistors.yaml",
        help="The package description file the IPC assessment reads",
    )
    parser.add_argument("--preview-dir", type=Path, default=DEFAULT_PREVIEW_DIR)
    args = parser.parse_args(argv)

    for label, directory in (("legacy", args.legacy), ("generated", args.generated)):
        if not directory.is_dir():
            parser.error(f"the {label} directory does not exist: {directory}")

    # A preview never enters a library. CLAUDE.md, Architecture Principle 7.
    resolved_preview = args.preview_dir.resolve()
    for directory in (args.legacy, args.generated):
        if resolved_preview == directory.resolve():
            parser.error(f"--preview-dir must not be a library directory: {resolved_preview}")

    legacy, legacy_skipped = load_library(args.legacy, generated=False)
    generated, generated_skipped = load_library(args.generated, generated=True)
    generic_only = not args.include_variants

    print(f"legacy    {len(legacy):3d} chip footprint(s), {len(legacy_skipped)} other file(s)")
    print(
        f"generated {len(generated):3d} chip footprint(s), "
        f"{len(generated_skipped)} file(s) this package did not write"
    )

    galleries = [
        build_comparisons(legacy, generated, reference_kind="legacy", generic_only=generic_only)
    ]
    galleries[0].reference_kind = "legacy"
    reference_dirs = {"legacy": str(args.legacy)}

    if args.kicad.is_dir():
        kicad, _ = load_library(args.kicad, generated=False)
        print(f"kicad     {len(kicad):3d} chip footprint(s)")
        # KiCad names every part `R_0402_1005Metric`, which carries no variant tag, so the
        # generic filter is a no-op there. It is passed anyway so both references are
        # selected by one rule.
        kicad_gallery = build_comparisons(
            kicad, generated, reference_kind="kicad", generic_only=generic_only
        )
        kicad_gallery.reference_kind = "kicad"
        galleries.append(kicad_gallery)
        reference_dirs["kicad"] = str(args.kicad)
    else:
        print(f"kicad     not present at {args.kicad}, skipped")

    gallery = merge_galleries(*galleries)
    gallery.legacy_dir = str(args.legacy)
    gallery.generated_dir = str(args.generated)
    gallery.reference_dirs = reference_dirs

    html_path = render_comparison_gallery(gallery, resolved_preview / "pad-comparison.html")

    descriptions = load_chip_descriptions(args.config)
    generic_legacy = [
        item
        for item in legacy
        if item.is_two_terminal and (args.include_variants or not item.parsed.variant)
    ]
    fits, unassessed = assess_against_ipc(generic_legacy, descriptions)
    report_path = write_ipc_report(
        fits,
        unassessed,
        legacy_skipped,
        resolved_preview / "legacy-ipc-assessment.md",
        args.legacy,
    )

    clean = sum(1 for c in gallery.comparisons if c.mismatch_count == 0)
    print(f"{len(gallery.comparisons)} comparison(s), {clean} with identical copper")
    print(
        f"{len(gallery.unpaired_generated)} generated and {len(gallery.unpaired_legacy)} "
        f"legacy footprint(s) unpaired"
    )
    print(f"{len(gallery.excluded_legacy)} legacy footprint(s) excluded, not a two-terminal chip")
    for name, reason in gallery.excluded_legacy:
        print(f"    {name}: {reason}")
    print(f"gallery {html_path}")
    print(f"report  {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
