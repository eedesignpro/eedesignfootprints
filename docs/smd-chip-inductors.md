# Parametric SMD chip inductors

The inductor command builds rectangular two-terminal chip footprints and STEP models from toleranced dimension descriptions.
The initial set contains five physical descriptions and two IPC density choices per description.
The outputs have INDC names, maximum-height codes, and source-commit generator stamps.

## Run

Use the package interpreter from a clean, committed source checkout.

```powershell
.venv/Scripts/python.exe -m eedesignfootprints.generators.inductor --output-dir path/to/library --no-preview
```

Add `--dry-run` to check without writing any file.
The default category is `Inductor_SMD.pretty` under the output folder.
The STEP models go into `3dmodels` under the output folder, or into the folder `--model-dir` names.
Preview files belong under this project's `.preview` directory.

## Parameters and derivation

The packaged input is `descriptions/chip_inductors.yaml`.
Body length, width, height, and termination length carry explicit tolerances in millimeters.
IPC-7351B pad calculations use the complete limits and the house manufacturing and placement tolerances in `ipc7351b.yaml`.
The nominal and least land-protrusion choices produce medium- and high-density footprints.
These calculated pads are not copies of the manufacturer's recommended pads.

`terminal_band_mm: auto` derives model termination length from the nominal termination dimension.
When the source provides limits without a nominal value, it uses their midpoint.
Changing the termination dimensions therefore changes both the pads and model without a second manual band edit.
The model uses maximum body dimensions. The fabrication outline uses nominal dimensions.
The maximum height enters the footprint name so different height envelopes remain distinct.

The model follows KiCad's historical generic chip-inductor method.
It has a gray recessed center and two solid metal end sections.
The recess and longitudinal fillet radius equal one tenth of the termination length.
The model rounds only edges parallel to the body length.
The outer dimensions remain the specified maximum envelope, with the seating plane at zero.
The source dimensions drive every shape dimension. STEP output contains fixed solids, not an editable feature history.

The shared recessed-chip builder also serves capacitors while preserving their geometry, colors, and assembly names.
No community code is copied or imported.
The STEP exporter retains its fixed timestamp and stable identifiers for repeatable bytes.

## Verified dimension sources

All source dimensions below come from the first-page manufacturer drawings, inspected on 2026-09-21.
Dimensions are nominal plus or minus the stated tolerance, in millimeters.

| Description | Body length | Body width | Body height | Termination length | Source |
| --- | --- | --- | --- | --- | --- |
| WE-MK 0201 | 0.60 ±0.03 | 0.30 ±0.03 | 0.30 ±0.03 | 0.15 ±0.05 | [7447820010](https://www.we-online.com/components/products/datasheet/7447820010.pdf), rev. 002.000 |
| WE-MK 0402 | 1.0 ±0.1 | 0.5 ±0.05 | 0.5 ±0.05 | 0.2 ±0.1 | [7447840018](https://www.we-online.com/components/products/datasheet/7447840018.pdf), rev. 002.000 |
| WE-MI 0603 | 1.6 ±0.2 | 0.8 ±0.2 | 0.8 ±0.2 | 0.3 ±0.2 | [74479614](https://www.we-online.com/components/products/datasheet/74479614.pdf), rev. 008.001 |
| WE-MI 0805 | 2.0 ±0.2 | 1.25 ±0.2 | 0.9 ±0.2 | 0.5 ±0.3 | [74479014](https://www.we-online.com/components/products/datasheet/74479014.pdf), rev. 007.001 |
| WE-MI 1206 | 3.2 ±0.2 | 1.6 ±0.2 | 1.1 ±0.2 | 0.5 ±0.3 | [74479153](https://www.we-online.com/components/products/datasheet/74479153.pdf), rev. 008.001 |

## Scope and limits

A legacy library supplied coverage context, not geometric authority.
Its INDC references mix multilayer chips, exposed wirewound parts, molded power parts, and different terminal shapes.
A shared case label does not establish compatibility. Check actual part limits before assigning a generated footprint.
This set does not convert or replace legacy assets.

The gray model follows the generic KiCad appearance. It does not reproduce each manufacturer's colors or orientation marks.
The WE-MK drawings include orientation stripes. The generic model and footprint do not provide those marks.
Use a part-specific asset when assembly orientation must be controlled.
Exposed windings, power-inductor underside contacts, and larger legacy INDC variants need their own source descriptions and shape builders.
They are not represented by stretching a capacitor envelope or reusing a capacitor datasheet.

The known native CAD shutdown failure remains. A saved-file validation pass does not turn that process exit into a pass.
