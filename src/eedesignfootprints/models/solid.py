"""Solid modelling and STEP files, directly on Open CASCADE through `cadquery-ocp`.

The model builders need few operations: boxes, a cylinder, edge fillets and chamfers,
moves, fuse and cut, colored parts, and STEP read and write. This module gives them those
operations without CadQuery.

CadQuery is not a dependency. Its import loads `casadi`, and the casadi wheel ships
METIS 4.0.3, whose license allows commercial use only for evaluation. This package uses no
solver. Each operation here calls the same Open CASCADE algorithm that CadQuery 2.8.0
called, with the same arguments, so the geometry is the same.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from OCP.APIHeaderSection import APIHeaderSection_MakeHeader
from OCP.BinXCAFDrivers import BinXCAFDrivers
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import (
    BRepAlgoAPI_BooleanOperation,
    BRepAlgoAPI_Common,
    BRepAlgoAPI_Cut,
    BRepAlgoAPI_Fuse,
)
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeEdge,
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakeWire,
    BRepBuilderAPI_Transform,
)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakePrism
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_CurveType
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_ReturnStatus
from OCP.Interface import Interface_Static
from OCP.Quantity import Quantity_Color, Quantity_ColorRGBA, Quantity_TypeOfColor
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.STEPCAFControl import STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_Reader, STEPControl_StepModelType, STEPControl_Writer
from OCP.StepData import StepData_StepModel
from OCP.StepRepr import StepRepr_NextAssemblyUsageOccurrence
from OCP.StepShape import StepShape_ManifoldSolidBrep
from OCP.StepVisual import StepVisual_MechanicalDesignGeometricPresentationRepresentation
from OCP.TCollection import TCollection_ExtendedString, TCollection_HAsciiString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_ShapeEnum
from OCP.TopExp import TopExp
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Builder, TopoDS_Compound, TopoDS_Shape
from OCP.TopTools import (
    TopTools_IndexedDataMapOfShapeListOfShape,
    TopTools_IndexedMapOfShape,
    TopTools_ListOfShape,
)
from OCP.XCAFApp import XCAFApp_Application
from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool
from OCP.XSControl import XSControl_WorkSession

Vec3 = tuple[float, float, float]
Rgb = tuple[float, float, float]

_SELECT_TOLERANCE = 1e-4
"""Tolerance of the edge selections. CadQuery's selectors used the same value."""


# --- topology helpers -------------------------------------------------------------------


def _unique(shape: TopoDS_Shape, kind: TopAbs_ShapeEnum) -> list[TopoDS_Shape]:
    """Each sub-shape of one kind once, in Open CASCADE's map order."""
    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, kind, found)
    return [found.FindKey(i) for i in range(1, found.Extent() + 1)]


def solids(shape: TopoDS_Shape) -> list[TopoDS_Shape]:
    """The solids in a shape."""
    return _unique(shape, TopAbs_ShapeEnum.TopAbs_SOLID)


def faces(shape: TopoDS_Shape) -> list[TopoDS_Shape]:
    """The faces in a shape."""
    return _unique(shape, TopAbs_ShapeEnum.TopAbs_FACE)


def compound(shapes: list[TopoDS_Shape]) -> TopoDS_Compound:
    """One compound that holds the shapes."""
    builder = TopoDS_Builder()
    result = TopoDS_Compound()
    builder.MakeCompound(result)
    for shape in shapes:
        builder.Add(result, shape)
    return result


def _clean(shape: TopoDS_Shape) -> TopoDS_Shape:
    """Merge coplanar faces and collinear edges, as CadQuery did after each operation."""
    upgrader = ShapeUpgrade_UnifySameDomain(shape, True, True, True)
    upgrader.AllowInternalEdges(False)
    upgrader.Build()
    return upgrader.Shape()


# --- measurements -----------------------------------------------------------------------


@dataclass(frozen=True)
class Bounds:
    """An axis-aligned bounding box, in millimeters."""

    xmin: float
    ymin: float
    zmin: float
    xmax: float
    ymax: float
    zmax: float

    @property
    def xlen(self) -> float:
        return self.xmax - self.xmin

    @property
    def ylen(self) -> float:
        return self.ymax - self.ymin

    @property
    def zlen(self) -> float:
        return self.zmax - self.zmin


def bounds(shape: TopoDS_Shape) -> Bounds:
    """The exact bounding box of a shape (`BRepBndLib::AddOptimal`)."""
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box)
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    return Bounds(xmin, ymin, zmin, xmax, ymax, zmax)


def volume(shape: TopoDS_Shape) -> float:
    """The volume of a shape, in cubic millimeters."""
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return float(props.Mass())


