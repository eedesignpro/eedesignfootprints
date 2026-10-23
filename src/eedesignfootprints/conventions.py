"""Conventions every generator in this package follows.

This module holds the conventions that more than one generator applies, so that two
generators cannot settle them differently: the names of the extra footprint fields, the
helper that writes one, and the choice of which part dimensions a 3D model shows.
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from eedesigncore import Footprint
from eedesigncore.common.models import Property

if TYPE_CHECKING:
    from eedesignfootprints.ipc.pads import TolerancedSize

__all__ = [
    "GENERATOR_FIELD",
    "GENERATOR_SEPARATOR",
    "HEIGHT_BASIS_FIELD",
    "HIDDEN_FIELD_LAYER",
    "MODEL_DIMENSIONS_FIELD",
    "ModelDimensions",
    "generator_stamp",
    "get_field",
    "set_hidden_field",
]

GENERATOR_FIELD = "Generator"
"""The footprint field naming the generator and the tree version that built it.

The file header also carries ``generator`` and ``generator_version``, but KiCad rewrites
the header when a person saves the footprint. A field survives that save, and it travels
with the footprint onto a board, so a reader of a board can still find which generator and
which version made the part.
"""

GENERATOR_SEPARATOR = "@"
"""Joins the generator name and the version in :data:`GENERATOR_FIELD`."""

MODEL_DIMENSIONS_FIELD = "Model Dimensions"
"""The footprint field naming which part dimensions the 3D model was built from.

The value is one of :class:`ModelDimensions`. It travels from the library into a design, so
whoever opens a board in 3D knows whether the body they see is the smallest, the typical
or the largest part that fits the land pattern.
"""

HEIGHT_BASIS_FIELD = "Height Basis"
"""The footprint field naming which body height the IPC name encodes.

A chip resistor name encodes the nominal height. A capacitor, inductor, ferrite bead or QFN
name encodes the maximum height, because the height range of those parts is wide. The
field says which one, so a reader does not have to know the family rule.
"""

HIDDEN_FIELD_LAYER = "F.Fab"
"""The layer a new hidden field uses when the footprint holds no hidden field to copy."""


def generator_stamp(tool: str, generator: str, version: str) -> str:
    """Return the :data:`GENERATOR_FIELD` value, for example ``eedesignfootprints:chip@0.1.0``."""
    return f"{tool}:{generator}{GENERATOR_SEPARATOR}{version}"


def get_field(footprint: Footprint, name: str) -> str | None:
    """Return the value of field ``name``, or None when the footprint has no such field."""
    for prop in footprint.properties:
        if prop.name == name:
            return prop.value
    return None


def set_hidden_field(footprint: Footprint, name: str, value: str) -> None:
    """Set the hidden field ``name`` to ``value``, and add the field when it is absent.

    A new field copies an existing hidden field, so its layer and its text size match the
    rest of the file. Without one, the field goes on :data:`HIDDEN_FIELD_LAYER`.
    """
    for prop in footprint.properties:
        if prop.name == name:
            prop.value = value
            return

    template = next((p for p in footprint.properties if not p.visible), None)
    if template is not None:
        new = template.model_copy(deep=True)
    else:
        new = Property(name=name, value=value, layer=HIDDEN_FIELD_LAYER)
    new.name = name
    new.value = value
    new.position = (0.0, 0.0)
    new.angle = 0.0
    new.visible = False
    new.show_name = False
    footprint.properties.append(new)


class ModelDimensions(str, Enum):
    """Which end of the part tolerance a 3D model was built from.

    **Every generator that builds a model must choose, and no value is a default.** A body
    is a range, not a number, and the three ends answer different questions:

    - ``MINIMUM`` shows the least material. It answers whether a joint still reaches.
    - ``NOMINAL`` shows the typical part. It photographs well and it interferes with nothing.
    - ``MAXIMUM`` shows the largest part the land pattern must accept. **It is the one that
      answers a clearance question**, because a neighbour that clears the maximum body
      clears every part that ships.

    The chip and QFN generators pick ``MAXIMUM``.
    """

    MINIMUM = "minimum"
    NOMINAL = "nominal"
    MAXIMUM = "maximum"

    def of(self, size: TolerancedSize) -> float:
        """The millimeter value this choice selects from a toleranced dimension."""
        if self is ModelDimensions.MINIMUM:
            return size.minimum_mm
        if self is ModelDimensions.MAXIMUM:
            return size.maximum_mm
        return size.effective_nominal_mm
