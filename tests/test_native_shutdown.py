"""Require a clean process around the native CAD dependency."""

import subprocess
import sys

import pytest

RESTRICTED = ("cadquery", "casadi", "nlopt")
"""Modules that must never load.

`cadquery` loads `casadi`, and the casadi wheel ships METIS 4.0.3, whose license allows
commercial use only for evaluation. `nlopt` came in with CadQuery too.
"""


@pytest.mark.parametrize(
    "imports",
    ["import OCP", "import eedesignfootprints.models.solid", "import eedesignfootprints.models"],
)
def test_native_imports_exit_normally_and_load_no_restricted_module(imports):
    """The import exits with status 0 and leaves no restricted module loaded."""
    probe = (
        f"{imports}; import sys; "
        f"print('loaded', sorted(m for m in {RESTRICTED!r} if m in sys.modules), flush=True)"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, (
        f"Native shutdown status {result.returncode & 0xFFFFFFFF:#x}\n{result.stderr}"
    )
    assert "loaded []" in result.stdout, result.stdout
