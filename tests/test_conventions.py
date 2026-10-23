"""Enforce the two conventions `CLAUDE.md` says a test enforces.

A convention nothing checks is a suggestion. Both rules below are stated in `CLAUDE.md`,
section "Coding Conventions", and each names this file.
"""

from __future__ import annotations

import ast
import importlib
import pkgutil
from pathlib import Path

import pytest

import eedesignfootprints
import eedesignfootprints.generators

SOURCE_ROOT = Path(eedesignfootprints.__file__).parent
RERUN_MARKER = "RERUN THIS GENERATOR"


def generator_modules() -> list[str]:
    """Every module under `eedesignfootprints.generators`, excluding the package itself."""
    return [
        info.name
        for info in pkgutil.iter_modules(eedesignfootprints.generators.__path__)
        if not info.ispkg
    ]


def source_files() -> list[Path]:
    return sorted(SOURCE_ROOT.rglob("*.py"))


def test_there_is_at_least_one_generator():
    """Guard the guard. An empty list would make the next test vacuous."""
    assert generator_modules()


@pytest.mark.parametrize("module_name", generator_modules())
def test_every_generator_documents_how_to_rerun_it(module_name):
    """`CLAUDE.md`: every generator carries a pasteable command line in its docstring.

    An operator who finds a wrong footprint needs to rerun the thing that made it, without
    reading the source to reconstruct the arguments.
    """
    module = importlib.import_module(f"eedesignfootprints.generators.{module_name}")
    doc = module.__doc__ or ""

    assert RERUN_MARKER in doc, f"{module_name}: no {RERUN_MARKER!r} block"

    block = doc.split(RERUN_MARKER, 1)[1]
    assert "python" in block, f"{module_name}: the block names no interpreter"
    assert f"eedesignfootprints.generators.{module_name}" in block, (
        f"{module_name}: the command line does not name this module, so pasting it would "
        "run something else"
    )
    assert "--dry-run" in block, f"{module_name}: the block does not mention --dry-run"


@pytest.mark.parametrize("path", source_files(), ids=lambda p: p.name)
def test_no_source_file_leaks_a_validation_value(path):
    """`CLAUDE.md`: report a Pydantic `ValidationError` with `str(exc)`.

    `exc.errors()` and `exc.json()` both carry the input that failed, and Pydantic applies
    no length limit. A rejected embedded font or a base64 model payload would become one
    unbounded log line. `eedesigncore` guidance, 2026-08-26.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in {"errors", "json"}:
            target = ast.unparse(func.value)
            pytest.fail(
                f"{path.name}:{node.lineno} calls .{func.attr}() on {target!r}. "
                "If that is a ValidationError, use str(exc): both errors() and json() "
                "carry the untruncated input value"
            )
