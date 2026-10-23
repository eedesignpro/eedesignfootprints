# Ceramic chip capacitor generator

The capacitor command generates nonpolarized, two-terminal ceramic chip footprints and STEP models.
It uses the resistor generator's IPC-7351B pad calculations, courtyard engine, and write steps.
Each description in the default catalog produces a medium and a high board density footprint.

## Run

Run from this project with its virtual environment and a clean, committed source checkout.
The generator version field identifies the source commit. Do not distribute output with a dirty source stamp.

```powershell
.venv/Scripts/python.exe -m eedesignfootprints.generators.capacitor --output-dir path/to/library --no-preview
```

Add `--dry-run` to build and check without writing any file.
Omit `--no-preview` to create the review gallery under this project's `.preview` directory.
The command defaults to `Capacitor_SMD.pretty` under the output folder.
The STEP models go into `3dmodels` under the output folder, or into the folder `--model-dir` names.
The capacitor command rejects resistor descriptions before it writes anything.

## Coverage and sources

| Source | Descriptions | Source location |
|---|---|---|
| IPC-SM-782A | 0402, 0504, 0603, 0805, 1206, 1210, 1812, 1825 | Section 8.2 Figure 2, PDF page 76 |
| Manufacturer 0201 data sheet | 0201, 0.55 mm maximum height | Dimension table |
| Venkel dimension table | 0805, 1.5 mm maximum height | 0805 row. Maximum terminal from IPC-SM-782A |
| Murata GRM21BR61A476ME15 | 0805, 1.45 mm maximum height | Product search data sheet, Specifications |
| Samsung Electro-Mechanics CL05A106MP8NUB8 | 0402, 0.90 mm maximum height | Reference sheet, section B |
| KYOCERA AVX surface-mount catalog | 01005, 0201 | C0G dimensions, printed page 5, PDF page 8 |
| KYOCERA AVX surface-mount catalog | 1808 | High-voltage dimensions and height codes, printed pages 94–95, PDF pages 97–98 |
| KYOCERA AVX surface-mount catalog | 2220, 2225 | C0G dimensions and height codes, printed page 6, PDF page 9 |
| KYOCERA AVX 100A | 0505 RF ceramic | Tin termination dimensions, PDF page 3 |
| KYOCERA AVX 100B | 1111 RF ceramic | Tin termination dimensions, PDF page 3 |
| KYOCERA AVX 800R | 0709 RF ceramic | Tin termination dimensions, PDF page 3 |

Sources:

- [Samsung CL05A106MP8NUB8](https://product.samsungsem.com/mlcc/CL05A106MP8NUB8.do)
- [IPC-SM-782A scan](https://else.fcim.utm.md/pluginfile.php/151223/mod_resource/content/1/ipc-sm-782a_amendment_1_and_2.pdf)
- [KYOCERA AVX surface-mount catalog](https://catalogs.kyocera-avx.com/SurfaceMount.pdf)
- [100A datasheet](https://datasheets.kyocera-avx.com/100A.pdf)
- [100B datasheet](https://datasheets.kyocera-avx.com/100B.pdf)
- [800R datasheet](https://datasheets.kyocera-avx.com/800R.pdf)

The IPC document supplies component dimension envelopes. IPC-7351B supplies the pad calculation and solder fillet goals.
These roles are separate. The output does not claim certification against every IPC requirement.
The catalog records each source URL and page beside its dimensions.

A legacy capacitor table supplied the coverage reference.
Its CAPC names include ceramic, film, polarized, stacked, and interdigitated parts.
This generator covers the two-terminal ceramic cases in the table above.
It does not convert the legacy pads or treat a legacy name as dimensional evidence.

The legacy CAPC1313 entry uses an AVX 100A part with nominal body dimensions of 1.40 by 1.40 mm.
The new name therefore starts with CAPC1414.
The IPC 0504 table label is 1310, but its stated limits have midpoints of 1.17 by 1.02 mm.
The calculated name starts with CAPC1210. The dimensions remain those in the table.

## Height and fit

The name's height code is the maximum height from the selected source.
The STEP model uses maximum length, width, and height for clearance checks.
The fabrication outline uses nominal length and width.
When the source gives only maximum height, the description states only that maximum.
The loader represents it internally as a fixed clearance envelope. It does not infer a manufactured minimum height.
The output records the hidden fields `Height Basis=maximum` and `Model Dimensions=maximum`.

A case-size label does not guarantee fit. Check the selected part's dimensions against the description limits.
Modern high-capacitance parts can exceed the older IPC height limits.
Additional taller variants require source dimensions and a distinct height code or semantic suffix.
The supplied RF models represent the cited tin-termination cases, not every termination option.
The ceramic recess and color are visual approximations. They do not enlarge the specified envelope.
The shape follows the KiCad chip capacitor pipeline: a recessed ceramic center between two solid metal ends.
The recess and fillet radius both equal one tenth of the termination band length.
Only the edges parallel to the body length have fillets. The end-face perimeter edges remain sharp.
The ceramic stops at the inner faces of the metal ends. The solids touch without overlap.
This replaces the earlier all-edge rounding and body-based radius for the requested KiCad shape.
The implementation uses no community code or imports.

The capacitor STEP export uses a fixed assembly name, occurrence identifiers, and color-group order.
Its timestamp is the Unix epoch, which marks reproducible output rather than a manufacturing date.
Open CASCADE reads and writes the STEP entities. The generator does not edit STEP text.
These choices let a byte comparison recognize an unchanged model.
The tests compare separate model builds for every supplied description and density.

Reverse-geometry 0508 and interdigitated parts need separate descriptions.
The inspected reverse-geometry catalog gives only a minimum termination length for 0508.
The required maximum remains unknown, so this catalog does not invent it.
Film, tantalum, polymer, supercapacitor, and stacked leaded parts are outside this generator's scope.

## Changed modules

The capacitor command lives in `generators/capacitor.py`.
The source dimensions live in `descriptions/chip_capacitors.yaml`.
The ceramic body builder lives in `models/capacitor.py`.
The shared chip generator selects the body builder, generator name, and height naming convention by package family.
Resistor dimensions and resistor geometry remain unchanged.
