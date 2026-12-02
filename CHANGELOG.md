# Changelog

All notable changes to `eedesignfootprints` are recorded here.

This package tags as `v` and the version number, for example `v0.2.0`. This file and
`VERSION` carry the bare version number.

## [Unreleased]

## [0.3.2] - 2026-12-02

### Changed

- **Repeatable STEP Export: each STEP model is exported about 20 to 100 times faster,
  and is still the same file on every run.** Open CASCADE 7.9 writes the same model with
  different bytes on each run, for three reasons: the current time in the header; the
  color groups in the order of a hash map keyed by memory address (`myMapCompMDGPR` in
  `STEPCAFControl_Writer::Transfer`); and assembly occurrence ids from a counter that
  runs for the whole process. `Assembly.to_step` now removes all three in the model
  before it writes the file, so the file is written once.
- **It replaces the Repeatable STEP Rewrite** that 0.1.0 to 0.3.1 used. That wrote the
  file, read it back, copied each entity into a new model (about 1 ms per entity through
  the Python binding) and wrote it again: about 2 s for a chip model and 44 s for the
  largest QFN model, most of the build time. Repeatable STEP Export takes under 0.1 s for
  a chip model and 0.35 s for the largest QFN model. A full library build on all cores
  takes about 30 s instead of about 4 min.
- **38 STEP files change in number spelling only.** The read-back wrote some values as
  `0.1` where Open CASCADE writes `1.E-01`. Each value is the same number; no geometry
  changes. A consumer that records file hashes sees these 38 files change once.
- `make_step_reproducible(path)` remains for a STEP file written in another way.

## [0.3.1] - 2026-12-01

### Fixed

- **The 01005 chip resistor names its datasheet.** `SMD_01005` in `chip_resistors.yaml`
  now links the Panasonic ERJ thick film catalog. Its ERJXG row (PDF page 3) gives the
  dimensions the entry already used. The two `RESC0402X13` footprints now carry that link in
  their `Datasheet` field; nothing else in the library changes.
- **The size-class test compares the metric code.** It read the imperial code as a number,
  so 01005 counted as larger than 0603. The entry itself was right.

## [0.3.0] - 2026-12-01

### Changed

- **The footprint writer is `eedesigncore` 0.46.3.** The pin moves from 0.38.0. The full
  library builds to the same footprints and models with both versions. One behaviour
  changes: `eedesignfootprints-courtyard` and `add_courtyard` now write an older footprint
  in KiCad 10's form, as KiCad 10 saves it. A KiCad 9 file gains the empty `Datasheet` and
  `Description` fields and KiCad 10's pad layer order.

### Fixed

- **Every 3D model writes the same STEP bytes on every run.** The chip resistor models
  wrote the current time and an order of color groups that changed between processes.
  `Assembly.to_step` now sets a fixed timestamp and a fixed order for every model, through
  the new `eedesignfootprints.models.solid.make_step_reproducible`. The capacitor,
  inductor, ferrite bead and QFN models had this already. `RecessedChipBody` remains, and
  adds nothing to `ChipBody` now.

### Added

- **A test checks the license of every installed dependency.**
  `tests/test_dependency_licenses.py` compares the installed requirement tree with
  `licenses/dependencies.toml`, the licenses read upstream on 2026-12-01. It fails on a
  dependency that is not in the list, on a changed declared license, and on a license that
  limits use, such as METIS 4 in casadi. Copyleft licenses pass. The sdist now includes
  `licenses/`.

## [0.2.0] - 2026-12-01

### Added

- **The courtyard engine is part of this package.** It was a separate tool. It is now the
  subpackage `eedesignfootprints.courtyard`, and its tests are in `tests/courtyard/`. The
  dependency on the separate tool is removed. `shapely` and `zstandard` are now direct
  dependencies, with the ranges that the separate tool declared.
- **The command `eedesignfootprints-courtyard` comes with this package.** It redraws the
  courtyard of the footprint files in a folder. `python -m eedesignfootprints.courtyard` runs
  the same command.

