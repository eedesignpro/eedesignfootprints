"""Build an IPC-7351B package name, and compose the footprint name around it.

The IPC name is the base name. A semantic suffix may follow it, and a caller may add a
marker after that:

    RESC1005X35N _CUST _MARK
    |__________| |___| |___|
     IPC base    custom optional marker

With no semantic suffix and no marker, the footprint name is the IPC name alone. The
semantic suffix sits after the IPC name, so the IPC name stays parseable off the first
underscore.

**The two dimensional scales in an IPC name differ, and that is the standard.** Body
length and width use units of 0.1 mm. Height uses units of 0.01 mm. `RESC1608X55N` is a
1.6 x 0.8 mm body 0.55 mm tall. Nothing here corrects the asymmetry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from eedesignfootprints.ipc.rules import LandProtrusion

#: The IPC-7351B family prefix per package style. IPC assigns these, and a new family
#: needs the standard's own letters rather than an invented abbreviation.
FAMILY_PREFIXES = {
    "resistor_chip": "RESC",
    "capacitor_chip": "CAPC",
    "inductor_chip": "INDC",
    "ferrite_bead_chip": "BEADC",
    "diode_chip": "DIOC",
    "fuse_chip": "FUSC",
}

#: A semantic suffix names why a footprint departs from the plain IPC land pattern. It is
#: upper case, and it uses no underscore, because the underscore separates the segments.
#:
#: A suffix names a real departure such as a trimmed land or a one-off. This package builds
#: no hand-soldering variant.
SEMANTIC_SUFFIX_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9-]*$")


def plane_code(value_mm: float) -> str:
    """Encode a body length or width, in units of 0.1 mm, as two digits."""
    return f"{round(value_mm * 10):02d}"


def height_code(value_mm: float) -> str:
    """Encode a body height, in units of 0.01 mm, as two digits.

    The scale differs from `plane_code`, per IPC-7351B. See the module docstring.
    """
    return f"{round(value_mm * 100):02d}"


def ipc_base_name(
    *,
    family: str,
    body_length_mm: float,
    body_width_mm: float,
    body_height_mm: float,
    level: LandProtrusion,
) -> str:
    """Return the IPC-7351B package name for a two-terminal chip.

    Args:
        family: A key of `FAMILY_PREFIXES`.
        body_length_mm: Nominal body length.
        body_width_mm: Nominal body width.
        body_height_mm: Nominal body height.
        level: The land protrusion level. Its letter ends the name.

    Raises:
        KeyError: The family has no IPC prefix in `FAMILY_PREFIXES`.
    """
    try:
        prefix = FAMILY_PREFIXES[family]
    except KeyError:
        known = ", ".join(sorted(FAMILY_PREFIXES))
        raise KeyError(f"no IPC prefix for family {family!r}. Known families: {known}") from None

    return (
        f"{prefix}"
        f"{plane_code(body_length_mm)}"
        f"{plane_code(body_width_mm)}"
        f"X{height_code(body_height_mm)}"
        f"{level.name_suffix}"
    )


@dataclass(frozen=True)
class AssetName:
    """The parts of a footprint name, and the composed base."""

    ipc_base: str
    semantic: str | None
    marker: str | None
    base: str


def compose_base(
    *, ipc_base: str, marker: str | None = None, semantic: str | None = None
) -> AssetName:
    """Compose the footprint name from an IPC name, an optional semantic suffix, a marker.

    Args:
        ipc_base: The IPC-7351B name, from `ipc_base_name`.
        marker: An optional last segment, without its leading underscore. None, the
            default, adds no segment, so the name is the IPC name and the semantic suffix.
        semantic: An optional segment naming why this footprint departs from the plain IPC
            land pattern. Upper case, no underscore.

    Raises:
        ValueError: The semantic suffix is empty or holds a character that would break the
            segment split.
    """
    if semantic is not None and not SEMANTIC_SUFFIX_PATTERN.fullmatch(semantic):
        raise ValueError(
            f"semantic suffix {semantic!r} must be upper case alphanumeric, may hold a "
            "hyphen, and must hold no underscore"
        )

    segments = [ipc_base, *([semantic] if semantic else []), *([marker] if marker else [])]
    return AssetName(
        ipc_base=ipc_base,
        semantic=semantic,
        marker=marker,
        base="_".join(segments),
    )


def parse_ipc_base(name: str) -> str:
    """Return the IPC portion of a composed name.

    The IPC name holds no underscore, so it is everything before the first one.
    """
    return name.split("_", 1)[0]
