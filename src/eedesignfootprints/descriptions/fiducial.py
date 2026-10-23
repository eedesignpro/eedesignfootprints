"""The declarative package description for a parametric fiducial.

A fiducial description states two raw numbers, not a toleranced range. There is no
manufacturer datasheet to tolerance against: the description states the copper diameter
and the mask margin directly, and every other dimension is derived from them.

    Fiducial_1mm_Mask2mm:
      copper_diameter_mm: 1.0
      mask_margin_mm: 0.5
      official_level: A
      notes: Matches the official KiCad Fiducial.pretty Level A size.

**Nothing here has a silent default.** A missing field raises and names itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import yaml


class DescriptionError(ValueError):
    """A fiducial description is missing a field, or states one that cannot be read."""


@dataclass(frozen=True)
class FiducialDescription:
    """One fiducial size, as two raw dimensions. Every length is in millimeters."""

    key: str
    copper_diameter_mm: float
    mask_margin_mm: float
    official_level: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if self.copper_diameter_mm <= 0:
            raise DescriptionError(
                f"{self.key}: copper_diameter_mm {self.copper_diameter_mm} is not positive"
            )
        if self.mask_margin_mm <= 0:
            raise DescriptionError(
                f"{self.key}: mask_margin_mm {self.mask_margin_mm} is not positive"
            )

    @property
    def mask_diameter_mm(self) -> float:
        """The soldermask opening. KiCad's own Fiducial.pretty formula: Cu + 2 x margin."""
        return self.copper_diameter_mm + 2 * self.mask_margin_mm


def _require(raw: dict[str, Any], key: str, where: str) -> Any:
    try:
        return raw[key]
    except KeyError:
        raise DescriptionError(f"{where}: no {key!r}") from None


def fiducial_from_mapping(key: str, raw: dict[str, Any]) -> FiducialDescription:
    """Build one `FiducialDescription` from a parsed mapping."""
    if not isinstance(raw, dict):
        raise DescriptionError(f"{key}: is not a mapping")

    return FiducialDescription(
        key=key,
        copper_diameter_mm=float(_require(raw, "copper_diameter_mm", key)),
        mask_margin_mm=float(_require(raw, "mask_margin_mm", key)),
        official_level=raw.get("official_level"),
        notes=str(raw.get("notes", "")),
    )


DESCRIPTION_FILENAME = "fiducial_sizes.yaml"
"""The one packaged fiducial size table."""

DESCRIPTION_SUBDIR = "fiducial"
"""Lives in its own subdirectory, not flat under `descriptions/`.

`eedesignfootprints.descriptions.chip.packaged_descriptions` scans every top-level `.yaml` file in
this package and loads each one as a chip description. A fiducial size table sitting flat
beside `chip_resistors.yaml` would be swept into that scan and fail to load as a chip.
"""


def default_description_path() -> Path:
    """The packaged fiducial size table, shipped inside this repository."""
    return Path(str(resources.files(__package__) / DESCRIPTION_SUBDIR / DESCRIPTION_FILENAME))


def load_fiducial_descriptions(path: Path | str | None = None) -> dict[str, FiducialDescription]:
    """Load every fiducial description in a YAML file, keyed by its own name.

    Defaults to the packaged size table.

    Raises:
        DescriptionError: The file holds no mapping, or an entry is malformed.
    """
    source = Path(path) if path is not None else default_description_path()
    text = source.read_text(encoding="utf-8")
    raw = yaml.safe_load(text)

    if not isinstance(raw, dict):
        raise DescriptionError(f"{source}: holds no mapping of fiducial descriptions")

    return {key: fiducial_from_mapping(key, body) for key, body in raw.items()}
