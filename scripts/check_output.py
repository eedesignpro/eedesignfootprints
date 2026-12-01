"""Build the whole library and compare it with the expected output.

    python scripts/check_output.py            # build, compare, exit 1 on any difference
    python scripts/check_output.py --update   # build and rewrite the expected list

The expected output is `tests/expected_output.sha256`: one line per generated file, in the
format of `sha256sum`, with the path relative to the output folder. Run this check before
a release and after any change of the eedesigncore pin. A difference names each added,
missing or changed file; a change is then either intended (run `--update` and say why in
CHANGELOG.md) or a defect.

Each footprint names the package version that wrote it, which changes with every commit.
Those two lines (`generator_version` and the `Generator` field) are hashed with the version
left out, so the list changes only when the content does.

The generators run in parallel, one process per generator; the QFN set, which takes longest,
is split into one process per CPU core.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from importlib import resources
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = ROOT / "tests" / "expected_output.sha256"
GENERATORS = ("chip", "capacitor", "inductor", "ferrite_bead", "fiducial")
VERSION_TEXT = re.compile(
    rb'(\(generator_version ")[^"]*(")|("eedesignfootprints:[a-z_]+@)[^"]*(")'
)


def _strip_version(data: bytes) -> bytes:
    return VERSION_TEXT.sub(lambda m: b"".join(g or b"" for g in m.groups()), data)


def _qfn_parts(folder: Path, parts: int) -> list[Path]:
    """Split the packaged QFN set into `parts` files, largest packages spread evenly."""
    source = resources.files("eedesignfootprints.descriptions").joinpath("qfn_packages.yaml")
    packages = yaml.safe_load(source.read_text(encoding="utf-8"))["packages"]

    def pins(name: str) -> int:
        return 2 * (packages[name]["pins_x"] + packages[name]["pins_y"])

    groups: list[dict] = [{} for _ in range(parts)]
    for index, name in enumerate(sorted(packages, key=pins, reverse=True)):
        groups[index % parts][name] = packages[name]
    paths = []
    for index, group in enumerate(groups):
        if group:
            path = folder / f"qfn_part_{index}.yaml"
            path.write_text(yaml.safe_dump({"packages": group}, sort_keys=False), "utf-8")
            paths.append(path)
    return paths


def build(output: Path, work: Path) -> None:
    commands = [
        [
            sys.executable,
            "-X",
            "utf8",
            "-m",
            f"eedesignfootprints.generators.{name}",
            "--output-dir",
            str(output),
            "--no-preview",
        ]
        for name in GENERATORS
    ]
    for part in _qfn_parts(work, max(1, (os.cpu_count() or 2) - len(GENERATORS))):
        commands.append(
            [
                sys.executable,
                "-X",
                "utf8",
                "-m",
                "eedesignfootprints.generators.qfn",
                "--config",
                str(part),
                "--output-dir",
                str(output),
                "--no-preview",
            ]
        )

    def run(command: list[str]) -> tuple[list[str], subprocess.CompletedProcess]:
        return command, subprocess.run(command, capture_output=True, text=True, check=False)

    with ThreadPoolExecutor(max_workers=len(commands)) as pool:
        for command, result in pool.map(run, commands):
            if result.returncode != 0:
                sys.stderr.write(result.stdout[-2000:] + result.stderr[-4000:])
                raise SystemExit(f"generator failed: {' '.join(command[3:6])}")


def hashes(output: Path) -> dict[str, str]:
    found = {}
    for path in sorted(output.rglob("*")):
        if path.is_file():
            found[path.relative_to(output).as_posix()] = hashlib.sha256(
                _strip_version(path.read_bytes())
            ).hexdigest()
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--update", action="store_true", help="rewrite the expected list")
    args = parser.parse_args(argv)
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as temp:
        output, work = Path(temp) / "library", Path(temp) / "work"
        work.mkdir()
        build(output, work)
        actual = hashes(output)
    took = time.monotonic() - start
    if args.update:
        EXPECTED.write_text(
            "".join(f"{digest}  {name}\n" for name, digest in actual.items()), encoding="utf-8"
        )
        print(f"wrote {EXPECTED.relative_to(ROOT)}: {len(actual)} files, built in {took:.0f} s")
        return 0
    expected = {}
    for line in EXPECTED.read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        expected[name] = digest
    added = sorted(set(actual) - set(expected))
    missing = sorted(set(expected) - set(actual))
    changed = sorted(n for n in set(actual) & set(expected) if actual[n] != expected[n])
    for label, names in (("added", added), ("missing", missing), ("changed", changed)):
        for name in names:
            print(f"{label:8} {name}")
    same = len(actual) - len(added) - len(changed)
    print(
        f"{same} of {len(expected)} expected files identical; {len(added)} added, "
        f"{len(missing)} missing, {len(changed)} changed; built in {took:.0f} s"
    )
    return 1 if added or missing or changed else 0


if __name__ == "__main__":
    sys.exit(main())
