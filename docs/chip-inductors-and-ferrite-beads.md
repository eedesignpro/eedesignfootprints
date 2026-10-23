# Multilayer inductors and ferrite beads

These are separate package families. The existing INDC set represents multilayer inductors.
The BEADC set represents multilayer ferrite beads. Neither set represents wound power inductors.
The generators share pad calculations and a parametric recessed body with metal end caps.
Shared external geometry does not make the electrical families interchangeable.
Body colors are schematic appearance choices, not measured manufacturer colors.

| Family | Prefix | Package descriptions | Generator |
|---|---|---|---|
| Multilayer chip inductor | INDC | chip_inductors.yaml | eedesignfootprints.generators.inductor |
| Multilayer chip ferrite bead | BEADC | chip_ferrite_beads.yaml | eedesignfootprints.generators.ferrite_bead |

Both commands support dry runs and preview generation through the shared chip generator.
Each command rejects descriptions for the other family before it writes assets.
Both use maximum body height for naming and clearance models.
Each generator records its own name in the hidden `Generator` field.

The initial ferrite-bead set covers imperial 0603, 0805, and 1206 at nominal and least material density.
The inductor set and its multilayer appearance remain unchanged.
This change does not rename, move, or replace existing footprints.

## Ferrite-bead dimension sources

The package descriptions transcribe the body and termination tolerances from each drawing's first page.

- [WE-CBF 74279262, 0603](https://www.we-online.com/components/products/datasheet/74279262.pdf)
- [WE-CBF 74279204, 0805](https://www.we-online.com/components/products/datasheet/74279204.pdf)
- [WE-CBF 74279219, 1206](https://www.we-online.com/components/products/datasheet/74279219.pdf)

The footprints use IPC pad calculations. They do not reproduce the vendor's separate high-current pad recommendations.
Check current and temperature requirements against the selected component datasheet.
The gray model describes the external envelope, not the internal layers or electrical behavior.

## Decision for this change

INDC and BEADC are different families, so the generators create both. The INDC models have
an appearance specific to multilayer inductors.

Keep the existing INDC family and add BEADC separately. No existing footprint rename follows.

## Validation

The focused pytest run passed 52 checks across ferrite beads, existing inductors, and IPC naming.
It built both density variants of every new bead description and checked their fields and model bounds.
Existing inductor checks verified saved STEP geometry and repeatable output.
Ruff and the new modules' strict type checks passed.
The first run could not create temporary test folders under the sandbox.
The successful run used a temporary folder under the project preview directory.
Pytest reported cache-write warnings. The checks and native process shutdown completed normally.
No library files were written. No dependency or external code was added.
