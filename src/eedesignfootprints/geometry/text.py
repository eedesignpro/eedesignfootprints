"""Size stroke text so it is guaranteed to fit inside a rectangle.

**Every constant here is measured from the KiCad source, not estimated.** A fabrication
reference that overflows its body outline is the failure this module exists to prevent, and
a guess produced exactly that twice.

THE THREE FACTS THAT DECIDE THE SIZE

1. **A glyph advance is a fixed fraction of the text height.**
   `common/font/stroke_font.cpp:45` sets ``STROKE_FONT_SCALE = 1.0 / 21.0``. A glyph entry
   in `common/newstroke_font.cpp` opens with two characters encoding its left and right
   bounds, each offset from ``'R'``, so its advance is ``(right - left) / 21`` of the text
   height. Measured across every printable ASCII glyph at KiCad tag 10.0.3:

   | Set | Widest glyph | Advance |
   |---|---|---|
   | printable ASCII | ``m`` | 1.333333 |
   | uppercase | ``M`` and ``W`` | 1.142857 |
   | digits | ``0`` to ``9`` | 0.952381 |

2. **KiCad inflates a stroke bounding box by one and a half thicknesses per side.**
   `common/font/font.cpp:470`, in `FONT::StringBoundaryLimits`, calls
   ``boundingBox.Inflate( KiROUND( aThickness * 1.5 ) )`` and says why: to catch
   diacriticals and descenders. Total growth is therefore three thicknesses on each axis.

3. **A stroke straddles its line.** The fabrication outline is drawn on the body rectangle,
   so half its width falls inside. The clear region is the body less one full stroke width.

Put together, for ``n`` characters at height ``h`` with thickness ``t``:

    width  = n * advance * h + 3 * t
    height = h + 3 * t

Both must fit the clear region. `fit_text_height_mm` solves for the larger ``h`` that
satisfies both, then applies a gap so the text does not touch the outline.
"""

from __future__ import annotations

from dataclasses import dataclass

STROKE_FONT_SCALE = 1.0 / 21.0
"""`common/font/stroke_font.cpp:45`. A glyph coordinate unit, as a fraction of text height."""

WIDEST_PRINTABLE_ADVANCE = 28 * STROKE_FONT_SCALE
"""The ``m`` glyph, 1.333333. The widest printable ASCII character in the stroke font."""

WIDEST_UPPERCASE_ADVANCE = 24 * STROKE_FONT_SCALE
"""The ``M`` and ``W`` glyphs, 1.142857. A reference designator is upper case."""

WIDEST_DIGIT_ADVANCE = 20 * STROKE_FONT_SCALE
"""Every digit, 0.952381."""

BOUNDING_BOX_INFLATE_PER_SIDE = 1.5
"""`common/font/font.cpp:470`. KiCad inflates a stroke box by this many thicknesses a side."""

INFLATE_TOTAL = 2 * BOUNDING_BOX_INFLATE_PER_SIDE
"""Growth across a whole axis, in thicknesses. Three."""

DEFAULT_THICKNESS_RATIO = 0.15
"""Pen thickness as a fraction of text height. KiCad's own default proportion."""

DEFAULT_CHARACTERS = 4
"""How many of the widest characters must fit. Operator ruling, 2026-08-31."""

DEFAULT_GAP_RATIO = 0.10
"""Clear space kept between the text box and the outline, as a fraction of the free span."""


@dataclass(frozen=True)
class FittedText:
    """A text height that fits, and the box it will occupy."""

    height_mm: float
    thickness_mm: float
    width_mm: float
    box_height_mm: float
    available_width_mm: float
    available_height_mm: float
    characters: int

    @property
    def fits(self) -> bool:
        """True when the inflated box sits inside the available space."""
        return (
            self.width_mm <= self.available_width_mm + 1e-9
            and self.box_height_mm <= self.available_height_mm + 1e-9
        )


def fit_text_height_mm(
    *,
    outline_length_mm: float,
    outline_width_mm: float,
    outline_stroke_mm: float,
    characters: int = DEFAULT_CHARACTERS,
    advance: float = WIDEST_PRINTABLE_ADVANCE,
    thickness_ratio: float = DEFAULT_THICKNESS_RATIO,
    gap_ratio: float = DEFAULT_GAP_RATIO,
) -> FittedText:
    """Return the largest text height that fits inside an outline, with room to spare.

    Args:
        outline_length_mm: The outline rectangle's length, centreline to centreline.
        outline_width_mm: The outline rectangle's width, centreline to centreline.
        outline_stroke_mm: The outline's stroke width. Half falls inside on each side, so a
            full width is subtracted from each span.
        characters: How many of the widest characters must fit.
        advance: Widest glyph advance, as a fraction of text height. Defaults to the widest
            printable ASCII glyph, so any designator fits.
        thickness_ratio: Pen thickness as a fraction of text height.
        gap_ratio: Clear space kept on each axis, as a fraction of the free span, so the
            text never touches the outline stroke.

    Returns:
        A `FittedText`. `FittedText.fits` is true by construction.

    Raises:
        ValueError: A dimension is not positive, or the stroke leaves no room.
    """
    for name, value in (
        ("outline_length_mm", outline_length_mm),
        ("outline_width_mm", outline_width_mm),
        ("characters", characters),
        ("advance", advance),
    ):
        if value <= 0:
            raise ValueError(f"{name} {value} is not positive")
    if outline_stroke_mm < 0:
        raise ValueError(f"outline_stroke_mm {outline_stroke_mm} is negative")
    if not 0 <= gap_ratio < 0.5:
        raise ValueError(f"gap_ratio {gap_ratio} is outside [0, 0.5)")

    # A stroke straddles its line, so one full width comes off each span.
    free_length = outline_length_mm - outline_stroke_mm
    free_width = outline_width_mm - outline_stroke_mm
    if free_length <= 0 or free_width <= 0:
        raise ValueError(
            f"a {outline_stroke_mm} mm stroke leaves no room inside a "
            f"{outline_length_mm} x {outline_width_mm} mm outline"
        )

    available_width = free_length * (1 - 2 * gap_ratio)
    available_height = free_width * (1 - 2 * gap_ratio)

    # width  = characters * advance * h + INFLATE_TOTAL * thickness_ratio * h
    # height =                        h + INFLATE_TOTAL * thickness_ratio * h
    inflate = INFLATE_TOTAL * thickness_ratio
    height = min(
        available_width / (characters * advance + inflate),
        available_height / (1 + inflate),
    )
    thickness = height * thickness_ratio

    return FittedText(
        height_mm=height,
        thickness_mm=thickness,
        width_mm=characters * advance * height + INFLATE_TOTAL * thickness,
        box_height_mm=height + INFLATE_TOTAL * thickness,
        available_width_mm=available_width,
        available_height_mm=available_height,
        characters=characters,
    )
