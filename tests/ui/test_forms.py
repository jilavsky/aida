"""``form_layout()``: every form's fields stretch with the window."""

from __future__ import annotations

import re
from pathlib import Path

from aida.ui.qt._qt import QFormLayout, QWidget
from aida.ui.qt.forms import form_layout

QT_PACKAGE = Path(__file__).resolve().parents[2] / "src" / "aida" / "ui" / "qt"


def test_form_layout_lets_fields_grow(qapp) -> None:
    form = form_layout()
    assert form.fieldGrowthPolicy() == QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow


def test_form_layout_installs_on_parent(qapp) -> None:
    parent = QWidget()
    form = form_layout(parent)
    assert parent.layout() is form
    assert form.fieldGrowthPolicy() == QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow


def test_no_module_constructs_qformlayout_directly() -> None:
    """The macOS style keeps fields at their size hint unless told otherwise,
    and offscreen tests run under Fusion, which hides that. A direct
    ``QFormLayout(...)`` anywhere but ``forms.py`` would bring the bug back
    unseen."""
    offenders = [
        path.name
        for path in QT_PACKAGE.rglob("*.py")
        if path.name != "forms.py" and re.search(r"\bQFormLayout\(", path.read_text("utf-8"))
    ]
    assert offenders == []