def center(shape: TopoDS_Shape) -> Vec3:
    """The center of mass of a solid shape."""
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    point = props.CentreOfMass()
    return (point.X(), point.Y(), point.Z())


def is_valid(shape: TopoDS_Shape) -> bool:
    """Whether Open CASCADE's shape checker accepts the shape."""
    return bool(BRepCheck_Analyzer(shape).IsValid())


def _edge_center(edge: TopoDS_Shape) -> gp_Pnt:
    props = GProp_GProps()
    BRepGProp.LinearProperties_s(edge, props)
    return props.CentreOfMass()


# --- primitives and operations ----------------------------------------------------------


def box(size: Vec3, corner: Vec3 = (0.0, 0.0, 0.0)) -> TopoDS_Shape:
    """A box of `size` whose minimum corner is at `corner`."""
    origin = gp_Ax2(gp_Pnt(*corner), gp_Dir(0, 0, 1))
    return _clean(BRepPrimAPI_MakeBox(origin, *size).Shape())


def centered_box(size: Vec3, z_base: float | None = None) -> TopoDS_Shape:
    """A box centered on the Z axis.

    With `z_base`, the box sits on that height. Without it, the box is centered in Z too.
    """
    dx, dy, dz = size
    z0 = -dz / 2 if z_base is None else z_base
    return box(size, (-dx / 2, -dy / 2, z0))


def cylinder_z(radius: float, height: float, base: Vec3) -> TopoDS_Shape:
    """A cylinder on the Z axis: a circle at `base`, extruded up by `height`."""
    circle = gp_Circ(gp_Ax2(gp_Pnt(*base), gp_Dir(0, 0, 1)), radius)
    wire = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(circle).Edge()).Wire()
    face = BRepBuilderAPI_MakeFace(wire, True).Face()
    return _clean(BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, height), True).Shape())


def translate(shape: TopoDS_Shape, offset: Vec3) -> TopoDS_Shape:
    """A copy of the shape, moved by `offset`."""
    move = gp_Trsf()
    move.SetTranslation(gp_Vec(*offset))
    return BRepBuilderAPI_Transform(shape, move, True).Shape()


def _boolean(op: BRepAlgoAPI_BooleanOperation, a: TopoDS_Shape, b: TopoDS_Shape) -> TopoDS_Shape:
    args = TopTools_ListOfShape()
    args.Append(a)
    tools = TopTools_ListOfShape()
    tools.Append(b)
    op.SetArguments(args)
    op.SetTools(tools)
    op.SetRunParallel(True)
    op.Build()
    if not op.IsDone():
        raise ValueError("Open CASCADE boolean operation failed")
    return _clean(op.Shape())


def fuse(a: TopoDS_Shape, b: TopoDS_Shape) -> TopoDS_Shape:
    """The union of two shapes."""
    return _boolean(BRepAlgoAPI_Fuse(), a, b)


def cut(a: TopoDS_Shape, b: TopoDS_Shape) -> TopoDS_Shape:
    """`a` with `b` removed."""
    return _boolean(BRepAlgoAPI_Cut(), a, b)


def common(a: TopoDS_Shape, b: TopoDS_Shape) -> TopoDS_Shape:
    """The volume that `a` and `b` share."""
    return _boolean(BRepAlgoAPI_Common(), a, b)


def _line_edges_parallel(shape: TopoDS_Shape, axis: Vec3) -> list[TopoDS_Shape]:
    """The straight edges that run along `axis`."""
    direction = gp_Vec(*axis).Normalized()
    chosen = []
    for edge in _unique(shape, TopAbs_ShapeEnum.TopAbs_EDGE):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        if curve.GetType() != GeomAbs_CurveType.GeomAbs_Line:
            continue
        tangent = gp_Vec(curve.Line().Direction())
        if direction.Crossed(tangent).Magnitude() < _SELECT_TOLERANCE:
            chosen.append(edge)
    return chosen


def _top_edges(shape: TopoDS_Shape) -> list[TopoDS_Shape]:
    """The edges whose center is highest in Z."""
    edges = _unique(shape, TopAbs_ShapeEnum.TopAbs_EDGE)
    heights = [_edge_center(edge).Z() for edge in edges]
    top = max(heights)
    return [edge for edge, z in zip(edges, heights, strict=False) if top - z < _SELECT_TOLERANCE]


def fillet_edges_along(shape: TopoDS_Shape, radius: float, axis: Vec3) -> TopoDS_Shape:
    """Round every straight edge that runs along `axis`."""
    builder = BRepFilletAPI_MakeFillet(shape)
    for edge in _line_edges_parallel(shape, axis):
        builder.Add(radius, TopoDS.Edge_s(edge))
    return _clean(builder.Shape())


