"""``ColumnSplitter``: arrow buttons on the side handles."""

from __future__ import annotations

import pytest

from aida.ui.qt._qt import Qt, QWidget
from aida.ui.qt.column_splitter import ColumnSplitter, ColumnToggleHandle


def _splitter() -> ColumnSplitter:
    splitter = ColumnSplitter()
    for _ in range(3):
        splitter.addWidget(QWidget())
    splitter.add_column_toggle(0, name="left")
    splitter.add_column_toggle(2, name="right")
    return splitter


def test_side_handles_carry_buttons_and_report_clicks(qapp) -> None:
    splitter = _splitter()
    left, right = splitter.handle(1), splitter.handle(2)
    assert isinstance(left, ColumnToggleHandle) and isinstance(right, ColumnToggleHandle)
    assert left.button.isHidden() is False
    assert right.button.isHidden() is False
    assert splitter.handle(0).button.isHidden() is True

    clicked: list[int] = []
    splitter.column_toggle_requested.connect(clicked.append)
    left.button.click()
    right.button.click()
    assert clicked == [0, 2]


def test_arrows_point_the_way_a_click_moves_the_handle(qapp) -> None:
    splitter = _splitter()
    left, right = splitter.handle(1), splitter.handle(2)
    # Both open: hiding pushes the left handle left and the right one right.
    assert left.button.arrowType() == Qt.ArrowType.LeftArrow
    assert right.button.arrowType() == Qt.ArrowType.RightArrow
    assert left.button.toolTip().startswith("Hide left")

    splitter.set_column_open(0, False)
    splitter.set_column_open(2, False)
    assert left.button.arrowType() == Qt.ArrowType.RightArrow
    assert right.button.arrowType() == Qt.ArrowType.LeftArrow
    assert right.button.toolTip().startswith("Show right")


def test_only_side_columns_get_a_toggle(qapp) -> None:
    splitter = ColumnSplitter()
    for _ in range(3):
        splitter.addWidget(QWidget())
    with pytest.raises(ValueError):
        splitter.add_column_toggle(1, name="middle")


def test_toggle_buttons_have_accessible_names(qapp) -> None:
    """A screen reader has only the arrow to announce otherwise."""
    splitter = _splitter()
    left = splitter.handle(1)
    assert left.button.accessibleName() == "Hide left"
    splitter.set_column_open(0, False)
    assert left.button.accessibleName() == "Show left"
