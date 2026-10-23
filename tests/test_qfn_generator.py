"""Check QFN electrical numbering, copper, paste, graphics, and write boundaries."""

import math
from dataclasses import replace
from itertools import combinations

import pytest
from eedesigncore.common.models import FillType
from eedesigncore.mod import PcbCircle, PcbLine

from eedesignfootprints.conventions import (
    GENERATOR_FIELD,
    HEIGHT_BASIS_FIELD,
    MODEL_DIMENSIONS_FIELD,
    get_field,
)
from eedesignfootprints.descriptions.qfn import load_qfn_descriptions
from eedesignfootprints.generators import qfn
from eedesignfootprints.ipc.rules import load_table
from eedesignfootprints.models.qfn import QfnBody, build_qfn_body
from eedesignfootprints.output import model_pointer

DESCRIPTIONS = {
    key: description
    for key, description in load_qfn_descriptions(qfn.DEFAULT_CONFIG).items()
    if key in {"TI_RTE0016C", "TI_RHB0032E", "TI_RGZ0048B"}
}
CASES = [(key, level) for key, d in DESCRIPTIONS.items() for level in d.densities]


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    """Build each physical model once and reuse its STEP for both density variants."""
    scratch = tmp_path_factory.mktemp("qfn-assets")
    original_builder = build_qfn_body
    original_export = QfnBody.to_step_bytes
    models = {}
    payloads = {}

    def cached_body(**kwargs):
        key = tuple(sorted(kwargs.items()))
        if key not in models:
            models[key] = original_builder(**kwargs)
        return models[key]

    def cached_export(body, scratch_dir):
        if id(body) not in payloads:
            payloads[id(body)] = original_export(body, scratch_dir)
        return payloads[id(body)]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(qfn, "build_qfn_body", cached_body)
        patch.setattr(QfnBody, "to_step_bytes", cached_export)
        patch.setattr(qfn, "tree_version", lambda: "0.1.0+g123abcd")
        return {
            (key, level): qfn.build_asset(
                DESCRIPTIONS[key], level, table=load_table(), scratch_dir=scratch
            )
            for key, level in CASES
        }


def rectangle(pad):
    x, y = pad.position[:2]
    width, height = pad.size
    return x - width / 2, y - height / 2, x + width / 2, y + height / 2


def distance(first, second):
    dx = max(first[0] - second[2], second[0] - first[2], 0)
    dy = max(first[1] - second[3], second[1] - first[3], 0)
    return math.hypot(dx, dy)


