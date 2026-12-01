# A courtyard generator module for creating courtyards for the .kicad_mod files. 

## Usage: 
    eedesignfootprints-courtyard [folder] [-o MM] [-c FILE]
    
If no path is given, defaults to the current directory.

Addtional configurations can be customized in courtyard_config.yaml

## Sample run:
The run below uses four of the test footprints in `tests/courtyard/fixtures/`, copied into a folder named
`footprints`. The user picks the first candidate for one footprint and skips another.

```
> eedesignfootprints-courtyard footprints -o 0.25
Scanning: footprints  (outset: 0.25 mm, config: defaults)
    SKIP [skipped]: minimal.kicad_mod

--- Review courtyard for with_assembly.kicad_mod ---
  [1] assembly_cu   area=  26.25 mm²  vertices=4
Pick [1-1] or "s" to skip: 1
    OK [user-picked]: with_assembly.kicad_mod
    OK [auto-courtyard_old]: with_courtyard_old.kicad_mod

--- Review courtyard for with_pads.kicad_mod ---
  [1] assembly_cu   area=   7.93 mm²  vertices=4
Pick [1-1] or "s" to skip: s
    SKIP [skipped]: with_pads.kicad_mod

Done - 2 updated, 2 skipped, 0 errors.
```

## Dependency: 
The courtyard code is part of `eedesignfootprints`. The install of that package
also installs the `eedesignfootprints-courtyard` command. See `README.md` for the install steps.

- Shapely, a standard Python library for the manipulation and analysis of planar geometric objects, use to compute outline of courtyard. 

- zstandard, use to perform decompress functions. 

- cadquery-ocp, the Python bindings of the Open CASCADE Technology CAD kernel. It reads the 3D model as STEP and meshes it.

## Current Functions: 
- The courtyard will first try to look for and reuse the existing Altium courtyard, provided that both the assembly layer and the projected 2D layer both fit in that courtyard. 

- If the old courtyard represents a more complex shape than a typical square / rectangle box, doesn't exist in the .kicad_mod file, or doesn't fit the assembly AND the projected 2D layer, a prompt will be displayed in the terminal to let the user choose one of the following: 
    - The old Altium courtyard to be used as-is for the generated courtyard.

    - A new courtyard generated using the assembly layer and the copper pads, outset to a given millimeter amount. 

    - A new courtyard generated using the projected 2D silhouette, outset to a given millimeter amount. 

## The pipeline for generating courtyards works in the following way: 
1. Scan the specified folder to find the .kicad_mod files. 

2. Parse each file one at a time to find the necessary footprints to perform the courtyard caculation. 

3. Calculate the courtyard, outset it by 0.25 mm. 

4. Insert the newly calculated courtyard back to the file. 

5. Repeat the process for every scanned files in step 1. 