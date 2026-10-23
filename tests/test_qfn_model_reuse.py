"""Verify per-description STEP reuse without retaining catalog payloads."""

from types import SimpleNamespace

from eedesignfootprints.descriptions.qfn import load_qfn_descriptions
from eedesignfootprints.generators import qfn


def test_generate_reuses_model_and_exact_step_for_density_variants(tmp_path, monkeypatch):
    descriptions = load_qfn_descriptions(qfn.DEFAULT_CONFIG)
    selected = dict(list(descriptions.items())[:2])
    built = []
    exported = []
    received = []
    written: list[tuple[object, bytes, object]] = []

    def body_for(description):
        payload = description.key.encode()

        def to_step_bytes(_):
            exported.append(description.key)
            return payload

        body = SimpleNamespace(to_step_bytes=to_step_bytes)
        built.append(body)
        return body

    def asset_for(description, level, **kwargs):
        name = qfn.asset_base_name(description, level)
        received.append((description.key, kwargs["body"], kwargs["model_step"]))
        return SimpleNamespace(name=name, footprint=name, body=kwargs["body"])

    def write(footprint, footprint_dir):
        model = models / f"{footprint}.step"
        written.append((footprint, model.read_bytes(), model))
        return footprint_dir / f"{footprint}.kicad_mod"

    models = tmp_path / "models"
    monkeypatch.setattr(qfn, "load_qfn_descriptions", lambda _: selected)
    monkeypatch.setattr(qfn, "_build_body", body_for)
    monkeypatch.setattr(qfn, "_build_asset_with_model", asset_for)
    monkeypatch.setattr(qfn, "write_footprint", write)
    assets = qfn.generate(
        qfn.DEFAULT_CONFIG,
        output_dir=tmp_path / "library",
        model_dir=models,
        preview=False,
        preview_dir=tmp_path / "preview",
    )
    assert len(built) == len(exported) == len(selected)
    assert len(assets) == sum(len(d.densities) for d in selected.values())
    for description, body, payload in received:
        assert payload == description.encode()
        peers = [entry for entry in received if entry[0] == description]
        assert all(peer[1] is body and peer[2] is payload for peer in peers)
    for asset, (_, payload, _) in zip(assets, written, strict=True):
        matching = next(entry for entry in received if entry[1] is asset.body)
        assert payload == matching[2]
    # Each footprint names its own model file, which holds the one model built for its
    # description.
    assert len({path for _, _, path in written}) == len(assets)
    assert sorted(p.stem for p in models.glob("*.step")) == sorted(a.name for a in assets)
