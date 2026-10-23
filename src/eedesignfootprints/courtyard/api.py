"""
eedesignfootprints.courtyard.api

Consolidated programmatic entry point. Import :class:`CourtyardGenerator` to
run the pipeline from Python; the CLI module wraps this with argparse.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from eedesignfootprints.courtyard.build_courtyard import build_candidates
from eedesignfootprints.courtyard.config_loader import Config, load_config
from eedesignfootprints.courtyard.courtyard_generator import geometry_to_fp_poly_nodes
from eedesignfootprints.courtyard.courtyard_review import select_courtyard
from eedesignfootprints.courtyard.exporter import export_courtyard
from eedesignfootprints.courtyard.extract_step_model import extract_step_bytes, get_model_transform
from eedesignfootprints.courtyard.parser import parse_expression
from eedesignfootprints.courtyard.project_step_model import project_step_model
from eedesignfootprints.courtyard.scanner import scan


@dataclass
class FileResult:
    path: Path
    written: bool
    status: str
    error: BaseException | None = None


class CourtyardGenerator:
    """
    Run the courtyard pipeline against single files or whole folders.

    Construct with a :class:`Config` (or ``None`` for defaults), or use
    :meth:`from_config_file` to load a ``courtyard_config.txt``.
    """

    def __init__(self, config: Config | None = None):
        self.config = config if config is not None else Config()

    @classmethod
    def from_config_file(cls, path: Path) -> "CourtyardGenerator":
        return cls(load_config(path))

    def process_file(self, path: Path) -> FileResult:
        """
        Run the pipeline on one ``.kicad_mod`` file and write the result.

        :returns: :class:`FileResult` with ``written=True`` when a courtyard
            was committed to disk, ``False`` when the user skipped it.
        """
        text = path.read_text(encoding="utf-8")
        footprint = parse_expression(text)

        projection = None
        step_bytes = extract_step_bytes(footprint)

        if step_bytes:
            offset, scale, rotate = get_model_transform(footprint)
            projection = project_step_model(step_bytes, offset, scale, rotate)

        candidates = build_candidates(footprint, projection, self.config.outset_mm, self.config)
        chosen = select_courtyard(candidates, path)

        if chosen is None:
            return FileResult(path, False, "skipped")

        nodes = geometry_to_fp_poly_nodes(chosen)
        export_courtyard(path, nodes, wipe_back_courtyard=self.config.wipe_back_courtyard)

        status = (
            "auto-courtyard_old" if candidates.auto_courtyard_old is not None else "user-picked"
        )

        return FileResult(path, True, status)

    def process_folder(self, folder: Path) -> Iterator[FileResult]:
        """
        Yield a :class:`FileResult` for every ``.kicad_mod`` under ``folder``.

        Errors are caught and surfaced as ``status="error"`` results so a
        single bad file doesn't abort the whole batch.
        """
        for path in scan(folder):
            if path.name in self.config.blacklist:
                yield FileResult(path, False, "blacklist")
                continue

            try:
                yield self.process_file(path)

            except Exception as exc:
                yield FileResult(path, False, "error", exc)
