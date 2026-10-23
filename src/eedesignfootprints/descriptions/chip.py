"""The declarative package description for a two-terminal chip package.

A package description is data. It states what a part *is*, measured from a datasheet, and
never what its footprint looks like. Every derived value comes from `eedesignfootprints.ipc`.

    family: resistor_chip
    ipc_class: chip_smaller_0603
    densities: [nominal]
    body_length: {nominal: 1.0, minimum: 1.0, maximum: 1.1}
    body_width:  {nominal: 0.5, minimum: 0.48, maximum: 0.6}
    body_height: {nominal: 0.35, minimum: 0.3, maximum: 0.4}
    terminal_gap: {minimum: 0.4, maximum: 0.7}
    terminal_band_mm: 0.2
    datasheet: https://...

**A dimension is toleranced, and the tolerance is not optional.** The IPC formulas consume
a minimum and a maximum, not a nominal. A description that states one number for a body
length has thrown away the input the land pattern needs. `Dimension` therefore refuses a
bare number and offers two explicit spellings: a minimum with a maximum, or a nominal with
a symmetric tolerance.

**Nothing here has a silent default.** A missing field raises and names itself. A generator
run that quietly used a default would produce a footprint nobody chose.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from eedesignfootprints.ipc.nomenclature import FAMILY_PREFIXES
from eedesignfootprints.ipc.pads import TolerancedSize
from eedesignfootprints.ipc.rules import LandProtrusion


class DescriptionError(ValueError):
    """A package description is missing a field, or states one that cannot be read."""


def _require(raw: dict[str, Any], key: str, where: str) -> Any:
    try:
        return raw[key]
    except KeyError:
        raise DescriptionError(
            f"{where}: no {key!r}. A package description states every dimension it needs, "
            "because a default would produce a footprint nobody chose"
        ) from None


def dimension_from(raw: Any, key: str, where: str) -> TolerancedSize:
    """Read one toleranced dimension.

    Two spellings are accepted and nothing else:

    - ``{minimum: a, maximum: b}``, with an optional ``nominal``.
    - ``{nominal: n, tolerance: t}``, a symmetric plus or minus.

    Raises:
        DescriptionError: The value is a bare number, or names neither spelling, or the
            bounds are inverted.
    """
    site = f"{where}.{key}"

    if not isinstance(raw, dict):
        raise DescriptionError(
            f"{site}: {raw!r} is not a toleranced dimension. Write "
            "{minimum: a, maximum: b} or {nominal: n, tolerance: t}. The IPC land pattern "
            "consumes a minimum and a maximum, so one number throws away its input"
        )

    has_bounds = "minimum" in raw and "maximum" in raw
    has_tolerance = "nominal" in raw and "tolerance" in raw

    if has_bounds and has_tolerance:
        raise DescriptionError(
            f"{site}: states both a minimum-maximum pair and a nominal-tolerance pair. "
            "Pick one, because the two can disagree"
        )

    try:
        if has_bounds:
            return TolerancedSize(
                minimum_mm=float(raw["minimum"]),
                maximum_mm=float(raw["maximum"]),
                nominal_mm=float(raw["nominal"]) if "nominal" in raw else None,
            )
        if has_tolerance:
            return TolerancedSize.from_tolerance(float(raw["nominal"]), float(raw["tolerance"]))
    except (TypeError, ValueError) as exc:
        raise DescriptionError(f"{site}: {exc}") from None

    raise DescriptionError(
        f"{site}: names neither spelling. Write {{minimum, maximum}} or {{nominal, tolerance}}"
    )


@dataclass(frozen=True)
class ChipDescription:
    """One two-terminal chip package, measured from its datasheet.

    Every length is in millimeters. Nothing here is derived: `eedesignfootprints.ipc` turns this
    into a land pattern, and `eedesignfootprints.generators` turns that into a footprint.
    """

    key: str
    family: str
    ipc_class: str
    densities: tuple[LandProtrusion, ...]
    body_length: TolerancedSize
    body_width: TolerancedSize
    body_height: TolerancedSize
    terminal_gap: TolerancedSize
    terminal_band_mm: float
    datasheet: str = ""
    code_imperial: str = ""
    code_metric: str = ""
    notes: str = ""
    semantic_suffix: str | None = None
    overrides: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, dimension in (
            ("body_length", self.body_length),
            ("body_width", self.body_width),
            ("body_height", self.body_height),
        ):
            values = (dimension.minimum_mm, dimension.maximum_mm, dimension.effective_nominal_mm)
            if not all(math.isfinite(value) and value > 0 for value in values):
                raise DescriptionError(f"{self.key}: {name} must be finite and positive")
            if not dimension.minimum_mm <= dimension.effective_nominal_mm <= dimension.maximum_mm:
                raise DescriptionError(f"{self.key}: {name} nominal is outside its limits")
        if not math.isfinite(self.terminal_band_mm):
            raise DescriptionError(f"{self.key}: terminal_band_mm must be finite")
        if self.family not in FAMILY_PREFIXES:
            known = ", ".join(sorted(FAMILY_PREFIXES))
            raise DescriptionError(
                f"{self.key}: family {self.family!r} has no IPC prefix. Known: {known}"
            )
        if not self.densities:
            raise DescriptionError(
                f"{self.key}: names no land protrusion level. A level is never defaulted, "
                "because it changes every dimension of the land pattern"
            )
        if self.terminal_band_mm <= 0:
            raise DescriptionError(
                f"{self.key}: terminal_band_mm {self.terminal_band_mm} is not positive"
            )
        if self.terminal_band_mm * 2 >= self.body_length.minimum_mm:
            raise DescriptionError(
                f"{self.key}: two terminal bands of {self.terminal_band_mm} mm meet or "
                f"cross inside a body {self.body_length.minimum_mm} mm long"
            )

    @property
    def description_text(self) -> str:
        """The human sentence written into the footprint `Description` field."""
        length = format_mm(self.body_length.effective_nominal_mm)
        width = format_mm(self.body_width.effective_nominal_mm)
        size = f"{length}x{width}mm"
        imperial = f" ({self.code_imperial})" if self.code_imperial else ""
        family_label = (
            "Ferrite Bead"
            if self.family == "ferrite_bead_chip"
            else self.family.split("_")[0].title()
        )
        return f"Chip {family_label}, 2-Leads, Body {size}{imperial}"


DESCRIPTION_DECIMALS = 4
"""Decimals kept in the human description sentence.

