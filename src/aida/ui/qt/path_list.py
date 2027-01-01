"""``PathListEdit``: a list of folder (and optionally file) paths with
Add / Remove buttons, for configuration forms.

Used wherever a form takes several paths: a workspace's source folders, a
knowledge base's sources and Settings' global allowed folders. Typing a
path stays possible, for a ``{user}`` placeholder or a path copied from
elsewhere: **Type a Path** adds an empty row to edit, a double-click edits
any row, and pasting into the list adds one row per pasted line. Folders
and files dropped from Finder or Explorer are added too.

The widget returns the paths as typed; each form still cleans pasted text
(quotes, shell escapes, ``file://``) when it saves.
"""

from __future__ import annotations

import os
from pathlib import Path

from aida.ui.qt._qt import (
    QAbstractItemView,
    QFileDialog,
    QGuiApplication,
    QHBoxLayout,
    QKeySequence,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    Qt,
    QVBoxLayout,
    QWidget,
    Signal,
)
from aida.ui.qt.rich_text import plain_text_html

#: Rows of the list visible without scrolling, unless a form asks otherwise.
DEFAULT_VISIBLE_ROWS = 4


class _PathList(QListWidget):
    """The list itself: editable rows, paste and drop add rows, Delete
    removes the selected ones."""

    paths_pasted = Signal(list)
    delete_pressed = Signal()

    def __init__(self, parent: QWidget | None = None, *, accept_files: bool = False) -> None:
        super().__init__(parent)
        #: Whether dropped files are taken, or only dropped folders.
        self.accept_files = accept_files
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self.state() != QAbstractItemView.State.EditingState:
            if event.matches(QKeySequence.StandardKey.Paste):
                text = QGuiApplication.clipboard().text()
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                if lines:
                    self.paths_pasted.emit(lines)
                return
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                self.delete_pressed.emit()
                return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        paths = [native_path(url.toLocalFile()) for url in urls if url.isLocalFile()]
        if not self.accept_files:
            paths = [path for path in paths if Path(path).is_dir()]
        if paths:
            self.paths_pasted.emit(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


def native_path(qt_path: str) -> str:
    """A path Qt handed back (``QUrl.toLocalFile()``, ``QFileDialog``) in
    the platform's own form: Qt uses ``/`` on Windows too, and a folder
    stored as ``C:/data`` would not match the same folder typed or saved as
    ``C:\\data``. An empty string (a cancelled dialog) stays empty."""
    return os.path.normpath(qt_path) if qt_path else qt_path


class PathListEdit(QWidget):
    """Edit a list of paths: the list on the left, buttons on the right.

    Args:
        paths: Initial rows.
        allow_files: Also offer **Add Files…** and take dropped files, for
            lists that take individual files as well as folders. Without
            it only dropped folders are added.
        visible_rows: Rows shown without scrolling.
        parent: Parent widget.
    """

    changed = Signal()

    def __init__(
        self,
        paths: list[str] | None = None,
        *,
        allow_files: bool = False,
        visible_rows: int = DEFAULT_VISIBLE_ROWS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._list = _PathList(self, accept_files=allow_files)
        self._list.paths_pasted.connect(self.add_paths)
        self._list.delete_pressed.connect(self._on_remove)
        self._list.itemChanged.connect(lambda _item: self.changed.emit())
        layout.addWidget(self._list, 1, Qt.AlignmentFlag.AlignTop)

        buttons = QVBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        self.add_folder_button = QPushButton("Add Folder…", self)
        self.add_folder_button.clicked.connect(self._on_add_folder)
        buttons.addWidget(self.add_folder_button)
        self.add_files_button: QPushButton | None = None
        if allow_files:
            self.add_files_button = QPushButton("Add Files…", self)
            self.add_files_button.clicked.connect(self._on_add_files)
            buttons.addWidget(self.add_files_button)
        self.type_button = QPushButton("Type a Path", self)
        self.type_button.setToolTip(
            "Add a row to type or paste a path into, e.g. one with a {user} placeholder. "
            "Double-click any row to edit it; pasting into the list adds one row per line."
        )
        self.type_button.clicked.connect(self._on_type_path)
        buttons.addWidget(self.type_button)
        self.remove_button = QPushButton("Remove", self)
        self.remove_button.clicked.connect(self._on_remove)
        buttons.addWidget(self.remove_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        # As tall as the requested rows, and never shorter than the button
        # column beside it, so the two line up at the top and bottom.
        row_height = self._list.fontMetrics().height() + 6
        rows_height = visible_rows * row_height + 2 * self._list.frameWidth() + 4
        self._list.setFixedHeight(max(rows_height, buttons.sizeHint().height()))

        self.set_paths(paths or [])

    # --- data ------------------------------------------------------------

    def paths(self) -> list[str]:
        """Non-empty rows, top to bottom, as typed."""
        texts = (self._list.item(row).text().strip() for row in range(self._list.count()))
        return [text for text in texts if text]

    def set_paths(self, paths: list[str]) -> None:
        self._list.clear()
        for path in paths:
            self._append(path)
        self._update_remove_enabled()

    def add_paths(self, paths: list[str]) -> None:
        """Append each path not already listed."""
        existing = set(self.paths())
        added = False
        for path in paths:
            if path and path not in existing:
                self._append(path)
                existing.add(path)
                added = True
        if added:
            self._update_remove_enabled()
            self.changed.emit()

    @property
    def list_widget(self) -> QListWidget:
        return self._list

    # --- internals -------------------------------------------------------

    def _append(self, path: str) -> QListWidgetItem:
        # Silenced: setting up a row fires itemChanged, which is reserved
        # for the user's own edits; callers emit ``changed`` themselves.
        self._list.blockSignals(True)
        try:
            item = QListWidgetItem(path, self._list)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(plain_text_html(path))
        finally:
            self._list.blockSignals(False)
        return item

    def _update_remove_enabled(self) -> None:
        self.remove_button.setEnabled(self._list.count() > 0)

    def _start_dir(self) -> str:
        current = self._list.currentItem()
        if current is not None and current.text().strip():
            return current.text().strip()
        paths = self.paths()
        return paths[-1] if paths else ""

    def _on_add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add Folder", self._start_dir())
        if folder:
            self.add_paths([native_path(folder)])

    def _on_add_files(self) -> None:
        files, _filter = QFileDialog.getOpenFileNames(self, "Add Files", self._start_dir())
        if files:
            self.add_paths([native_path(file) for file in files])

    def _on_type_path(self) -> None:
        item = self._append("")
        self._list.setCurrentItem(item)
        self._update_remove_enabled()
        self._list.editItem(item)

    def _on_remove(self) -> None:
        selected = self._list.selectedItems()
        if not selected and self._list.currentItem() is not None:
            selected = [self._list.currentItem()]
        if not selected:
            return
        for item in selected:
            self._list.takeItem(self._list.row(item))
        self._update_remove_enabled()
        self.changed.emit()


__all__ = ["PathListEdit"]
