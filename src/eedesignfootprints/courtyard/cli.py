"""
eedesignfootprints.courtyard.cli

argparse front end for :class:`eedesignfootprints.courtyard.CourtyardGenerator`. This module is
the only place argparse is touched; the generator class itself has no CLI
dependency so it can be driven from scripts, tests, or other tools.
"""

import argparse
import sys
import traceback
from pathlib import Path

from eedesignfootprints.courtyard.api import CourtyardGenerator
from eedesignfootprints.courtyard.config_loader import load_config
from eedesignfootprints.version import tree_version


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="eedesignfootprints-courtyard",
        description="Generate KiCad footprint courtyards from copper pads, "
        "Altium-converted assembly/courtyard layers, and embedded STEP models.",
    )

    p.add_argument(
        "folder",
        nargs="?",
        default=".",
        type=Path,
        help="Folder to scan for .kicad_mod files (default: current directory).",
    )

    p.add_argument(
        "-o",
        "--outset",
        type=float,
        metavar="MM",
        help="Outset distance in mm; overrides the value in the config file.",
    )

    p.add_argument(
        "-c",
        "--config",
        type=Path,
        metavar="FILE",
        help="Path to a courtyard_config.yaml. If omitted, looks for "
        "'courtyard_config.yaml' in the target folder, then the cwd; "
        "falls back to built-in defaults.",
    )

    p.add_argument("--version", action="version", version=f"%(prog)s {tree_version()}")

    return p


def _resolve_config_path(explicit: Path | None, folder: Path) -> Path | None:
    if explicit is not None:
        return explicit

    for candidate in (folder / "courtyard_config.yaml", Path.cwd() / "courtyard_config.yaml"):
        if candidate.is_file():
            return candidate

    return None


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    config_path = _resolve_config_path(args.config, args.folder)
    config = (
        load_config(config_path) if config_path is not None else load_config(Path("/nonexistent"))
    )

    if args.outset is not None:
        config.outset_mm = args.outset

    gen = CourtyardGenerator(config)

    print(
        f"Scanning: {args.folder}  (outset: {config.outset_mm} mm"
        + (f", config: {config_path}" if config_path else ", config: defaults")
        + ")"
    )

    ok = skip = error = total = 0
    for result in gen.process_folder(args.folder):
        total += 1
        name = result.path.name

        if result.status == "error":
            print(f"    ERROR {name}: {result.error}")
            traceback.print_exception(result.error)
            error += 1

        elif result.status == "blacklist":
            print(f"    BLACKLIST: {name}")
            skip += 1

        elif result.written:
            print(f"    OK [{result.status}]: {name}")
            ok += 1

        else:
            print(f"    SKIP [{result.status}]: {name}")
            skip += 1

    if total == 0:
        print(f"No .kicad_mod files found in: {args.folder}")
        return 0

    print(f"\nDone - {ok} updated, {skip} skipped, {error} errors.")

    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
