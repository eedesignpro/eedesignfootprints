"""
Integration tests for the full courtyard-generation pipeline.

Exercise CourtyardGenerator.process_file and process_folder end-to-end.

All test used copied_fixture from conftest.py so the source fixtures stay untouched.
"""

from eedesignfootprints.courtyard.api import CourtyardGenerator
from eedesignfootprints.courtyard.config_loader import Config
from eedesignfootprints.courtyard.parser import parse_expression

# --- helpers --------------------------------------------------------------


def fp_poly_nodes_on_layer(fp_node: list, layer_name: str) -> list:
    """Return all fp_poly children of fp_node that sit on `layer_name`."""

    result = []
    for child in fp_node:
        if not isinstance(child, list) or not child or child[0] != "fp_poly":
            continue
        for sub in child:
            if isinstance(sub, list) and sub and sub[0] == "layer" and sub[1] == layer_name:
                result.append(child)
                break
    return result


# --- process_file: auto-valid path ----------------------------------------


class TestProcessFileAutoValid:
    """Footprint with auto-valid courtyard_old -> writes F.CrtYd polygon back."""

    def test_auto_valid_writes_fpoly(self, copied_fixture):
        path = copied_fixture("with_courtyard_old.kicad_mod")
        result = CourtyardGenerator().process_file(path)
        assert result.written is True
        assert result.status == "auto-courtyard_old"

        written = parse_expression(path.read_text(encoding="utf-8"))
        polys = fp_poly_nodes_on_layer(written, "F.CrtYd")
        assert len(polys) >= 1

    def test_auto_valid_preserves_existing_pads(self, copied_fixture):
        path = copied_fixture("with_courtyard_old.kicad_mod")
        CourtyardGenerator().process_file(path)

        written = parse_expression(path.read_text(encoding="utf-8"))
        pads = [c for c in written if isinstance(c, list) and c and c[0] == "pad"]
        assert len(pads) == 2


# --- process_file: manual-review path -------------------------------------


class TestProcessFileManualReview:
    """Footprints without auto-valid courtyard go through _review_gui (mocked input)."""

    def test_skip_via_review_returns_skipped(self, copied_fixture, monkeypatch):
        path = copied_fixture("with_pads.kicad_mod")
        monkeypatch.setattr("builtins.input", lambda _: "s")
        result = CourtyardGenerator().process_file(path)

        assert result.written is False
        assert result.status == "skipped"

        # Source file should be untouched, no F.CrtYd polygon added.
        written = parse_expression(path.read_text(encoding="utf-8"))
        assert fp_poly_nodes_on_layer(written, "F.CrtYd") == []

    def test_pick_first_candidate_writes_polygon(self, copied_fixture, monkeypatch):
        path = copied_fixture("with_pads.kicad_mod")
        monkeypatch.setattr("builtins.input", lambda _: "1")
        result = CourtyardGenerator().process_file(path)

        assert result.written is True
        assert result.status == "user-picked"

        written = parse_expression(path.read_text(encoding="utf-8"))
        assert len(fp_poly_nodes_on_layer(written, "F.CrtYd")) >= 1


# --- process_folder -------------------------------------------------------


