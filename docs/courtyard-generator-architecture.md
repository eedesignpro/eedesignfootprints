# Architecture for KiCad Courtyard Generator Program

## The following diagram illustrates the working logic of the courtyard generator: 

```mermaid
%%{init: {"flowchart": {"curve": "basis"}} }%%
flowchart TD
    subgraph main["Orchestrator"]
        Courtyard_gen["**cli.py** <br> Entry point, initiate pipeline, taking into account the config file."]
        Config["**courtyard_config.yaml** <br> Contains settings and blacklists of .kicad_mod files"]
        ConfigLoader("**config_loader.py** <br> Loads the courtyard_config.yaml into a dataclass")
    end
    main --> Scanner 

    subgraph Scanner["Scanner"]
        ScannerPy["**scanner.py** <br> Scan the folder for .kicad_mod files"]
    end
    Scanner --> Parser 
    Scanner --> Extractor

    subgraph Extractor["Extractor"]
        ExtractStepModel["**extract_step_model.py** <br> Extract the .step model that is encoded in base64"]
    end
    Extractor --> Projector

    subgraph Projector["Projector"]
        ProjectStepModel["**project_step_model.py** <br> Project the .step model to a 2D silhouette <br> Removes marking layer F.Silkscreen"]
    end 
    Projector --> Calculator

    subgraph Parser["Parser"]
        ParserPy["**parser.py** <br> Parse a scanned file to find footprints"]
        CuPadPy["**copper_pad_loc.py**" <br> Parse a scanned file to find the copper pad locations] 
    end
    Parser --> Calculator 

    subgraph Calculator["Calculator"]

        CalculateLayerPy["**calculate_layers.py** <br> calculate the outline of a layer"]
        CalculateCuPadPy["**calculate_cu_pad.py** <br> calculate the outline of a copper pad"]
        CalculateCourtyardPy["**build_courtyard.py** <br> Calculate and build the courtyards based on the obtained footprints"]
    end
    Calculator --> Generator

    subgraph Generator["Generator"]
        Courtyard["**courtyard_generator.py** <br> Turns Shapely courtyard geometries into KiCad ``fp_poly`` nodes"]
    end
    Generator --> Exporter

    subgraph Exporter["Exporter"]
        Reviewer["**courtyard_review.py** <br> Select the appropriate courtyard to be written back to file"]
        ExporterPy["**courtyard_exporter.py** <br> Write the chosen courtyard back to the file"]
    end
```

- The program iterates through the direction of the arrows.
- Scanner is only run once at the beginning to find the location for all .kicad_mod files in a folder. 
- Parser and calculator will be run once for each .kicad_mod file found by the scanner.
- Extractor and projector will be run once for each .kicad_mod's 3D model.
- Generator will attempt to generate a courtyard based on the information gathered above.
- A comparison is made between the old Altium courtyard against the assembly, copper pads, and the projected 2D silhouette. If all fit within the old Altium courtyad, it is considered valid and automatically chosen. 
- An argument can be specified during the run command with the path to the .kicad_mod files. If no such argument is provided, the program will default to its own directory.  
- A courtyard_confix.yaml file can be used to provide further configurations. 

The entry point for the pipeline is courtyard_gen.py 

## The calculation for the courtyard is done in the following manner: 

1. Project 3D STEP model into a 2D plane.
2. Calculate the location of copper pads.
3. Calculate the layer User.13 (the "assembly" layer in Altium), if present 
4. Calculate the layer User.15 (the "courtyard" layer in Altium), if present
5. Layer User.15 is valid to be automatically chosen if it follows these condtions:
> - Be a rectangle or square. 
> - Contains all copper pads.
> - Contains User.13 (if present).
> - Contains the projected 2D outline.
6. If User.15 is valid, we use it as is, no user attention. 
7. If User.15 is invalid, calculate the layer if present, skip if not present. 
8. Display the following couryards in KiCad using KiCad CLI: 
> - User.15 as courtyard (no outset). 
> - User.13 + copper pads + outset. 
> - 2D projection + outset. 
9. With a simple GUI, the user will choose the best courtyards out of the given options, the chosen courtyard will be written to the actual file. 

```mermaid
%%{init: {"sequence": {"mirrorActors": false, "actorMargin": 120, "messageMargin": 40, "noteFontSize": 13, "messageFontSize": 14, "messageFontWeight": "600"}} }%%
sequenceDiagram
    box rgb(150, 150, 150)
        participant PRJ as project_step_model.py   
    end
    box rgb(109, 16, 3) 
        participant CU as calculate_cu_pad.py
    end
    box rgb(100, 150, 143) 
        participant LAY as calculate_layers.py
    end
    box rgb(175, 69, 149)
        participant CRT as build_courtyard.py
    end

    Note over PRJ: Project 2D outline
    PRJ->>CRT: 

    Note over CU: Calculate outlines of <br> copper pads
    CU->>CRT: 

    alt if User.13
        Note over LAY: Calculate layer User.13 <br> (The "Assembly" layer in Altium)
        LAY->>CRT: 
    end

    alt if User.15 and User.15 is valid
        Note over LAY: Calculate layer User.15 <br> (The "Courtyard" layer in Altium)
        LAY->>CRT: 
        Note over CRT: Use User.15 as is for courtyard

    else if !User.15 or User.15 is invalid
        Note over LAY: Calculate layer User.15 (if present)
        LAY->>CRT: 
        Note over CRT: Display all 3 layers (if present) using KiCad CLI: <br> User.15 <br> User.13 + Copper Pad + outset <br> 2D Projection + outset <br> The user will choose the suitable layer for courtyard.

    end

```