def chamfer_top_edges(shape: TopoDS_Shape, distance: float) -> TopoDS_Shape:
    """Chamfer the highest edges by `distance` on both faces.

    CadQuery did not merge faces after a chamfer, so this does not either.
    """
    edge_faces = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(
        shape, TopAbs_ShapeEnum.TopAbs_EDGE, TopAbs_ShapeEnum.TopAbs_FACE, edge_faces
    )
    builder = BRepFilletAPI_MakeChamfer(shape)
    for edge in _top_edges(shape):
        face = edge_faces.FindFromKey(edge).First()
        builder.Add(distance, distance, TopoDS.Edge_s(edge), TopoDS.Face_s(face))
    return builder.Shape()


# --- assemblies and STEP ----------------------------------------------------------------


@dataclass(frozen=True)
class Part:
    """One named, colored solid of a model."""

    name: str
    shape: TopoDS_Shape
    color: Rgb


@dataclass(frozen=True)
class Assembly:
    """The parts of one model, written to STEP as one assembly."""

    name: str
    parts: tuple[Part, ...]

    def part(self, name: str) -> Part:
        """The part of that name."""
        for part in self.parts:
            if part.name == name:
                return part
        raise KeyError(name)

    def compound(self) -> TopoDS_Compound:
        """Every part's shape in one compound."""
        return compound([part.shape for part in self.parts])

    def to_step(self, path: Path | str) -> Path:
        """Write the assembly as STEP AP214, in millimeters, with names and colors.

        Two runs write the same bytes: see `_make_reproducible`.
        """
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        writer = STEPCAFControl_Writer(XSControl_WorkSession(), False)
        writer.SetColorMode(True)
        writer.SetLayerMode(True)
        writer.SetNameMode(True)
        Interface_Static.SetIVal_s("write.surfacecurve.mode", 1)
        Interface_Static.SetIVal_s("write.precision.mode", 0)
        Interface_Static.SetIVal_s("write.stepcaf.subshapes.name", 1)
        Interface_Static.SetCVal_s("xstep.cascade.unit", "MM")
        Interface_Static.SetCVal_s("write.step.unit", "MM")
        writer.Transfer(self._document(), STEPControl_StepModelType.STEPControl_AsIs)
        _make_reproducible(writer.ChangeWriter().Model(), out)
        if writer.Write(str(out)) != IFSelect_ReturnStatus.IFSelect_RetDone:
            raise ValueError(f"Cannot write the STEP model {out}")
        return out

    def _document(self) -> TDocStd_Document:
        """An XCAF document: one assembly label, one component per part, each colored."""
        app = XCAFApp_Application.GetApplication_s()
        BinXCAFDrivers.DefineFormat_s(app)
        doc = TDocStd_Document(TCollection_ExtendedString("BinXCAF"))
        app.InitDocument(doc)
        shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
        shapes.SetAutoNaming_s(False)
        colors = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())

        root = shapes.NewShape()
        _set_name(root, self.name)
        for part in self.parts:
            label = shapes.NewShape()
            shapes.SetShape(label, compound([part.shape]))
            _set_name(label, part.name)
            colors.SetColor(label, _rgba(part.color), XCAFDoc_ColorType.XCAFDoc_ColorSurf)
            component = shapes.AddComponent(root, label, TopLoc_Location())
            _set_name(component, part.name)
        top = TDF_Label()
        shapes.SetLocation(root, TopLoc_Location(), top)
        _set_name(top, self.name)
        shapes.UpdateAssemblies()
        return doc