class TestProcessFolder:
    """Folder-level processing yields one FileResult per .kicad_mod file."""

    def test_yields_result_per_file(self, tmp_path, copied_fixture, monkeypatch):
        for name in ("with_courtyard_old.kicad_mod", "with_pads.kicad_mod", "minimal.kicad_mod"):
            copied_fixture(name)

        monkeypatch.setattr("builtins.input", lambda _: "s")
        results = list(CourtyardGenerator().process_folder(tmp_path))

        assert len(results) == 3
        statuses = {r.path.name: r.status for r in results}

        assert statuses["with_courtyard_old.kicad_mod"] == "auto-courtyard_old"
        assert statuses["with_pads.kicad_mod"] == "skipped"
        assert statuses["minimal.kicad_mod"] == "skipped"

    def test_blacklist_skips_named_files(self, tmp_path, copied_fixture):
        copied_fixture("with_courtyard_old.kicad_mod")
        config = Config(blacklist=["with_courtyard_old.kicad_mod"])
        results = list(CourtyardGenerator(config=config).process_folder(tmp_path))

        assert len(results) == 1
        assert results[0].status == "blacklist"
        assert results[0].written is False

    def test_error_is_caught_per_file(self, tmp_path):
        # Malformed footprint should not abort the folder iteration.
        (tmp_path / "broken.kicad_mod").write_text("not an s-expression", encoding="utf-8")
        results = list(CourtyardGenerator().process_folder(tmp_path))

        assert len(results) == 1
        assert results[0].status == "error"
        assert results[0].error is not None

    def test_error_does_not_stop_processing_of_other_files(self, tmp_path, copied_fixture):
        # One good file + one broken file: both should be yielded.
        copied_fixture("with_courtyard_old.kicad_mod")
        (tmp_path / "broken.kicad_mod").write_text("not an s-expression", encoding="utf-8")

        results = list(CourtyardGenerator().process_folder(tmp_path))
        statuses = {r.path.name: r.status for r in results}

        assert statuses["with_courtyard_old.kicad_mod"] == "auto-courtyard_old"
        assert statuses["broken.kicad_mod"] == "error"


# --- config-driven layer override ----------------------------------------


class TestProcessFileWithConfig:
    """Config-supplied layer names redirect role lookups end-to-end."""

    def test_layer_override_disables_auto_valid(self, copied_fixture, monkeypatch):
        # Redirect the courtyard_old role to a layer that doesn't exist in the fixture.
        # Since the file doesn't contains a satisfying courtyard_old layer per config, auto-valid
        # should be disabled.

        config = Config(courtyard_old="User.99", assembly="User.98")
        path = copied_fixture("with_courtyard_old.kicad_mod")
        monkeypatch.setattr("builtins.input", lambda _: "s")

        result = CourtyardGenerator(config=config).process_file(path)
        assert (
            result.status == "skipped"
        )  # This manual choice only triggers if auto-valid is false.


class TestWipeBackCourtyard:
    """The wipe_back_courtyard config flag controls whether B.* layers get stripped."""

    def test_back_courtyard_wiped_by_default(self, copied_fixture, monkeypatch):
        # Add a B.CrtYd line to the fixture before processing, then verify
        # it's gone after the rewrite.
        path = copied_fixture("with_courtyard_old.kicad_mod")
        text = path.read_text(encoding="utf-8")
        # Inject a B.CrtYd fp_line just before the closing paren.
        injected = text.rstrip().removesuffix(")") + (
            "\t(fp_line (start 0 0) (end 1 1) "
            '(stroke (width 0.05) (type default)) (layer "B.CrtYd"))\n)'
        )
        path.write_text(injected, encoding="utf-8")

        CourtyardGenerator().process_file(path)
        written = parse_expression(path.read_text(encoding="utf-8"))
        # No B.CrtYd should remain.
        b_layer_lines = [
            child
            for child in written
            if isinstance(child, list)
            and child
            and child[0] == "fp_line"
            and any(isinstance(s, list) and s[0] == "layer" and s[1] == "B.CrtYd" for s in child)
        ]
        assert b_layer_lines == []

    def test_back_courtyard_preserved_when_flag_false(self, copied_fixture):
        path = copied_fixture("with_courtyard_old.kicad_mod")
        text = path.read_text(encoding="utf-8")
        injected = text.rstrip().removesuffix(")") + (
            "\t(fp_line (start 0 0) (end 1 1) "
            '(stroke (width 0.05) (type default)) (layer "B.CrtYd"))\n)'
        )
        path.write_text(injected, encoding="utf-8")

        config = Config(wipe_back_courtyard=False)
        CourtyardGenerator(config=config).process_file(path)
        written = parse_expression(path.read_text(encoding="utf-8"))
        b_layer_lines = [
            child
            for child in written
            if isinstance(child, list)
            and child
            and child[0] == "fp_line"
            and any(isinstance(s, list) and s[0] == "layer" and s[1] == "B.CrtYd" for s in child)
        ]
        assert len(b_layer_lines) == 1