### Changed

- **CadQuery and CasADi are no longer dependencies.** `import cadquery` loads CasADi, and
  the CasADi wheel ships METIS 4.0.3, whose license allows commercial use only for
  evaluation. The model builders now call Open CASCADE directly through `cadquery-ocp`
  7.9.3.1.1, the same kernel version that CadQuery 2.8.0 used, with the same operations.
  The new module `eedesignfootprints.models.solid` holds them. A model's `assembly` is now
  an `eedesignfootprints.models.solid.Assembly`, not a CadQuery assembly. An install no
  longer brings CasADi, NLopt, SciPy, Numba, ezdxf or the trame viewer packages.
- **The footprint writer is `eedesigncore` 0.38.0.** It is the published form of
  `kicad-file-io`, under a new name. The pin moves from `kicad-file-io` 0.11.2, and every
  import uses the new name.
- **The generators write their files directly.** Each footprint is written with the
  `eedesigncore` writer as `<name>.kicad_mod`, and each model with its own STEP export as
  `<name>.step`. A file of the same name is replaced. The earlier library-manager step that
  chose a version, kept old versions, and marked a superseded one is removed.
- **The footprint name is the IPC name.** The generator tag and the version number that
  followed the IPC name are removed. A semantic suffix still follows the IPC name when a
  description gives one. For example, a 0402 chip resistor at nominal is `RESC1005X35N`.
- **The model path in each footprint comes from a pattern the caller can set.** The
  default is `${EEDESIGNFOOTPRINTS_3DMODEL_DIR}/<name>.step`. `--model-path-pattern` changes it, and
  `{name}` in the pattern becomes the footprint name.
- **The CLI takes `--output-dir`, `--category`, `--model-dir`, and
  `--model-path-pattern`.** `--repo` is removed. The models go into
  `<output-dir>/3dmodels` unless `--model-dir` names another folder.
- **The default `.pretty` folder names match the KiCad library names**, for example
  `Resistor_SMD.pretty` and `Package_DFN_QFN.pretty`.
- **Three hidden fields keep their data under plain names.** `_FP.GENERATOR` is now
  `Generator`, `_FP.3D_DIMENSIONS` is now `Model Dimensions`, and `_FP.HEIGHT_BASIS` is now
  `Height Basis`. `_FP.FPGEN_TEMPLATE`, `_FP.LOCK`, `_FP.LIFECYCLE`, and `_FP.ORIGIN` are
  no longer written.
- The keyword text no longer starts with a library tag, and no `key:value` keyword pairs
  are added.
- The generators no longer run a library rule check, and the QFN generator no longer
  stops on a rule finding. The preview gallery still shows any finding a caller supplies.
- The pad comparison finds generated footprints by the `generator` value in the file
  header, not by a name tag.
- The license is GPL-3.0-or-later. See `LICENSE`.

### Fixed

- **A pad at an angle that is not a multiple of 90 degrees turned the wrong way** in the
  courtyard engine. A rectangular pad at 45 degrees gave a mirrored outline. The engine now
  rotates a pad as KiCad does. No current generator sets a pad angle, so no generated
  footprint changes.
- **The 3D model outline was mirrored front to back** in the courtyard engine, and a Y
  offset of the model moved the outline the wrong way. The engine now places the model as
  the KiCad 3D viewer does. No current generator passes a model offset or rotation, and
  each current model is symmetric front to back, so no generated footprint changes.
- **`eedesignfootprints-courtyard` rounded every number in a file to six significant figures.** For
  example, `12.345678` became `12.3457`. The command now writes through `eedesigncore`,
  which keeps the number text. It writes a temporary file first, and replaces the original
  only when the new file loads.
- The 2512 `Description` field read `Body 6.300000000000001x3.2mm`. The nominal is the
  midpoint of a toleranced range, and that division does not land on 6.3 in binary floating
  point. The sentence now rounds at the write.

### Known gaps

- **The generated chip resistor `.step` is not byte-reproducible.** Two runs give two
  different files with the same geometry.
