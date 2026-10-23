"""Where a generated footprint and its 3D model go on disk, and how the footprint names
its model.

A generator writes two files per footprint: ``<name>.kicad_mod`` into a ``.pretty``
folder, and ``<name>.step`` into a model folder. The footprint holds a path to its model.
That path is a text pattern the caller can change, because each library keeps its models
in its own place.

THE DEFAULT MODEL PATH

The default pattern is ``${EEDESIGNFOOTPRINTS_3DMODEL_DIR}/{name}.step``. ``{name}``
becomes the footprint name. ``${EEDESIGNFOOTPRINTS_3DMODEL_DIR}`` is a KiCad path variable.
Set it in KiCad, under Preferences, Configure Paths, to the folder the ``.step`` files are
in. A caller that wants
another form passes its own pattern, for example
``${KICAD10_3DMODEL_DIR}/Resistor_SMD.3dshapes/{name}.step``.

Writing a file replaces any file of the same name. Nothing here keeps an old version.
"""

from __future__ import annotations

from pathlib import Path

from eedesigncore import Footprint

__all__ = [
    "DEFAULT_MODEL_DIRNAME",
    "DEFAULT_MODEL_PATH_PATTERN",
    "FOOTPRINT_EXTENSION",
    "MODEL_DIR_VARIABLE",
    "MODEL_EXTENSION",
    "MODEL_NAME_PLACEHOLDER",
    "model_pointer",
    "write_footprint",
]

FOOTPRINT_EXTENSION = ".kicad_mod"
"""The file type KiCad uses for one footprint."""

MODEL_EXTENSION = ".step"
"""The file type of the 3D model a generator writes."""

MODEL_NAME_PLACEHOLDER = "{name}"
"""The text in a model path pattern that becomes the footprint name."""

MODEL_DIR_VARIABLE = "EEDESIGNFOOTPRINTS_3DMODEL_DIR"
"""The KiCad path variable the default model path pattern starts with."""

DEFAULT_MODEL_PATH_PATTERN = f"${{{MODEL_DIR_VARIABLE}}}/{MODEL_NAME_PLACEHOLDER}{MODEL_EXTENSION}"
"""The model path a footprint holds unless the caller gives another pattern."""

DEFAULT_MODEL_DIRNAME = "3dmodels"
"""The model folder under the output folder, unless the caller gives another folder."""


def model_pointer(name: str, pattern: str = DEFAULT_MODEL_PATH_PATTERN) -> str:
    """Return the model path for footprint ``name``, from ``pattern``.

    Raises:
        ValueError: ``pattern`` does not hold :data:`MODEL_NAME_PLACEHOLDER`. Without it,
            every footprint would point at the same model.
    """
    if MODEL_NAME_PLACEHOLDER not in pattern:
        raise ValueError(
            f"the model path pattern {pattern!r} does not hold {MODEL_NAME_PLACEHOLDER}"
        )
    return pattern.replace(MODEL_NAME_PLACEHOLDER, name)


def write_footprint(footprint: Footprint, footprint_dir: Path) -> Path:
    """Write ``footprint`` as ``<fp_id>.kicad_mod`` in ``footprint_dir``. Return the path.

    The folder is made when it is absent. A file of the same name is replaced.
    """
    footprint_dir.mkdir(parents=True, exist_ok=True)
    target = footprint_dir / f"{footprint.fp_id}{FOOTPRINT_EXTENSION}"
    footprint.to_file(target)
    return target
