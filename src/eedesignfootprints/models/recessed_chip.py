"""Build a recessed two-terminal chip between solid metal ends.

The dimensions bound the complete part. Recess and color are visual
approximations, not manufacturing specifications. They never enlarge the envelope.
"""

from __future__ import annotations

import math
from pathlib import Path

from OCP.APIHeaderSection import APIHeaderSection_MakeHeader
from OCP.IFSelect import IFSelect_ReturnStatus
from OCP.STEPControl import STEPControl_Reader, STEPControl_Writer
from OCP.StepData import StepData_StepModel
from OCP.StepRepr import StepRepr_NextAssemblyUsageOccurrence
from OCP.StepShape import StepShape_ManifoldSolidBrep
from OCP.StepVisual import StepVisual_MechanicalDesignGeometricPresentationRepresentation
from OCP.TCollection import TCollection_HAsciiString

from eedesignfootprints.models.chip import ChipBody
from eedesignfootprints.models.solid import (
    Assembly,
    Part,
    centered_box,
    fillet_edges_along,
    translate,
)

CERAMIC_RECESS_FRACTION = 0.1
"""Recess and longitudinal radius as a fraction of the termination length.

The KiCad shape audit records this visual choice, not a manufacturing dimension.
See context/audit/upstream-report-capacitor-shape-2026-09-21.md.
"""


class RecessedChipBody(ChipBody):
    """A chip body whose STEP bytes do not change between identical runs."""

    def to_step(self, path: Path | str) -> Path:
        """Keep STEP geometry and colors with stable metadata and entity order.

        The epoch is a reproducibility marker, not a manufacturing date.
        Open CASCADE reads and writes the STEP file. No text replacement is used.
        A byte comparison of two runs would otherwise see a change on every export.
        """
        out = super().to_step(path)
        reader = STEPControl_Reader()
        if reader.ReadFile(str(out)) != IFSelect_ReturnStatus.IFSelect_RetDone:
            raise ValueError("Cannot read the exported chip STEP model")
        header = APIHeaderSection_MakeHeader(reader.StepModel())
        header.SetTimeStamp(TCollection_HAsciiString("1970-01-01T00:00:00"))
        source = reader.StepModel()
        ordered = StepData_StepModel()
        ordered.SetProtocol(source.Protocol())
        headers = source.Header()
        while headers.More():
            ordered.AddHeaderEntity(headers.Value())
            headers.Next()
        presentations = []
        entity_order = {}
        in_presentations = False
        occurrence = 0
        for index in range(1, source.NbEntities() + 1):
            entity = source.Value(index)
            if isinstance(entity, StepShape_ManifoldSolidBrep):
                entity_order[entity] = index
            if isinstance(entity, StepRepr_NextAssemblyUsageOccurrence):
                occurrence += 1
                entity.SetId(TCollection_HAsciiString(str(occurrence)))
            if isinstance(entity, StepVisual_MechanicalDesignGeometricPresentationRepresentation):
                in_presentations = True
                presentations.append(entity)
            if not in_presentations:
                ordered.AddEntity(entity)
        # Open CASCADE color-group order can change between exports. Keep their
        # referenced solid order instead. Its own graph traversal writes each
        # group's color references without changing geometry or color values.
        presentations.sort(key=lambda entity: entity_order[entity.ItemsValue(1).Item()])
        for presentation in presentations:
            ordered.AddWithRefs(presentation)
        if ordered.NbEntities() != source.NbEntities():
            raise ValueError("The chip STEP export contains unsupported entity groups")
        reader.WS().SetModel(ordered)
        writer = STEPControl_Writer(reader.WS(), False)
        if writer.Write(str(out)) != IFSelect_ReturnStatus.IFSelect_RetDone:
            raise ValueError("Cannot write the chip STEP model with a fixed timestamp")
        return out


def build_recessed_chip_body(
    *,
    body_length_mm: float,
    body_width_mm: float,
    body_height_mm: float,
    terminal_band_mm: float,
    body_color: tuple[float, float, float],
    termination_color: tuple[float, float, float],
    assembly_name: str,
    center_name: str,
) -> ChipBody:
    """Build disjoint ceramic and metal solids within the stated outer envelope."""
    for name, value in (
        ("body_length_mm", body_length_mm),
        ("body_width_mm", body_width_mm),
        ("body_height_mm", body_height_mm),
        ("terminal_band_mm", terminal_band_mm),
    ):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")
    if 2 * terminal_band_mm >= body_length_mm:
        raise ValueError("The termination bands must not meet inside the ceramic body")

    recess_mm = CERAMIC_RECESS_FRACTION * terminal_band_mm
    # The recessed center must retain straight sides between its corner arcs.
    if 4 * recess_mm >= min(body_width_mm, body_height_mm):
        raise ValueError("The termination length leaves no room for the rounded ceramic center")
    ceramic = fillet_edges_along(
        centered_box(
            (
                body_length_mm - 2 * terminal_band_mm,
                body_width_mm - 2 * recess_mm,
                body_height_mm - 2 * recess_mm,
            ),
            z_base=recess_mm,
        ),
        recess_mm,
        (1, 0, 0),
    )
    terminations = []
    for index, sign in enumerate((-1, 1), start=1):
        end = fillet_edges_along(
            translate(
                centered_box((terminal_band_mm, body_width_mm, body_height_mm), z_base=0),
                (sign * (body_length_mm - terminal_band_mm) / 2, 0, 0),
            ),
            recess_mm,
            (1, 0, 0),
        )
        terminations.append((index, end))
    assembly = Assembly(
        name=assembly_name,
        parts=(
            Part(center_name, ceramic, body_color),
            *(
                Part(f"termination_{index}", metal, termination_color)
                for index, metal in terminations
            ),
        ),
    )
    return RecessedChipBody(
        assembly=assembly,
        length_mm=body_length_mm,
        width_mm=body_width_mm,
        height_mm=body_height_mm,
        overall_width_mm=body_width_mm,
        overall_height_mm=body_height_mm,
        terminal_band_mm=terminal_band_mm,
        pin_thickness_mm=recess_mm,
        edge_fillet_mm=recess_mm,
    )
