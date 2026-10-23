"""
Shared pytest fixtures for the courtyard test suite.
"""

import base64
from pathlib import Path

import pytest
from shapely.geometry import Polygon

from eedesignfootprints.courtyard.config_loader import Config
from eedesignfootprints.courtyard.parser import parse_expression

FIXTURES_DIR = Path(__file__).parent / "fixtures"

# --- file-based fixtures -------------------------------------------------


def fixture_path(name: str) -> Path:
    """Return the absolute path of a fixture file."""
    return FIXTURES_DIR / name


def fixture_text(name: str) -> str:
    """Return the raw text of a fixture file."""
    return fixture_path(name).read_text(encoding="utf-8")


def fixture_node(name: str) -> list:
    """Return the parsed footprint s-expression for a fixture file."""
    return parse_expression(fixture_text(name))


@pytest.fixture
def minimal_node() -> list:
    """Minimal footprint file in .kicad_mod extension."""
    return fixture_node("minimal.kicad_mod")


@pytest.fixture
def pad_node() -> list:
    """Two SMD pads, no graphics. Used for pad-extraction and pad-union tests."""
    return fixture_node("with_pads.kicad_mod")


@pytest.fixture
def courtyard_old_node() -> list:
    """
    Two pads and a 6x2 rectangular outline on User.15.
    This is the auto-valid case, used to test that build_candidates returns auto_courtyard_old
    and _review_gui is bypassed.
    """
    return fixture_node("with_courtyard_old.kicad_mod")


@pytest.fixture
def assembly_node() -> list:
    """Two pads and a 7x3 rectangular outline on User.13. Used to test the assembly_cu candidate
    path."""
    return fixture_node("with_assembly.kicad_mod")


@pytest.fixture
def sample_config_path() -> Path:
    return fixture_path("sample_config.yaml")


@pytest.fixture
def default_config() -> Config:
    """A vanilla Config with built-in defaults."""
    return Config()


# --- in-memory s-expression builders -------------------------------------
# Helpers for tests that need a pad or fp_line without writing a fixture file.


def make_pad_node(
    ref: str = "1",
    at: tuple[float, float] = (0.0, 0.0),
    size: tuple[float, float] = (1.0, 1.0),
    rotation: float = 0.0,
) -> list:
    """Build a minimal valid pad s-expression node."""
    return [
        "pad",
        ref,
        "smd",
        "rect",
        ["at", at[0], at[1], rotation],
        ["size", size[0], size[1]],
        ["layers", "F.Cu", "F.Paste", "F.Mask"],
    ]


def make_fp_line(
    start: tuple[float, float],
    end: tuple[float, float],
    layer: str = "User.15",
    width: float = 0.05,
) -> list:
    """Build an fp_line node on the given layer."""
    return [
        "fp_line",
        ["start", start[0], start[1]],
        ["end", end[0], end[1]],
        ["stroke", ["width", width], ["type", "default"]],
        ["layer", layer],
    ]


def make_embedded_step_node(payload: bytes, name: str = "model.STEP") -> list:
    """Build an (embedded_files (file (name ...) (data ...))) node.

    ``payload`` is the raw STEP bytes; the helper base64-encodes them so the
    result mirrors what KiCad's parser would produce.
    """
    b64 = base64.b64encode(payload).decode("ascii")
    return [
        "embedded_files",
        [
            "file",
            ["name", name],
            ["data", b64],
        ],
    ]


# --- geometry fixtures ---------------------------------------------------


@pytest.fixture
def rect_10x10() -> Polygon:
    """Axis-aligned 10x10 rectangle centered on the origin."""
    return Polygon([(-5, -5), (5, -5), (5, 5), (-5, 5)])


@pytest.fixture
def unit_square() -> Polygon:
    """Unit square at the origin."""
    return Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])


@pytest.fixture
def triangle() -> Polygon:
    """Right triangle"""
    return Polygon([(0, 0), (1, 0), (0, 1)])


# --- write-test helpers --------------------------------------------------


@pytest.fixture
def tmp_footprint_path(tmp_path: Path) -> Path:
    """Pre-built path under tmp_path for export-side tests."""
    return tmp_path / "tmp.kicad_mod"


@pytest.fixture
def copied_fixture(tmp_path: Path):
    """
    Factory that copies a fixture file into `tmp_path` and returns its new path.
    Use this when a test writes back to the file so the original fixture stays untouched.
    """

    def _copy(name: str) -> Path:
        destination = tmp_path / name
        destination.write_text(fixture_text(name), encoding="utf-8")
        return destination

    return _copy