- **The courtyard engine is not yet clean under the strict type check.** The move found
  114 type errors in its modules. They are not reported until a typing pass fixes them. A
  generator call into the engine is still checked.

### Origin of the courtyard engine

The separate courtyard tool kept no changelog. The notable changes before the move:

- It became the one courtyard engine for every generator, with `add_courtyard` and the
  shared geometry helpers. The `CourtyardPolicy` entry under 0.1.0 is part of that work.
- It moved from `kicad-file-io` to `eedesigncore` 0.38.0, and took the GPL-3.0-or-later
  license.
- Its first use was the `eedesignfootprints-courtyard` command, for footprints converted
  from Altium.


## [0.1.0] - 2026-08-31

The chip resistor pathfinder. The package generates a footprint, its 3D model and its
courtyard from a declarative package description, and it checks the result against two
independent libraries.

### Added

- `src/eedesignfootprints/ipc/`: the IPC-7351B class table as versioned data, the three land
  pattern formulas, and the IPC name.
- `src/eedesignfootprints/descriptions/`: the toleranced package description loader, and two
  complete description sets. `chip_resistors.yaml` carries IPC-SM-782 Figure 2 and
  `chip_resistors_yageo_rc.yaml` carries the Yageo RC datasheet. Eight case sizes each.
- `src/eedesignfootprints/models/chip.py`: the two-terminal 3D body, written as STEP with
  cadquery. No two solids share volume, so a render carries no coincident-face artifact.
- `src/eedesignfootprints/geometry/text.py`: the fabrication reference designator height, derived
  from the KiCad stroke font metrics so four of the widest glyphs always fit.
- `src/eedesignfootprints/generators/chip.py`: the generator. Eight sizes at two land protrusion
  levels, so sixteen footprints per run.
- `src/eedesignfootprints/preview/`: the SVG export, the per-footprint review gallery, and the
  pad comparison that overlays generated copper on a reference library.
- `scripts/compare_legacy_pads.py`: the comparison gallery and the legacy IPC assessment.

### Changed

- **The lead gap now narrows about its midpoint, not about its minimum.** IPC-SM-782
  anchors the root-sum-square narrowing at Smin and IPC-7351B centres it. This package
  declares IPC-7351B and had implemented the older convention, which made every gap too
  small and every pad too large. The 0402 gap was 0.38 mm where the standard gives 0.48 mm.
- **`chip_0603_and_larger` `most.heel` is 0.00, not 0.05.** Every level of that class has a
  zero heel goal, because a chip termination wraps the body end.
- **A rounded pad corner is capped at 0.25 mm**, per KLC F6.3 citing IPC-7351C. Without the
  cap every pad whose shorter edge exceeds 1.0 mm was over-rounded.
- **The fabrication tolerances are the contract manufacturer's figures**, F 0.05 mm and
  P 0.035 mm, from the industry default of 0.10 and 0.05. Only 0201, 0402 and 0603 move.
  The 0201 land loses 18 percent of its copper and no joint area.
- `--config` takes a packaged description set by name and defaults to `chip_resistors`, so
  a plain run reads nothing from outside this repository. A path is still accepted for a
  one-off, and the run says so.
- The courtyard engine gained `CourtyardPolicy`, so the calling generator chooses the shape,
  the corner style and the fill threshold. The engine holds no default.

### Verified

- All eight sizes reproduce KiCad's own shipped `Resistor_SMD.pretty` copper land pattern
  exactly at IPC nominal, on centre, pad X, pad Y, Z and G, when the reference fabrication
  tolerances are substituted.
- Every L, W and T is checked against IPC-SM-782 Figure 2 directly.
- The standard's published S column reproduces this package's root-sum-square tolerance
  formula on all seven sizes it covers.
- 407 tests. `ruff` and `mypy --strict` clean.

### Known gaps

- The house density class below IPC Level C is unwritten.
- Which manufacturer's dimensions become the default is open.
- The IPC height code may need the maximum height rather than the nominal. Unverified.
