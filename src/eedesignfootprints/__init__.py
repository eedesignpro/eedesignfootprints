"""Parametric KiCad footprint generators.

A generator turns a declarative package description into a `.kicad_mod` file and, for a
purchased part, a `.step` 3D model. This package owns the generators and the package
descriptions. It writes no S-expression token by hand: `eedesigncore` owns reading and
writing a `.kicad_mod` file. The subpackage `eedesignfootprints.courtyard` derives the courtyard.
"""

__all__: list[str] = []
