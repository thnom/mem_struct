"""Shared UI colours so selection reads consistently everywhere."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPalette
from PySide6.QtWidgets import QLabel, QWidget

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

# Fixed-width font that exists on every platform. Qt has no literal
# "Monospace" family on macOS (naming it logs "Populating font family
# aliases... missing font family \"Monospace\""); Menlo ships with
# macOS, Consolas with Windows, and Linux distros provide the usual
# mono families. QFont's family substitution would also resolve
# "monospace", but naming a real family avoids the alias warning.
MONO_FONT_FAMILY = "Menlo, Consolas, 'Lucida Console', 'DejaVu Sans Mono', monospace"
MONO_STYLESHEET = f"font-family: {MONO_FONT_FAMILY};"


def mono_font(point_size: int = 10) -> QFont:
    """A fixed-width QFont using a family present on this platform."""
    return QFont("Menlo,Consolas,DejaVu Sans Mono,Courier New", point_size)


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


def selectable(label: QLabel) -> QLabel:
    """Allow mouse text selection (and copy) on a label; return it.

    Only for text that *is* content someone copies. Captions that
    merely name a value (grid field labels, inspector type names like
    ``i8``) stay unselectable -- see ``selectable_items`` for tables.
    """
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def selectable_items(label_item, value_item) -> None:
    """Table pair rule: value selectable/copyable, label caption not.

    ``First Name: | Thomas``  -> only ``Thomas`` selects.
    ``i8:       | -108``      -> only ``-108`` selects.
    """
    label_item.setFlags(label_item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
    value_item.setFlags(value_item.flags() | Qt.ItemFlag.ItemIsSelectable)
