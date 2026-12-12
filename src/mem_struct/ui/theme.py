"""Shared UI colours so selection reads consistently everywhere."""

from PySide6.QtGui import QBrush, QColor, QPalette
from PySide6.QtWidgets import QWidget

# Selection highlight (grid value cells, list buttons, inspector byte
# cells, Memory Groups tree, datasheet). Muted yellow (#ccc295) reads
# clearly against both plain and alternating-shaded rows and against
# the grey [RAW] text; kept on black text for contrast.
SELECT_BG = "#ccc295"
SELECT_FG = "#000000"
SELECT_BG_QCOLOR = QColor(SELECT_BG)
SELECT_FG_QCOLOR = QColor(SELECT_FG)
SELECT_BG_BRUSH = QBrush(SELECT_BG_QCOLOR)
SELECT_FG_BRUSH = QBrush(SELECT_FG_QCOLOR)

SELECT_STYLESHEET = f"background-color: {SELECT_BG}; color: {SELECT_FG};"


def apply_selection_palette(widget: QWidget) -> None:
    """Make native Qt selection (trees/tables) use the yellow highlight.

    Overrides only the Highlight/HighlightedText roles (active,
    inactive and disabled) so focus/hover behaviour is unchanged;
    callers keep their item-level brushes for non-selected states.
    """
    palette = widget.palette()
    for group in (
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Inactive,
        QPalette.ColorGroup.Disabled,
    ):
        palette.setBrush(group, QPalette.ColorRole.Highlight, SELECT_BG_BRUSH)
        palette.setBrush(group, QPalette.ColorRole.HighlightedText, SELECT_FG_BRUSH)
    widget.setPalette(palette)
