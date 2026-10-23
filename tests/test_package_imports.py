"""The package imports, and its subpackages exist.

This is the only test at iteration 0. It proves the layout and the editable install, so a
later suite starts from a known-good import path.
"""

import importlib


def test_root_package_imports() -> None:
    module = importlib.import_module("eedesignfootprints")
    assert module.__all__ == []


def test_subpackages_import() -> None:
    for name in ("generators", "geometry", "descriptions"):
        importlib.import_module(f"eedesignfootprints.{name}")
