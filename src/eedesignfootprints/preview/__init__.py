"""Render generated footprints and browse them in one HTML page.

Generic and reusable. Any generator points this at its own output after a run.

    from eedesignfootprints.preview import GalleryEntry, build_gallery, render_library

    result = render_library(pretty_dir, preview_dir / "svg")
    build_gallery(entries, preview_dir / "gallery.html")

**A preview never goes into a footprint folder.** Every caller writes under `.preview/` by
default, which is the one pattern a `.gitignore` needs for every generator's preview
output.
"""

from eedesignfootprints.preview.gallery import (
    DEFAULT_ZOOM,
    ZOOM_STEP,
    GalleryEntry,
    build_gallery,
)
from eedesignfootprints.preview.svg_export import (
    DEFAULT_HIDDEN_FIELDS,
    DEFAULT_LAYERS,
    KicadCliNotFound,
    RenderResult,
    SvgExtent,
    find_kicad_cli,
    render_library,
    stage_without_fields,
)

__all__ = [
    "DEFAULT_HIDDEN_FIELDS",
    "DEFAULT_LAYERS",
    "DEFAULT_ZOOM",
    "ZOOM_STEP",
    "GalleryEntry",
    "KicadCliNotFound",
    "RenderResult",
    "SvgExtent",
    "build_gallery",
    "find_kicad_cli",
    "render_library",
    "stage_without_fields",
]
