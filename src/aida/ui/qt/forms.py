"""``form_layout()``: the one way the GUI builds a ``QFormLayout``.

``QFormLayout``'s field growth policy defaults per style, and the macOS
style's default is ``FieldsStayAtSizeHint``: line edits keep their natural
width however wide the dialog is made, so a long path never fits. Every
form in AIDA lets its fields grow instead (``AllNonFixedFieldsGrow``), the
behaviour the Fusion and Windows styles already have.
``tests/ui/test_forms.py`` keeps other modules from constructing a
``QFormLayout`` directly.
"""

from __future__ import annotations

import sys
from pathlib import Path

from aida.ui.qt._qt import QComboBox, QFormLayout, Qt, QWidget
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


__all__ = [
    "fill_safety_mode_combo",
    "form_layout",
    "python_browse_start",
    "safety_mode_of",
    "select_safety_mode",
]