def make_step_reproducible(path: Path | str) -> None:
    """Rewrite an existing STEP file so that it has the bytes `Assembly.to_step` writes.

    `Assembly.to_step` makes its output reproducible before it writes, so it does not
    call this. Use this only for a STEP file written in another way.
    """
    out = Path(path)
    reader = STEPControl_Reader()
    if reader.ReadFile(str(out)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise ValueError(f"Cannot read the STEP model {out}")
    _make_reproducible(reader.StepModel(), out)
    writer = STEPControl_Writer(reader.WS(), False)
    if writer.Write(str(out)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise ValueError(f"Cannot write the STEP model {out} with a fixed timestamp")


def _make_reproducible(model: StepData_StepModel, out: Path) -> None:
    """Remove the three run-to-run differences from a STEP model before it is written.

    Open CASCADE 7.9 writes the same model with different bytes on each run, for three
    reasons. Each is fixed here, in the model, so the file is written once:

    1. The header holds the current time. It is set to 1970-01-01T00:00:00, a
       reproducibility marker, not a manufacturing date.
    2. The color groups are written in the iteration order of a hash map keyed by shape
       (`myMapCompMDGPR` in `STEPCAFControl_Writer::Transfer`), which follows memory
       addresses. They are put in the order of the solids they color.
    3. The assembly occurrence ids come from a counter that runs for the whole process,
       so the second model built in one process gets other ids. They are numbered
       from 1 in each model.

    Geometry and color values do not change. `out` names the file in an error message.
    """
    header = APIHeaderSection_MakeHeader(model)
    header.SetTimeStamp(TCollection_HAsciiString("1970-01-01T00:00:00"))
    count = model.NbEntities()
    solid_number = {}
    presentations = []
    first = count + 1
    occurrence = 0
    for number in range(1, count + 1):
        entity = model.Value(number)
        if isinstance(entity, StepShape_ManifoldSolidBrep):
            solid_number[entity] = number
        if isinstance(entity, StepRepr_NextAssemblyUsageOccurrence):
            occurrence += 1
            entity.SetId(TCollection_HAsciiString(str(occurrence)))
        if isinstance(entity, StepVisual_MechanicalDesignGeometricPresentationRepresentation):
            first = min(first, number)
            presentations.append(entity)
    if not presentations:
        return
    # Each color group follows the entities it uses that are not yet written, in the
    # order of Open CASCADE's own graph traversal. The groups are moved in place, by
    # entity number: adding entities one by one to a new model costs about 1 ms each
    # through the Python binding.
    presentations.sort(key=lambda entity: solid_number[entity.ItemsValue(1).Item()])
    tail = {model.Value(number): number for number in range(first, count + 1)}
    traversal = StepData_StepModel()
    traversal.SetProtocol(model.Protocol())
    for presentation in presentations:
        traversal.AddWithRefs(presentation)
    wanted = []
    for index in range(1, traversal.NbEntities() + 1):
        number = tail.get(traversal.Value(index))
        if number is not None:
            wanted.append(number)
    if sorted(wanted) != list(range(first, count + 1)):
        raise ValueError(f"The STEP model {out} contains unsupported entity groups")
    # Move runs of consecutive entities with one call each, because every call renumbers
    # the whole model. A call cannot move a run by less than its own length.
    current = list(range(first, count + 1))
    position = 0
    while position < len(wanted):
        run = 1
        while position + run < len(wanted) and wanted[position + run] == wanted[position] + run:
            run += 1
        index = current.index(wanted[position])
        if index != position:
            run = min(run, index - position)
            model.ChangeOrder(first + index, first + position, run)
            current[position:position] = [current.pop(index) for _ in range(run)]
        position += run


def _set_name(label: TDF_Label, name: str) -> None:
    TDataStd_Name.Set_s(label, TCollection_ExtendedString(name))


def _rgba(color: Rgb) -> Quantity_ColorRGBA:
    """An opaque color from sRGB values in 0..1."""
    return Quantity_ColorRGBA(Quantity_Color(*color, Quantity_TypeOfColor.Quantity_TOC_sRGB), 1)


def read_step(path: Path | str) -> list[TopoDS_Shape]:
    """The root shapes of a STEP file, in millimeters, in file order."""
    Interface_Static.SetCVal_s("xstep.cascade.unit", "MM")
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise ValueError(f"Cannot read the STEP file {path}")
    for index in range(1, reader.NbRootsForTransfer() + 1):
        reader.TransferRoot(index)
    return [reader.Shape(index) for index in range(1, reader.NbShapes() + 1)]


def mesh_vertices(
    shape: TopoDS_Shape, tolerance: float, angular_tolerance: float = 0.1
) -> list[Vec3]:
    """The vertices of a triangle mesh of every face, in model coordinates."""
    if not BRepTools.Triangulation_s(shape, tolerance):
        BRepMesh_IncrementalMesh(shape, tolerance, True, angular_tolerance)
    points: list[Vec3] = []
    for face in faces(shape):
        location = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(TopoDS.Face_s(face), location)
        if mesh is None:
            continue
        move = location.Transformation()
        for index in range(1, mesh.NbNodes() + 1):
            node = mesh.Node(index).Transformed(move)
            points.append((node.X(), node.Y(), node.Z()))
    return points


def vertex_points(shape: TopoDS_Shape) -> list[Vec3]:
    """The position of each vertex of a shape."""
    points = []
    for vertex in _unique(shape, TopAbs_ShapeEnum.TopAbs_VERTEX):
        point = BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertex))
        points.append((point.X(), point.Y(), point.Z()))
    return points


__all__ = [
    "Assembly",
    "Bounds",
    "Part",
    "bounds",
    "box",
    "center",
    "centered_box",
    "chamfer_top_edges",
    "common",
    "compound",
    "cut",
    "cylinder_z",
    "faces",
    "fillet_edges_along",
    "fuse",
    "is_valid",
    "mesh_vertices",
    "read_step",
    "solids",
    "translate",
    "vertex_points",
    "volume",
]
