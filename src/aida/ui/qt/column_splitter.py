"""``ColumnSplitter``: the main window's three-column splitter, with a small
◀ / ▶ button on each side handle that hides or shows that side column.

Dragging a handle still works; the buttons are for the users who never
discover the drag. A collapsed column's handle stays at the window edge,
so its button is always there to bring the column back. The splitter only
draws the buttons and reports clicks (``column_toggle_requested``); the
window decides what showing or hiding a column means.
"""

from __future__ import annotations

from aida.ui.qt._qt import (
    QSize,
    QSplitter,
    QSplitterHandle,
    Qt,
    QToolButton,
    QVBoxLayout,
    QWidget,
    Signal,
)

#: Width of a handle that carries a button: wide enough to click, narrow
#: enough not to read as a column of its own.
TOGGLE_HANDLE_WIDTH = 14

#: Height of the button on a handle.
TOGGLE_BUTTON_HEIGHT = 56


class ColumnToggleHandle(QSplitterHandle):
    """A splitter handle with one arrow button centred on it."""

    toggle_requested = Signal()

    def __init__(self, orientation: Qt.Orientation, splitter: QSplitter) -> None:
        super().__init__(orientation, splitter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.button = QToolButton(self)
        # Framed rather than auto-raised: a flat arrow on a thin edge is the
        # same easy-to-miss control the drag already was.
        self.button.setAutoRaise(False)
        self.button.setIconSize(QSize(TOGGLE_HANDLE_WIDTH - 4, TOGGLE_HANDLE_WIDTH - 4))
        self.button.setFixedSize(TOGGLE_HANDLE_WIDTH, TOGGLE_BUTTON_HEIGHT)
        # The handle shows a resize cursor; the button is clicked, not dragged.
        self.button.setCursor(Qt.CursorShape.ArrowCursor)
        self.button.clicked.connect(self.toggle_requested)
        self.button.hide()  # until configure(): handle 0 never shows
        layout.addStretch(1)
        layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        self._column_on_left = True
        self._column_name = ""

    def configure(self, *, column_on_left: bool, column_name: str) -> None:
        """Show the button, for the side column on the given side of this
        handle; ``column_name`` goes into the tooltip."""
        self._column_on_left = column_on_left
        self._column_name = column_name
        self.button.show()
        self.set_column_open(True)

    def set_column_open(self, is_open: bool) -> None:
        """Point the arrow the way a click would move the handle."""
        points_left = self._column_on_left == is_open
        self.button.setArrowType(Qt.ArrowType.LeftArrow if points_left else Qt.ArrowType.RightArrow)
        verb = "Hide" if is_open else "Show"
        self.button.setToolTip(f"{verb} {self._column_name} (or drag this edge)")
        # What a screen reader announces: the arrow alone says nothing.
        self.button.setAccessibleName(f"{verb} {self._column_name}")


class ColumnSplitter(QSplitter):
    """A horizontal splitter whose handles are ``ColumnToggleHandle``.

    Emits ``column_toggle_requested(index)`` with the index of the side
    column whose handle button was clicked.
    """

    column_toggle_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setHandleWidth(TOGGLE_HANDLE_WIDTH)
        self._toggles: dict[int, ColumnToggleHandle] = {}

    def createHandle(self) -> QSplitterHandle:  # noqa: N802 - Qt override
        return ColumnToggleHandle(self.orientation(), self)

    def add_column_toggle(self, column: int, *, name: str) -> None:
        """Put a button for side column ``column`` on the handle next to it:
        the first column's handle is to its right, the last column's to its
        left. Call after every column has been added."""
        if column == 0:
            handle_index, column_on_left = 1, True
        elif column == self.count() - 1:
            handle_index, column_on_left = column, False
        else:
            raise ValueError("only the first and last columns can be toggled")
        handle = self.handle(handle_index)
        if not isinstance(handle, ColumnToggleHandle):
            raise TypeError("handle was not created by ColumnSplitter")
        handle.configure(column_on_left=column_on_left, column_name=name)
        handle.toggle_requested.connect(lambda c=column: self.column_toggle_requested.emit(c))
        self._toggles[column] = handle

    def set_column_open(self, column: int, is_open: bool) -> None:
        """Update one toggle's arrow; a no-op for a column without one."""
        handle = self._toggles.get(column)
        if handle is not None:
            handle.set_column_open(is_open)


__all__ = ["ColumnSplitter", "ColumnToggleHandle"]
