"""Generate ceramic chip capacitors with the shared IPC chip calculations.

RERUN THIS GENERATOR
--------------------
    .venv\\Scripts\\python.exe -m eedesignfootprints.generators.capacitor \\
        --output-dir "path/to/library" --config chip_capacitors

Add --dry-run to build without writing any file.
The preview stays in .preview. Each footprint and its STEP model are written together.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence

from eedesignfootprints.generators.chip import main as chip_main

DEFAULT_DESCRIPTIONS = "chip_capacitors"
DEFAULT_CATEGORY = "Capacitor_SMD.pretty"


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ceramic capacitor descriptions through the shared chip generator."""
    return chip_main(
        argv,
        default_descriptions=DEFAULT_DESCRIPTIONS,
        default_category=DEFAULT_CATEGORY,
        expected_family="capacitor_chip",
    )


if __name__ == "__main__":
    sys.exit(main())
