# eedesignfootprints

Parametric KiCad footprint generators. A generator reads a package description, computes
the IPC-7351B land pattern, and writes a `.kicad_mod` footprint and a `.step` 3D model.

**Status: early.** One dependency is not on a package index yet: `eedesigncore`, which
reads and writes the footprint files. Install it from its source first. Without it, an
install of this package stops at the dependency step.

## What it does

Each generator reads toleranced body dimensions from a description file and derives
everything else:

- the copper pads, from the IPC-7351B formulas and fillet goals
- the IPC-7351B footprint name, for example `RESC1005X35N`
- the fabrication outline at the nominal body size
- a 3D body at the maximum body size, written as STEP
- the courtyard, from the pads, the outline, and the 3D body, through the courtyard engine
  in `eedesignfootprints.courtyard`
- the reference, value, datasheet, and description fields

| Command | Package family | Default description set |
|---|---|---|
| `eedesignfootprints.generators.chip` | Chip resistors | `chip_resistors` |
| `eedesignfootprints.generators.capacitor` | Ceramic chip capacitors | `chip_capacitors` |
| `eedesignfootprints.generators.inductor` | Multilayer chip inductors | `chip_inductors` |
| `eedesignfootprints.generators.ferrite_bead` | Multilayer chip ferrite beads | `chip_ferrite_beads` |
| `eedesignfootprints.generators.qfn` | QFN with one exposed pad | `qfn_packages.yaml` |
| `eedesignfootprints.generators.fiducial` | Bare-copper fiducials, no 3D model | `fiducial_sizes.yaml` |

The description sets ship inside the package. Each entry cites its datasheet or standard.
The `docs/` folder describes each family and its sources.

## Install from source

You need Python 3.12 or later and git. Clone this repository, then make a virtual
environment in the clone:

```bash
git clone https://github.com/eedesignpro/eedesignfootprints.git
cd eedesignfootprints
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"
```

On Linux or macOS, use `.venv/bin/python` in place of `.venv/Scripts/python.exe`.

The install needs the dependency named under "Status". Install `eedesigncore` from its own
source checkout first, with `pip install <path to the checkout>`.

## Run

```bash
.venv/Scripts/python.exe -m eedesignfootprints.generators.chip --output-dir path/to/library
```

- The footprints go into `<output-dir>/<category>`. Each command has its own default
  `.pretty` folder, and `--category` changes it.
- The models go into `<output-dir>/3dmodels`. `--model-dir` changes it.
- `--dry-run` builds and checks every footprint and writes nothing.
- A run also writes a review gallery under `.preview/`. `--no-preview` skips it.
- A run writes each file under its name and replaces a file of the same name.

Each command lists its other options with `--help`.

## The 3D model path

Each footprint holds a path to its model. The default path is:

```
${EEDESIGNFOOTPRINTS_3DMODEL_DIR}/<footprint name>.step
```

In KiCad, set `EEDESIGNFOOTPRINTS_3DMODEL_DIR` to the model folder under Preferences,
Configure Paths. To write another form of path, pass `--model-path-pattern`. The text
`{name}` in the pattern becomes the footprint name, for example:

```bash
--model-path-pattern "${KIPRJMOD}/3dmodels/{name}.step"
```

## Redraw the courtyard of existing footprints

The command `eedesignfootprints-courtyard` uses the same courtyard engine as the
generators. It is for footprints that came from another tool and already carry an old
courtyard.

```bash
.venv/Scripts/eedesignfootprints-courtyard path/to/footprints -o 0.25
```

For each `.kicad_mod` file in the folder, the command computes up to three candidates and
asks you to pick one at the keyboard:

- the old courtyard, as it is
- the assembly outline joined with the copper pads, plus the outset
- the 3D model outline joined with the copper pads, plus the outset

If the old courtyard is a rectangle that holds all of the other outlines, the command picks
it with no question. The command has no batch mode. A run without a keyboard reports an
error for each file that needs a pick.

- `-o` sets the outset in millimeters. It replaces the value in the configuration file.
- `-c` names a configuration file. Without it, the command looks for
  `courtyard_config.yaml` in the footprint folder, then in the current folder, then uses
  its defaults.
- `docs/courtyard_config.yaml` is a sample configuration file with every setting explained.
- `scripts/generate-courtyard.ps1` runs the command from a PowerShell prompt.
- `python -m eedesignfootprints.courtyard` runs the same command.

The default layer roles are `User.13` for the assembly outline and `User.15` for the old
courtyard. These defaults fit footprints converted from Altium. For other footprints, set
the roles in `courtyard_config.yaml`. `docs/courtyard-generator.md` shows a sample run.

The command writes each changed file through `eedesigncore`, so every number outside the
courtyard keeps its text. It writes a temporary file first and replaces the original only
when the new file loads. It keeps no backup copy. Run it on files under version control.

A generator of your own can call the engine from Python:

```python
from eedesignfootprints.courtyard.generate import CourtyardPolicy, CourtyardShape, add_courtyard

result = add_courtyard(
    footprint,
    policy=CourtyardPolicy(clearance_mm=0.15, shape=CourtyardShape.RECTANGLE),
    model_step=step_bytes,
)
```

`result.bounds_mm` gives the courtyard extent. A generator can use it to place the
reference and value text.

## Fields in each footprint

Besides the four fields KiCad requires, each footprint carries hidden fields:

| Field | Value |
|---|---|
| `Generator` | The generator and the version that built the footprint, for example `eedesignfootprints:chip@0.1.0+g4f2a1c9` |
| `Model Dimensions` | Which body size the 3D model shows. Always `maximum` today |
| `Height Basis` | Which body height the name encodes. Capacitors, inductors, ferrite beads, and QFN use `maximum` |

## Tests

```bash
.venv/Scripts/python.exe -m pytest
```

Some tests need a local KiCad install or the `kicad-cli` program. Those tests skip when the
item is absent.

`tests/test_dependency_licenses.py` checks the license of every installed dependency
against `licenses/dependencies.toml`. It fails on a dependency that is not in that list, on
a changed declared license, and on a license that limits use.

`scripts/check_output.py` builds the whole library and compares every file with
`tests/expected_output.sha256`. It takes a few minutes on a multi-core machine. Run it before
a release and after a move of the `eedesigncore` pin:

1. Change the pin in `pyproject.toml` and install.
2. Run `python scripts/check_output.py` and the tests.
3. All files identical: release. A file changed: find out why. If the change is intended,
   run `python scripts/check_output.py --update` and state the change in `CHANGELOG.md`.

## Upgrading

`CHANGELOG.md` records every change. Read it before you move to a newer version. A change
to a description or a formula changes the footprints a run writes.

## License

GNU General Public License, version 3 or later. See `LICENSE`.

This package builds and writes every footprint through `eedesigncore`, which carries the
same license.

## Support

This code is provided as-is. SeeScan, Inc. makes no commitment to support it, maintain it,
or answer issues and pull requests.
