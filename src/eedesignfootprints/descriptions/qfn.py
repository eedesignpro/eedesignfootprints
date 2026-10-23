"""Validated dimensions for flush-contact QFN packages with one exposed pad."""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

import yaml

from eedesignfootprints.descriptions.chip import DescriptionError, dimension_from
from eedesignfootprints.ipc.nomenclature import SEMANTIC_SUFFIX_PATTERN
from eedesignfootprints.ipc.pads import TolerancedSize
from eedesignfootprints.ipc.rules import LandProtrusion

_DIMENSIONS = (
    "body_x",
    "body_y",
    "body_height",
    "lead_length",
    "lead_width",
    "exposed_x",
    "exposed_y",
)


class _UniqueKeyLoader(yaml.SafeLoader):
    """Reject duplicate keys instead of silently replacing package dimensions."""

    def construct_mapping(self, node: yaml.Node, deep: bool = False) -> dict[Any, Any]:
        if not isinstance(node, yaml.MappingNode):
            raise DescriptionError("QFN YAML expected a mapping")
        self.flatten_mapping(node)
        seen: set[Any] = set()
        for key_node, _ in node.value:
            # The installed YAML stubs leave this safe-loader method untyped.
            key = self.construct_object(key_node, deep=deep)  # type: ignore[no-untyped-call]
            try:
                if key in seen:
                    raise DescriptionError(
                        f"QFN YAML repeats a mapping key at {key_node.start_mark}"
                    )
                seen.add(key)
            except TypeError:
                raise DescriptionError("QFN YAML mapping keys must be scalar values") from None
        return super().construct_mapping(node, deep=deep)


