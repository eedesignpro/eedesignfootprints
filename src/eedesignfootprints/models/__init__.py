"""3D model builders. One module per package family shape.

Every generated footprint names a model, and the model file stem equals the footprint
name, so a generator writes both in one run. A builder here returns an
`eedesignfootprints.models.solid.Assembly` and writes STEP in millimeters, sitting on Z zero.
"""
