# QFN generator

The QFN generator creates a footprint and STEP model from one package description.
The catalog covers common generic JEDEC QFN variants at medium and high board density.
It also retains the initial TI RTE0016C, RHB0032E, and RGZ0048B descriptions.
Body sizes alone do not establish compatibility. Match the complete manufacturer drawing.

Run from this tool's directory:

```cmd
.venv\Scripts\python.exe -m eedesignfootprints.generators.qfn --output-dir "path/to/library"
```

Add `--dry-run` to build and validate without writing any file.
Use `--config` to select another validated package-description file.
Use `--no-preview` only when review artifacts are not needed.

The default category is `Package_DFN_QFN.pretty` under the output folder.
The STEP models go into `3dmodels` under the output folder, or into the folder `--model-dir` names.
Each footprint names its model through the pattern `--model-path-pattern` sets.
The generator records the source commit in each footprint.
Commit source and descriptions before the final generation run to avoid a dirty provenance stamp.

## Review

Open `.preview/qfn/gallery.html` in a browser.
Select a footprint to inspect its copper, paste, fabrication outline, pin-one mark, and courtyard.
The same page provides a rotatable board and model view, with filters for body, pitch, and contact count.
Its tables show source dimensions, derived pads, paste coverage, and any exposed-pad clearance adjustment.
The gallery includes both board densities for comparison.

The pin-one circle and fabrication chamfer mark the upper-left corner in a top view.
Contact numbering proceeds down the left, across the bottom, up the right, and across the top.
The exposed pad receives the next contact number.
Check this number against the intended symbol before pairing assets.

## Supported geometry

The description supports rectangular bodies, independent contact counts on each axis,
flush contacts, one centered exposed pad, and a configurable paste grid.
It rejects unsupported parameters and dimensions that create pad or contact overlaps.
Thermal vias are not generated. Add them for the application in the board design.

The model bounds the maximum body envelope. Its metal dimensions are nominal.
The dark case carries a contrasting pin-one dot. The dot stays inside the maximum height.
Surface details and colors are visual approximations.
The initial paste coverage differs from the manufacturer stencil examples.
Review paste coverage and thermal-via requirements with the assembly process.

The derivation uses IPC dimensional tolerance arithmetic, not a complete geometric-tolerance analysis.
Source citations are in the package description file beside each entry.

## Generic catalog basis

Generic descriptions use complete columns from JEDEC MO-220K, June 2006.
A legacy library and the community catalog identify common body, pitch, and contact-count combinations.
They do not supply the generated copper dimensions.
The catalog selects Figure 1 construction with zero contact pullback and complete centered rows.
Its generic height envelope uses the very-thin V variant, with maximum height of 1.00 mm.
The thinner W construction does not get a separate generic model in this catalog.

The body dimensions are basic dimensions in the source drawing.
Conservative span limits include the opposed-surface profile tolerance from table 4.
These derived span limits are not printed manufacturing dimensions.
The source controls exposed-pad and contact dimensions together through its minimum physical clearance.
The generator rejects descriptions whose independent limits or derived copper do not pass its clearance checks.

An IPC-style base names pitch, body, height, total pad count including the exposed pad, and density.
The semantic suffix distinguishes exposed copper, side counts, and the JEDEC drawing variant.
The footprint name carries no version number, and the model reference follows the caller's path pattern.
Give a new custom physical variant its own stable variant identifier.
Reusing a name writes over the existing file with that name, not a second independent footprint.

## Windows shutdown

CasADi 3.8.0 crashes at shutdown when CadQuery also loads NLopt on Windows.
This project pins CasADi 3.8.1, which includes the upstream correction.
The regression check verifies normal process shutdown, not only successful model assertions.