@dataclass(frozen=True)
class QfnDescription:
    """A QFN with centered rows, flush contacts, and one centered exposed pad.

    ``pins_x`` counts contacts on each horizontal side. ``pins_y`` counts contacts
    on each vertical side. All dimensions use millimeters.
    """

    key: str
    body_x: TolerancedSize
    body_y: TolerancedSize
    body_height: TolerancedSize
    lead_length: TolerancedSize
    lead_width: TolerancedSize
    exposed_x: TolerancedSize
    exposed_y: TolerancedSize
    pitch_mm: float
    pins_x: int
    pins_y: int
    densities: tuple[LandProtrusion, ...]
    datasheet: str
    source_note: str
    paste_fraction: float
    paste_columns: int
    paste_rows: int
    minimum_copper_gap_mm: float = 0.2
    minimum_paste_web_mm: float = 0.2
    minimum_pad_gap_mm: float = 0.15
    variant: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.variant, str) or (
            self.variant and not SEMANTIC_SUFFIX_PATTERN.fullmatch(self.variant)
        ):
            raise DescriptionError(f"{self.key}: variant must be an uppercase name segment")
        for name in _DIMENSIONS:
            dimension = getattr(self, name)
            if not isinstance(dimension, TolerancedSize):
                raise DescriptionError(f"{self.key}: {name} must be a toleranced dimension")
            values = (dimension.minimum_mm, dimension.maximum_mm, dimension.effective_nominal_mm)
            if not all(math.isfinite(value) and value > 0 for value in values):
                raise DescriptionError(f"{self.key}: {name} must be finite and positive")
            if not dimension.minimum_mm <= dimension.effective_nominal_mm <= dimension.maximum_mm:
                raise DescriptionError(f"{self.key}: {name} nominal is outside its limits")
            if dimension.tolerance_rms_mm is not None:
                raise DescriptionError(f"{self.key}: {name} must state direct dimension limits")
        for name in ("pins_x", "pins_y", "paste_columns", "paste_rows"):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise DescriptionError(f"{self.key}: {name} must be a positive integer")
        for name in (
            "pitch_mm",
            "minimum_copper_gap_mm",
            "minimum_pad_gap_mm",
            "minimum_paste_web_mm",
            "paste_fraction",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise DescriptionError(f"{self.key}: {name} must be a number")
            if not math.isfinite(value) or value <= 0:
                raise DescriptionError(f"{self.key}: {name} must be finite and positive")
        if self.paste_fraction > 1:
            raise DescriptionError(f"{self.key}: paste_fraction must not exceed one")
        if not self.densities or any(not isinstance(d, LandProtrusion) for d in self.densities):
            raise DescriptionError(f"{self.key}: densities must name at least one IPC level")
        if len(set(self.densities)) != len(self.densities):
            raise DescriptionError(f"{self.key}: densities must not repeat")
        for name in ("key", "datasheet", "source_note"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise DescriptionError(f"{self.key}: {name} must contain text")
        for body, exposed, count in (
            (self.body_x, self.exposed_x, self.pins_x),
            (self.body_y, self.exposed_y, self.pins_y),
        ):
            if (count - 1) * self.pitch_mm + self.lead_width.maximum_mm > body.minimum_mm:
                raise DescriptionError(f"{self.key}: contacts extend beyond the body")
            if exposed.maximum_mm + 2 * self.lead_length.maximum_mm >= body.minimum_mm:
                raise DescriptionError(f"{self.key}: exposed pad meets peripheral contacts")
        if self.lead_width.maximum_mm >= self.pitch_mm:
            raise DescriptionError(f"{self.key}: adjacent contacts meet")

    @property
    def peripheral_count(self) -> int:
        """Return the count of contacts around the body."""
        return 2 * (self.pins_x + self.pins_y)


def qfn_from_mapping(key: str, raw: Any) -> QfnDescription:
    """Read a package and reject unknown fields, including unsupported geometries."""
    if not isinstance(raw, dict):
        raise DescriptionError(f"{key}: package must be a mapping")
    allowed = {field.name for field in fields(QfnDescription)} - {"key"}
    unknown = set(raw) - allowed
    if unknown:
        raise DescriptionError(f"{key}: unknown fields {sorted(map(str, unknown))}")
    required = allowed - {
        "minimum_copper_gap_mm",
        "minimum_pad_gap_mm",
        "minimum_paste_web_mm",
        "variant",
    }
    missing = required - set(raw)
    if missing:
        raise DescriptionError(f"{key}: missing fields {sorted(missing)}")
    values = dict(raw)
    for name in _DIMENSIONS:
        dimension = raw[name]
        if not isinstance(dimension, dict):
            raise DescriptionError(f"{key}.{name}: dimension must be a mapping")
        permitted = {"minimum", "maximum", "nominal", "tolerance"}
        if set(dimension) - permitted:
            raise DescriptionError(f"{key}.{name}: unknown dimension fields")
        if "tolerance" in dimension and set(dimension) != {"nominal", "tolerance"}:
            raise DescriptionError(f"{key}.{name}: use nominal and tolerance alone")
        if any(isinstance(v, bool) or not isinstance(v, int | float) for v in dimension.values()):
            raise DescriptionError(f"{key}.{name}: dimensions must contain numbers")
        if name == "body_height" and set(dimension) == {"maximum"}:
            # This is a maximum clearance envelope, not a zero manufacturing tolerance.
            dimension = {"minimum": dimension["maximum"], "maximum": dimension["maximum"]}
        values[name] = dimension_from(dimension, name, key)
    if not isinstance(raw["densities"], list):
        raise DescriptionError(f"{key}: densities must be a list")
    try:
        values["densities"] = tuple(LandProtrusion.from_text(str(d)) for d in raw["densities"])
    except ValueError as exc:
        raise DescriptionError(f"{key}: {exc}") from None
    return QfnDescription(key=key, **values)


def load_qfn_descriptions(path: Path) -> dict[str, QfnDescription]:
    """Load the packages mapping from a UTF-8 YAML file."""
    try:
        raw = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
    except yaml.YAMLError as exc:
        raise DescriptionError(f"Cannot read QFN YAML: {exc}") from None
    if not isinstance(raw, dict) or set(raw) != {"packages"}:
        raise DescriptionError("QFN description must contain only a packages mapping")
    packages = raw["packages"]
    if not isinstance(packages, dict) or not packages:
        raise DescriptionError("QFN packages must be a nonempty mapping")
    if any(not isinstance(key, str) for key in packages):
        raise DescriptionError("QFN package keys must be text")
    return {key: qfn_from_mapping(key, value) for key, value in packages.items()}
