"""``form_layout()``: every form's fields stretch with the window;
``button_grid()``: stacked rows of buttons do not overlap."""

from __future__ import annotations

import re
from pathlib import Path

from aida.ui.qt._qt import QFormLayout, QPushButton, Qt, QWidget
from aida.ui.qt.forms import button_grid, form_layout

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


def test_button_grid_lays_buttons_out_by_their_widget_rect(qapp) -> None:
    """The macOS style reports a push button smaller than the widget the
    raised-button stylesheet paints, so stacked rows overlapped. Offscreen
    tests run under Fusion and cannot show it; the attribute is the fix."""
    parent = QWidget()
    buttons = [QPushButton(text, parent) for text in ("A", "B", "C", "D", "E")]
    grid = button_grid(buttons)
    parent.setLayout(grid)
    for button in buttons:
        assert button.testAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)
    positions = [grid.getItemPosition(grid.indexOf(b))[:2] for b in buttons]
    assert positions == [(0, 0), (0, 1), (1, 0), (1, 1), (2, 0)]
    assert grid.verticalSpacing() >= 4
    assert grid.columnStretch(0) == grid.columnStretch(1) == 1


def test_python_browse_start_defaults_to_aidas_own_python_folder() -> None:
    import sys

    from aida.ui.qt.forms import python_browse_start

    expected = str(Path(sys.executable).parent)
    assert python_browse_start("") == expected
    assert python_browse_start(None) == expected
    assert python_browse_start("/no/such/python") == expected


def test_python_browse_start_uses_the_current_interpreters_folder(tmp_path) -> None:
    from aida.ui.qt.forms import python_browse_start

    bin_dir = tmp_path / "envs" / "pyirena" / "bin"
    bin_dir.mkdir(parents=True)
    python = bin_dir / "python"
    python.write_text("")
    assert python_browse_start(str(python)) == str(bin_dir)
    assert python_browse_start(f"  {python}  ") == str(bin_dir)
    assert python_browse_start(str(bin_dir)) == str(bin_dir)


def test_browse_opens_in_the_start_folder(qapp, monkeypatch, tmp_path) -> None:
    import sys

    from aida.ui.qt.security_panel import SecurityPanel

    opened: list[str] = []

    def _fake_dialog(_parent, _title, start, *rest):
        opened.append(start)
        return "", ""

    monkeypatch.setattr("aida.ui.qt.python_field.QFileDialog.getOpenFileName", _fake_dialog)
    panel = SecurityPanel()
    # Not a click: the button opens its menu in a blocking native loop.
    panel._python_field._fill_menu()
    panel._python_field._menu.actions()[-1].trigger()  # "Browse for a File…"
    assert opened == [str(Path(sys.executable).parent)]