A body dimension is quoted to a tenth or a hundredth of a millimeter in every datasheet, so
four is already more than a reader needs. It exists to absorb a binary floating point
artifact, not to add precision.
"""


def format_mm(value_mm: float) -> str:
    """Format a millimeter value for the description sentence.

    **This is a write, so it rounds.** `CLAUDE.md` forbids rounding in an intermediate step
    and requires it at the write, and the description field is a write.

    A nominal taken as the midpoint of a toleranced range is a division, and a division in
    binary floating point does not always land where a reader expects. The 2512 body runs
    6.15 to 6.45, whose midpoint evaluates to 6.300000000000001, and the footprint shipped
    with that in its `Description` field.

    Trailing zeros are stripped, and one decimal place is always kept, so the sentence reads
    the way it did before: `6.3`, `1.05`, `5.0`.
    """
    text = f"{value_mm:.{DESCRIPTION_DECIMALS}f}".rstrip("0")
    return f"{text}0" if text.endswith(".") else text


def gap_from_terminal_length(
    body_length: TolerancedSize, terminal_length: TolerancedSize
) -> TolerancedSize:
    """Derive the lead-inside gap S from the body length L and the termination length T.

    Many datasheets give the termination length and not the gap between the two
    terminations. IPC consumes the gap, so it is derived:

        Smin = Lmin - 2 * Tmax
        Smax = Lmax - 2 * Tmin
        Stol(RMS) = sqrt(Ltol^2 + 2 * Ttol^2)

    Three dimensions contribute and they vary independently, so the worst case cannot
    occur in practice. The returned size therefore carries the real minimum and maximum
    together with the root-sum-square tolerance, and `TolerancedSize` narrows the range
    **about its midpoint** when IPC consumes it.

    **The narrowing is centred, not anchored at Smin.** An earlier version returned
    ``Smax = Smin + Stol(RMS)``, which is the stale comment carried in the community
    generator's source rather than what its code does. That shrank the gap on every chip
    resistor and grew every pad inward: the 0402 gap came out at 0.38 mm where the
    standard gives 0.48 mm. Fixing it made six of the seven generated sizes reproduce
    KiCad's own shipped land pattern exactly.

    Raises:
        DescriptionError: The terminations meet or cross inside the body.
    """
    minimum = body_length.minimum_mm - 2 * terminal_length.maximum_mm
    if minimum <= 0:
        raise DescriptionError(
            f"a {terminal_length.maximum_mm} mm termination at each end leaves no gap "
            f"inside a {body_length.minimum_mm} mm body"
        )

    maximum = body_length.maximum_mm - 2 * terminal_length.minimum_mm
    spread = math.sqrt(body_length.range_mm**2 + 2 * terminal_length.range_mm**2)
    return TolerancedSize(
        minimum_mm=minimum,
        maximum_mm=maximum,
        tolerance_rms_mm=min(spread, maximum - minimum),
    )


def chip_from_mapping(key: str, raw: dict[str, Any]) -> ChipDescription:
    """Build one `ChipDescription` from a parsed mapping."""
    if not isinstance(raw, dict):
        raise DescriptionError(f"{key}: is not a mapping")

    densities_raw = _require(raw, "densities", key)
    if isinstance(densities_raw, str):
        densities_raw = [densities_raw]
    try:
        # Either vocabulary. `least` protrusion and `high` density are the same level, and
        # the two words run opposite, so a description reads the way its author thinks.
        densities = tuple(LandProtrusion.from_text(str(d)) for d in densities_raw)
    except ValueError as exc:
        raise DescriptionError(f"{key}.densities: {exc}") from None

    body_length = dimension_from(_require(raw, "body_length", key), "body_length", key)
    height = _require(raw, "body_height", key)
    if isinstance(height, dict) and set(height) == {"maximum"}:
        # A fixed maximum envelope, not a claim about an unknown minimum or nominal.
        # Capacitor names and models use this explicit height limit. ADR-010.
        if raw.get("family") not in {"capacitor_chip", "inductor_chip", "ferrite_bead_chip"}:
            raise DescriptionError(
                f"{key}: a maximum-only height is supported for "
                "capacitors, inductors, and ferrite beads"
            )
        height = {"minimum": height["maximum"], "maximum": height["maximum"]}

    terminal_band = _require(raw, "terminal_band_mm", key)
    if terminal_band == "auto":
        terminal_length = dimension_from(
            _require(raw, "terminal_length", key), "terminal_length", key
        )
        terminal_band = terminal_length.effective_nominal_mm

    return ChipDescription(
        key=key,
        family=str(_require(raw, "family", key)),
        ipc_class=str(_require(raw, "ipc_class", key)),
        densities=densities,
        body_length=body_length,
        body_width=dimension_from(_require(raw, "body_width", key), "body_width", key),
        body_height=dimension_from(height, "body_height", key),
        terminal_gap=_terminal_gap(key, raw, body_length),
        terminal_band_mm=float(terminal_band),
        datasheet=str(raw.get("datasheet", "")),
        code_imperial=str(raw.get("code_imperial", "")),
        code_metric=str(raw.get("code_metric", "")),
        notes=str(raw.get("notes", "")),
        semantic_suffix=raw.get("semantic_suffix"),
        overrides={str(k): float(v) for k, v in (raw.get("overrides") or {}).items()},
    )


def _terminal_gap(key: str, raw: dict[str, Any], body_length: TolerancedSize) -> TolerancedSize:
    """Read the lead-inside gap, directly or derived from the termination length.

    A description states ``terminal_gap`` when the datasheet gives it, or
    ``terminal_length`` when it gives the termination instead. Exactly one is required, so
    a description can never state two values that disagree.
    """
    has_gap = "terminal_gap" in raw
    has_length = "terminal_length" in raw

    if has_gap and has_length:
        raise DescriptionError(
            f"{key}: states both terminal_gap and terminal_length. Pick one, because the "
            "two can disagree and the gap is derived from the length"
        )
    if has_gap:
        return dimension_from(raw["terminal_gap"], "terminal_gap", key)
    if has_length:
        return gap_from_terminal_length(
            body_length, dimension_from(raw["terminal_length"], "terminal_length", key)
        )

    raise DescriptionError(
        f"{key}: no 'terminal_gap' and no 'terminal_length'. The IPC land pattern needs the "
        "gap between the two terminations, so state one of them"
    )


DESCRIPTION_SUFFIX = ".yaml"
"""Every packaged description set is a YAML file in this package."""


def packaged_descriptions() -> dict[str, Path]:
    """Every two-terminal chip description set, keyed by its bare name.

    **A description is an input to a generated asset, so this repository owns it.** Shipping
    the set inside the package means the version that produced a footprint is the version in
    the tag, and a reviewer reading `VERSION` knows which dimensions were used. A file on a
    shared drive cannot make that promise.
    """
    root = resources.files(__package__)
    found: dict[str, Path] = {}
    for entry in root.iterdir():
        if entry.name.startswith("chip_") and entry.name.endswith(DESCRIPTION_SUFFIX):
            found[entry.name[: -len(DESCRIPTION_SUFFIX)]] = Path(str(entry))
    return dict(sorted(found.items()))


def resolve_description(name_or_path: str | Path) -> tuple[Path, bool]:
    """Resolve a `--config` argument to a file. Returns the path and whether it is packaged.

    A bare name selects a packaged set, which is the normal case and is fully version
    controlled. A path selects a file anywhere, which supports a one-off part that does not
    belong in the library yet.

    **A path outside the package is returned flagged, never silently accepted.** The caller
    prints that fact, because a footprint built from an unversioned description cannot be
    reproduced from a tag alone.

    Raises:
        DescriptionError: A bare name that matches no packaged set, or a path that does not
            exist. The message lists what is available.
    """
    packaged = packaged_descriptions()
    text = str(name_or_path)

    if text in packaged:
        return packaged[text], True

    candidate = Path(name_or_path)
    if candidate.exists():
        resolved = candidate.resolve()
        known = {p.resolve() for p in packaged.values()}
        return resolved, resolved in known

    available = ", ".join(packaged) or "none"
    raise DescriptionError(
        f"{name_or_path}: no packaged description set of that name and no such file. "
        f"Packaged sets: {available}"
    )


def load_chip_descriptions(path: Path | str) -> dict[str, ChipDescription]:
    """Load every chip description in a YAML file, keyed by its own name.

    Raises:
        DescriptionError: The file holds no mapping, or an entry is malformed. The message
            names the entry and the field.
    """
    text = Path(path).read_text(encoding="utf-8")
    raw = yaml.safe_load(text)

    if not isinstance(raw, dict):
        raise DescriptionError(f"{path}: holds no mapping of package descriptions")

    return {key: chip_from_mapping(key, body) for key, body in raw.items()}
