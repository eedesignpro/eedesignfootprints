"""
Unit tests for eedesignfootprints.courtyard.config_loader.

Coverage:
- Input handling: missing file, empty file, malformed YAML, non-dict root.
- Edge cases: case-insensitive keys, unknown keys ignored, non-string keys,
    scalar vs list coercion for blacklist, int vs float coercion for outset_mm.
- Defaults: any missing key in YAML retains its dataclass default.
"""

import math
from pathlib import Path

import pytest

from eedesignfootprints.courtyard.config_loader import Config, load_config

# --- helpers --------------------------------------------------------------


def write_yaml(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(content, encoding="utf-8")
    return path


class TestFileHandling:
    """Defaults are preserved when the file is unavailable or unparseable."""

    def test_missing_file_returns_defaults(self, tmp_path):
        config = load_config(tmp_path / "nonexistent.yaml")
        assert config == Config()

    def test_empty_file_returns_defaults(self, tmp_path):
        path = write_yaml(tmp_path, "")
        assert load_config(path) == Config()

    def test_malformed_yaml_returns_defaults_with_warning(self, tmp_path):
        path = write_yaml(tmp_path, "ke: [unclosed list\n")
        with pytest.warns(RuntimeWarning, match="Could not parse YAML"):
            assert load_config(path) == Config()

    def test_scalar_at_root_returns_defaults(self, tmp_path):
        path = write_yaml(tmp_path, "42\n")
        assert load_config(path) == Config()


class TestKeyHandling:
    def test_mixed_upper_and_lower_case(self, tmp_path):
        path = write_yaml(tmp_path, "Courtyard_Old: User.25\n")
        config = load_config(path)
        assert config.courtyard_old == "User.25"

    def test_unknown_key_ignored(self, tmp_path):
        path = write_yaml(tmp_path, "unknown_field: 99\n")
        assert load_config(path) == Config()

    def test_non_string_key_ignored(self, tmp_path):
        path = write_yaml(tmp_path, "42: hello\noutset_mm: 0.3\n")
        config = load_config(path)
        assert math.isclose(config.outset_mm, 0.3, abs_tol=1e-9)


class TestTypeCoercion:
    def test_float_field_accepts_yaml_int(self, tmp_path):
        # YAML int 1 -> float 1.0 because outset_mm is declared float.
        path = write_yaml(tmp_path, "outset_mm: 1\n")
        config = load_config(path)
        assert math.isclose(config.outset_mm, 1.0, abs_tol=1e-9)
        assert isinstance(config.outset_mm, float)

    def test_float_field_accepts_quoted_string_number(self, tmp_path):
        path = write_yaml(tmp_path, 'outset_mm: "0.75"\n')
        config = load_config(path)
        assert math.isclose(config.outset_mm, 0.75, abs_tol=1e-9)

    def test_list_field_accepts_null_as_empty(self, tmp_path):
        path = write_yaml(tmp_path, "blacklist:\n")
        config = load_config(path)
        assert config.blacklist == []

    def test_list_strips_whitespace_from_items(self, tmp_path):
        path = write_yaml(tmp_path, "blacklist:\n  - '  spaced.kicad_mod  '\n")
        config = load_config(path)
        assert config.blacklist == ["spaced.kicad_mod"]

    def test_malformed_value_keeps_default(self, tmp_path):
        path = write_yaml(tmp_path, "outset_mm: not_a_number\n")
        with pytest.warns(RuntimeWarning, match="Bad config value"):
            config = load_config(path)
        assert math.isclose(config.outset_mm, Config().outset_mm, abs_tol=1e-9)


class TestRealisticConfig:
    """Smoke test against the sample fixture in tests/fixtures/."""

    def test_sample_yaml_loads_completely(self, sample_config_path):
        config = load_config(sample_config_path)
        assert math.isclose(config.outset_mm, 0.5, abs_tol=1e-9)
        assert config.assembly == "User.13"
        assert config.courtyard_old == "User.15"
        assert config.blacklist == ["skipme.kicad_mod"]
