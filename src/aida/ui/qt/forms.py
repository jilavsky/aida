"""``form_layout()``: the one way the GUI builds a ``QFormLayout``; and
``button_grid()``, for buttons stacked in rows.

``QFormLayout``'s field growth policy defaults per style, and the macOS
style's default is ``FieldsStayAtSizeHint``: line edits keep their natural
width however wide the dialog is made, so a long path never fits. Every
form in AIDA lets its fields grow instead (``AllNonFixedFieldsGrow``), the
behaviour the Fusion and Windows styles already have.
``tests/ui/test_forms.py`` keeps other modules from constructing a
``QFormLayout`` directly.

The macOS style also tells layouts that a push button is smaller than its
widget (the native bezel sits inside transparent margins), while the
raised-button stylesheet paints the whole widget; stacked rows then
overlap. ``button_grid()`` lays its buttons out by their widget
rectangles, so rows keep the grid's spacing on every style.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from aida.ui.qt._qt import (
    QComboBox,
    QFormLayout,
    QGridLayout,
    QMessageBox,
    QPushButton,
    Qt,
    QWidget,
)
from aida.workspace.command_allowlist import broad_pattern_warnings
from aida.workspace.safety import SAFETY_MODE_DESCRIPTIONS, SAFETY_MODE_LABELS


def form_layout(parent: QWidget | None = None) -> QFormLayout:
    """Return a ``QFormLayout`` whose fields stretch with the window.

    Args:
        parent: Widget the layout is installed on, as for ``QFormLayout``.

    Returns:
        The new layout.
    """
    form = QFormLayout(parent) if parent is not None else QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return form


def button_grid(buttons: Sequence[QPushButton], columns: int = 2) -> QGridLayout:
    """Return a grid holding ``buttons`` row by row, ``columns`` per row.

    The columns share the width equally, and each button is laid out by its
    widget rectangle (``WA_LayoutUsesWidgetRect``), so the rows stay
    ``verticalSpacing()`` apart under the macOS style too.

    Args:
        buttons: The buttons, in reading order.
        columns: Buttons per row.
    """
    grid = QGridLayout()
    grid.setHorizontalSpacing(6)
    grid.setVerticalSpacing(6)
    for position, button in enumerate(buttons):
        button.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)
        grid.addWidget(button, position // columns, position % columns)
    for column in range(columns):
        grid.setColumnStretch(column, 1)
    return grid


def python_browse_start(current: str | None) -> str:
    """Folder a "Browse…" for a Python interpreter opens in.

    The folder of ``current`` when it names an existing file or folder,
    otherwise the folder of the Python AIDA runs under. In a conda install
    that is ``<base>/envs/<env>/bin`` (``<env>`` on Windows), two levels from
    every other environment, which is what makes the dialog usable for
    someone who has never looked for one.

    Args:
        current: The interpreter path in the field, possibly empty.

    Returns:
        A folder path.
    """
    if current and current.strip():
        path = Path(current.strip()).expanduser()
        if path.is_file():
            return str(path.parent)
        if path.is_dir():
            return str(path)
    return str(Path(sys.executable).parent)


def fill_safety_mode_combo(combo: QComboBox, current: str) -> None:
    """Fill ``combo`` with the safety modes, by their long names
    (``SAFETY_MODE_LABELS``), and select ``current``. Each item's data is
    the config word, which ``safety_mode_of`` returns."""
    combo.clear()
    for mode, label in SAFETY_MODE_LABELS.items():
        combo.addItem(label, mode)
        combo.setItemData(
            combo.count() - 1, SAFETY_MODE_DESCRIPTIONS[mode], Qt.ItemDataRole.ToolTipRole
        )
    select_safety_mode(combo, current)


def select_safety_mode(combo: QComboBox, mode: str) -> None:
    """Select ``mode`` (a config word) in a combo filled by
    ``fill_safety_mode_combo``; an unknown word selects ``confirm``."""
    index = combo.findData(mode)
    combo.setCurrentIndex(index if index >= 0 else max(combo.findData("confirm"), 0))
    combo.setToolTip(SAFETY_MODE_DESCRIPTIONS.get(safety_mode_of(combo), ""))


def safety_mode_of(combo: QComboBox) -> str:
    """The config word (``confirm``/``relaxed``) selected in ``combo``."""
    return combo.currentData() or "confirm"


def confirm_broad_patterns(
    parent: QWidget, patterns: list[str], already_allowed: list[str]
) -> bool:
    """Ask before allowing command patterns that would let almost anything
    run without confirmation (``python *``, ``curl *``, ``git *``).

    Shows one warning for the patterns in ``patterns`` that are not in
    ``already_allowed`` and are broad; the same check as Always Allow…, for
    a list typed in the Security section, the workspace editor or Settings.

    Args:
        parent: Parent of the message box.
        patterns: The allowed commands as edited.
        already_allowed: The list before the edit; patterns in it were
            asked about already, or saved before this check existed.

    Returns:
        True when nothing is broad or the user chose to allow it anyway.
    """
    warnings = broad_pattern_warnings(patterns, already_allowed)
    if not warnings:
        return True
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle("Broad Command Pattern")
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText("\n\n".join([*warnings, "Allow it anyway?"]))
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    return box.exec() == QMessageBox.StandardButton.Yes


__all__ = [
    "confirm_broad_patterns",
    "fill_safety_mode_combo",
    "form_layout",
    "python_browse_start",
    "safety_mode_of",
    "select_safety_mode",
]
