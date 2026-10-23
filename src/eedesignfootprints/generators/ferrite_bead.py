"""Generate parametric chip ferrite-bead footprints and STEP models.

RERUN THIS GENERATOR
--------------------
    .venv\\Scripts\\python.exe -m eedesignfootprints.generators.ferrite_bead \\
        --output-dir "path/to/library" --config chip_ferrite_beads

Add --dry-run to check without writing any file.
Previews stay under this project's .preview directory.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence

from eedesignfootprints.generators.chip import main as chip_main

DEFAULT_DESCRIPTIONS = "chip_ferrite_beads"
DEFAULT_CATEGORY = "Ferrite_Bead.pretty"


def main(argv: Sequence[str] | None = None) -> int:
    """Generate ferrite beads through the shared IPC and write steps."""
    return chip_main(
        argv,
        default_descriptions=DEFAULT_DESCRIPTIONS,
        default_category=DEFAULT_CATEGORY,
        expected_family="ferrite_bead_chip",
    )


if __name__ == "__main__":
    sys.exit(main())
