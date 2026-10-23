"""
eedesignfootprints.courtyard.config_loader.py

Loads the project-level courtyard_config.yaml into a typed :class:`Config`
dataclass.
"""

import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class Config:
    outset_mm: float = 0.25
    blacklist: list = field(default_factory=list)
    # Layer-role mapping: which KiCad layer carries each role.
    assembly: str = "User.13"  # Altium's Assembly layer
    courtyard_old: str = "User.15"  # Altium's Courtyard layer (pre-existing)
    wipe_back_courtyard: bool = True  # also strip B.* courtyards on rewrite


def load_config(path: Path) -> Config:
    """
    Parse ``courtyard_config.yaml`` into a :class:`Config` instance.

    :param path: Path to the config file. A missing file is not an error.
    :returns: Populated :class:`Config` with defaults filled in for unspecified keys.
    """
    config = Config()
    if not path.exists():
        return config

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        warnings.warn(f"Could not parse YAML config {path}: {exc}", RuntimeWarning, stacklevel=2)
        return config

    # Empty file or non-mapping root -> falls back to defaults silently.
    if not isinstance(data, dict):
        return config

    for raw_key, value in data.items():
        if not isinstance(raw_key, str):
            continue
        key = raw_key.lower()
        if not hasattr(config, key):
            continue
        _apply_value(config, key, value)

    return config


def _apply_value(config: Config, key: str, value: Any) -> None:
    """Parse `value` to match the type of the existing field on `config`"""
    current = getattr(config, key)
    # Do type check on value: Any
    try:
        if isinstance(current, list):
            if value is None:
                setattr(config, key, [])

            elif isinstance(value, list):
                setattr(config, key, [str(item).strip() for item in value])

            else:
                setattr(config, key, [str(value).strip()])

        elif isinstance(current, bool):
            setattr(config, key, bool(value))

        elif isinstance(current, float):
            setattr(config, key, float(value))

        elif isinstance(current, int):
            setattr(config, key, int(value))

        else:
            setattr(config, key, str(value))

    except (TypeError, ValueError) as exc:
        warnings.warn(
            f"Bad config value for {key!r}: {value!r} ({exc})", RuntimeWarning, stacklevel=2
        )
