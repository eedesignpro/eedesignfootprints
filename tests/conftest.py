"""Shared pytest fixtures.

`tests/` carries no `__init__.py`, deliberately. A test module must not depend on being
importable by name. `pyproject.toml` sets `mypy_path` and `explicit_package_bases` so mypy
still resolves the `tests.*` override.
"""
