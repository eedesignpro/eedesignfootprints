"""Require normal process shutdown after loading the native CAD dependencies."""

import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "imports", ["import casadi, nlopt", "import nlopt, casadi", "import cadquery"]
)
def test_native_imports_exit_normally(imports):
    """Catch CasADi issue 4403 even when every in-process assertion passes."""
    result = subprocess.run(
        [sys.executable, "-c", f"{imports}; print('imports complete', flush=True)"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, (
        f"Native shutdown status {result.returncode & 0xFFFFFFFF:#x}\n{result.stderr}"
    )
    assert "imports complete" in result.stdout
