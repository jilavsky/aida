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

from aida.ui.qt._qt import QFormLayout, QWidget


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


__all__ = ["form_layout"]
