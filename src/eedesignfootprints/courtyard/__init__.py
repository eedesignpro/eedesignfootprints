"""
eedesignfootprints.courtyard — the courtyard engine.

Two entry points. ``eedesignfootprints.courtyard.generate.add_courtyard`` draws the
courtyard for a footprint generator. ``eedesignfootprints-courtyard``
(``eedesignfootprints.courtyard.cli``) redraws the courtyard of existing ``.kicad_mod``
files in a folder. This code was a separate package before it moved into
``eedesignfootprints``.
"""

from eedesignfootprints.courtyard.api import CourtyardGenerator, FileResult
from eedesignfootprints.courtyard.config_loader import Config, load_config

__all__ = ["CourtyardGenerator", "FileResult", "Config", "load_config"]
