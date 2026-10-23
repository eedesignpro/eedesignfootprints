"""Load the IPC land pattern class table and expose it as typed data.

`ipc7351b.yaml` is the table. This module reads it and nothing else: it computes no
geometry and it decides no policy. `pads.py` does the arithmetic.

**A level is named, never defaulted.** `IPC-7351B` calls the three levels A, B and C,
where A is the most material. The letters run backwards against intuition, so this module
uses the standard's own words: ``least``, ``nominal``, ``most``. A caller states which one
it wants, because the choice changes every dimension the land pattern carries.

**The level measures land protrusion, not board density, and the two run opposite.**
``least`` protrusion gives the smallest pads and the highest board density.
`LandProtrusion.board_density` states the density, and `LandProtrusion.from_text` accepts
either spelling.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

TABLE_RESOURCE = "ipc7351b.yaml"


class LandProtrusion(str, Enum):
    """An IPC-7351B land protrusion level, by the standard's own word for it.

    **The word measures material, not density, and the two run opposite.** ``LEAST`` is the
    least land protrusion, which makes the smallest pads and therefore the highest board
    density. Naming this enum `Density` made ``LEAST`` read as "least density" and mean the
    exact opposite. Operator correction, 2026-08-31.

    | Member | IPC level | Land protrusion | Board density | Name suffix |
    |---|---|---|---|---|
    | ``MOST`` | A | maximum | low | ``M`` |
    | ``NOMINAL`` | B | median | medium | ``N`` |
    | ``LEAST`` | C | minimum | **high** | ``L`` |

    Use `board_density` when writing for a human, and the member name when writing about
    the standard.
    """

    LEAST = "least"
    NOMINAL = "nominal"
    MOST = "most"

    @property
    def ipc_letter(self) -> str:
        """The IPC-7351B level letter. Level A is the most material, not the least."""
        return {
            LandProtrusion.LEAST: "C",
            LandProtrusion.NOMINAL: "B",
            LandProtrusion.MOST: "A",
        }[self]

    @property
    def name_suffix(self) -> str:
        """The character an IPC-7351B package name ends with."""
        return {
            LandProtrusion.LEAST: "L",
            LandProtrusion.NOMINAL: "N",
            LandProtrusion.MOST: "M",
        }[self]

    @property
    def board_density(self) -> str:
        """The board density this level produces. The inverse of the land protrusion."""
        return {
            LandProtrusion.LEAST: "high",
            LandProtrusion.NOMINAL: "medium",
            LandProtrusion.MOST: "low",
        }[self]

    @classmethod
    def from_text(cls, text: str) -> LandProtrusion:
        """Resolve a level from the IPC word, the board density, or the level letter.

        A reader thinks in board density and the standard names land protrusion, so both
        spellings are accepted. ``high`` and ``least`` are the same level.

        Raises:
            ValueError: The text names no level. The message lists every accepted spelling.
        """
        key = text.strip().lower()
        for level in cls:
            if key in {level.value, level.board_density, level.ipc_letter.lower()}:
                return level
        accepted = ", ".join(f"{lvl.value}/{lvl.board_density}/{lvl.ipc_letter}" for lvl in cls)
        raise ValueError(f"{text!r} names no land protrusion level. Accepted: {accepted}")


@dataclass(frozen=True)
class Offsets:
    """The fillet goals and courtyard excess for one class at one land protrusion level.

    Every value is in millimeters. ``side`` may be negative, which pulls the pad inside
    the lead edge.
    """

    toe: float
    heel: float
    side: float
    courtyard: float


@dataclass(frozen=True)
class RoundBase:
    """The increment each computed dimension rounds to, in millimeters."""

    toe: float
    heel: float
    side: float


@dataclass(frozen=True)
class Fabrication:
    """The fabricator's tolerances, F and P in the IPC formulas.

    These are house values rather than IPC table data. A fabricator change moves them.
    """

    manufacturing_tolerance: float
    placement_tolerance: float


@dataclass(frozen=True)
class IpcClass:
    """One land pattern class, at all three land protrusion levels."""

    name: str
    style: str
    applies_to: str
    standard: str
    heel_toe_exchanged: bool
    round_base: RoundBase
    _offsets: dict[LandProtrusion, Offsets]

    def offsets(self, level: LandProtrusion) -> Offsets:
        """Return the fillet goals for ``level``."""
        return self._offsets[level]


@dataclass(frozen=True)
class IpcTable:
    """The whole table, plus the fabrication tolerances that apply to every class."""

    table_version: str
    standard: str
    fabrication: Fabrication
    classes: dict[str, IpcClass]

    def get(self, class_name: str) -> IpcClass:
        """Return the class named ``class_name``.

        Raises:
            KeyError: No such class. The message names every class the table holds, so a
                typo in a package description is diagnosable without opening the YAML.
        """
        try:
            return self.classes[class_name]
        except KeyError:
            known = ", ".join(sorted(self.classes))
            raise KeyError(
                f"no IPC class named {class_name!r}. The table holds: {known}"
            ) from None


def _offsets_from(raw: dict[str, Any]) -> Offsets:
    return Offsets(
        toe=float(raw["toe"]),
        heel=float(raw["heel"]),
        side=float(raw["side"]),
        courtyard=float(raw["courtyard"]),
    )


def load_table(path: Path | str | None = None) -> IpcTable:
    """Load the IPC class table.

    Args:
        path: An override table. Omitted, the table shipped inside this package is used,
            which is the normal case. A test passes a path to exercise a synthetic class.
    """
    if path is None:
        text = resources.files(__package__).joinpath(TABLE_RESOURCE).read_text("utf-8")
    else:
        text = Path(path).read_text(encoding="utf-8")

    raw = yaml.safe_load(text)
    default_standard = str(raw["standard"])

    classes: dict[str, IpcClass] = {}
    for class_name, body in raw["classes"].items():
        classes[class_name] = IpcClass(
            name=class_name,
            style=str(body["style"]),
            applies_to=str(body["applies_to"]),
            standard=str(body.get("standard", default_standard)),
            heel_toe_exchanged=bool(body.get("heel_toe_exchanged", False)),
            round_base=RoundBase(
                toe=float(body["round_base"]["toe"]),
                heel=float(body["round_base"]["heel"]),
                side=float(body["round_base"]["side"]),
            ),
            _offsets={d: _offsets_from(body[d.value]) for d in LandProtrusion},
        )

    fab = raw["fabrication"]
    return IpcTable(
        table_version=str(raw["table_version"]),
        standard=default_standard,
        fabrication=Fabrication(
            manufacturing_tolerance=float(fab["manufacturing_tolerance"]),
            placement_tolerance=float(fab["placement_tolerance"]),
        ),
        classes=classes,
    )