@pytest.mark.parametrize("key,level", CASES)
def test_qfn_numbering_paste_clearances_and_rules(assets, key, level):
    asset = assets[key, level]
    d, fp = asset.description, asset.footprint
    copper = [pad for pad in fp.pads if "F.Cu" in pad.layers]
    assert [pad.number for pad in copper] == [str(n) for n in range(1, d.peripheral_count + 2)]
    left = copper[: d.pins_y]
    bottom = copper[d.pins_y : d.pins_y + d.pins_x]
    right = copper[d.pins_y + d.pins_x : 2 * d.pins_y + d.pins_x]
    top = copper[2 * d.pins_y + d.pins_x : -1]
    for row, axis, sign in ((left, 1, 1), (bottom, 0, 1), (right, 1, -1), (top, 0, -1)):
        for first, second in zip(row, row[1:], strict=False):
            assert second.position[axis] - first.position[axis] == pytest.approx(sign * d.pitch_mm)
    assert left[0].position[0] < 0 and left[0].position[1] < 0
    assert bottom[0].position[0] < 0 and bottom[0].position[1] > 0
    assert right[0].position[0] > 0 and right[0].position[1] > 0
    assert top[0].position[0] > 0 and top[0].position[1] < 0
    exposed = copper[-1]
    assert exposed.position[:2] == (0, 0)
    assert exposed.size == pytest.approx((d.exposed_x.maximum_mm, d.exposed_y.maximum_mm))
    assert set(exposed.layers) == {"F.Cu", "F.Mask"}
    for pad in copper[:-1]:
        assert distance(rectangle(pad), rectangle(exposed)) >= d.minimum_copper_gap_mm - 1e-6
    for first, second in combinations(copper[:-1], 2):
        assert distance(rectangle(first), rectangle(second)) >= d.minimum_pad_gap_mm - 1e-6
    paste = [pad for pad in fp.pads if pad.layers == ["F.Paste"]]
    assert len(paste) == d.paste_columns * d.paste_rows
    assert all(pad.number == "" for pad in paste)
    assert sum(pad.size[0] * pad.size[1] for pad in paste) / (
        exposed.size[0] * exposed.size[1]
    ) == pytest.approx(d.paste_fraction, abs=1e-5)
    expected_positions = {
        (
            (column - (d.paste_columns - 1) / 2) * exposed.size[0] / d.paste_columns,
            (row - (d.paste_rows - 1) / 2) * exposed.size[1] / d.paste_rows,
        )
        for row in range(d.paste_rows)
        for column in range(d.paste_columns)
    }
    for pad in paste:
        assert any(
            pad.position[:2] == pytest.approx(position, abs=1e-6)
            for position in expected_positions
        )
        bounds = rectangle(pad)
        ep = rectangle(exposed)
        assert ep[0] < bounds[0] < bounds[2] < ep[2]
        assert ep[1] < bounds[1] < bounds[3] < ep[3]
    for first, second in combinations(paste, 2):
        assert distance(rectangle(first), rectangle(second)) >= d.minimum_paste_web_mm - 1e-6
    for drawing in fp.drawings:
        if drawing.layer != "F.SilkS":
            continue
        if isinstance(drawing, PcbLine):
            a, b = drawing.start, drawing.end
            bounds = min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])
            radius = drawing.stroke.width / 2
        elif isinstance(drawing, PcbCircle):
            x, y = drawing.center
            assert x < 0 and y < 0
            assert drawing.fill.type == FillType.outline
            bounds = x, y, x, y
            radius = math.dist(drawing.center, drawing.end) + drawing.stroke.width / 2
        else:
            continue
        for pad in copper:
            assert distance(bounds, rectangle(pad)) - radius >= 0.2 - 1e-6
    fab = [
        drawing
        for drawing in fp.drawings
        if isinstance(drawing, PcbLine) and drawing.layer == "F.Fab"
    ]
    points = [point for line in fab for point in (line.start, line.end)]
    assert max(p[0] for p in points) - min(p[0] for p in points) == pytest.approx(
        d.body_x.effective_nominal_mm
    )
    assert max(p[1] for p in points) - min(p[1] for p in points) == pytest.approx(
        d.body_y.effective_nominal_mm
    )
    assert fp.models[0].path == model_pointer(asset.name)
    assert get_field(fp, GENERATOR_FIELD) == "eedesignfootprints:qfn@0.1.0+g123abcd"
    assert get_field(fp, MODEL_DIMENSIONS_FIELD) == "maximum"
    assert get_field(fp, HEIGHT_BASIS_FIELD) == "maximum"
    assert not [p.name for p in fp.properties if p.name.startswith("_FP.")]


@pytest.mark.parametrize("category", ["../outside.pretty", "invalid", "C:/outside.pretty"])
def test_qfn_rejects_category_before_reads_or_writes(tmp_path, monkeypatch, category):
    monkeypatch.setattr(
        qfn, "load_qfn_descriptions", lambda _: pytest.fail("Read before validation")
    )
    with pytest.raises(ValueError):
        qfn.generate(
            tmp_path / "missing.yaml",
            output_dir=tmp_path / "library",
            category=category,
            preview_dir=tmp_path / "preview",
        )
    assert not list(tmp_path.iterdir())


def test_qfn_rejects_preview_inside_library(tmp_path, monkeypatch):
    monkeypatch.setattr(
        qfn, "load_qfn_descriptions", lambda _: pytest.fail("Read before validation")
    )
    with pytest.raises(ValueError, match="Preview"):
        qfn.generate(
            tmp_path / "missing.yaml",
            output_dir=tmp_path / "library",
            preview_dir=tmp_path / "library" / "preview",
        )
    assert not list(tmp_path.iterdir())


def test_qfn_rejects_name_collision_before_build_or_write(tmp_path, monkeypatch):
    first = next(iter(DESCRIPTIONS.values()))
    second = replace(
        first,
        key="different_source",
        lead_width=replace(
            first.lead_width, nominal_mm=first.lead_width.effective_nominal_mm + 0.01
        ),
    )
    monkeypatch.setattr(qfn, "load_qfn_descriptions", lambda _: {"one": first, "two": second})
    monkeypatch.setattr(qfn, "build_asset", lambda *a, **k: pytest.fail("Built a colliding name"))
    with pytest.raises(ValueError, match="duplicate footprint names"):
        qfn.generate(
            tmp_path / "unused.yaml",
            output_dir=tmp_path / "library",
            preview_dir=tmp_path / "preview",
        )
    assert not list(tmp_path.iterdir())
