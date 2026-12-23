"""``KnowledgePanel``: the active workspace's knowledge bases, with Update
and Rebuild buttons, so refreshing an index after adding documents does
not mean opening Configure → Knowledge Bases….

**Update** indexes new and changed files and drops deleted ones;
**Rebuild** re-indexes everything from scratch. The panel only reports
clicks; ``MainWindow`` runs the ingest through ``ChatBridge`` and tells the
panel when it is busy and what happened.
"""

from __future__ import annotations

from aida.ui.qt._qt import (
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
    Signal,
)
from aida.ui.qt.elided_label import ElidedLabel


class KnowledgePanel(QGroupBox):
    """One row per knowledge base: name, chunk count, Update, Rebuild."""

    update_requested = Signal(str)
    rebuild_requested = Signal(str)
    manage_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Knowledge Bases", parent)
        self._rows: list[tuple[str, int]] = []
        self._buttons: list[QToolButton] = []
        self._busy = False

        layout = QVBoxLayout(self)
        layout.setSpacing(4)
        self._empty_label = QLabel(
            "None in this workspace. Pick knowledge bases in Configure → Workspaces….", self
        )
        self._empty_label.setWordWrap(True)
        self._empty_label.setEnabled(False)
        layout.addWidget(self._empty_label)
        self._grid = QGridLayout()
        self._grid.setColumnStretch(0, 1)
        layout.addLayout(self._grid)

        self._status_label = QLabel("", self)
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        manage_button = QPushButton("Knowledge Bases…", self)
        manage_button.clicked.connect(self.manage_requested)
        bottom.addWidget(manage_button)
        layout.addLayout(bottom)
        self.set_knowledge_bases([])

    def set_knowledge_bases(self, rows: list[tuple[str, int]]) -> None:
        """Show ``(name, chunk count)`` rows, in the order given."""
        self._rows = list(rows)
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._buttons = []
        for row, (name, count) in enumerate(self._rows):
            self._grid.addWidget(ElidedLabel(name, self), row, 0)
            count_label = QLabel(f"{count:,} chunks" if count else "not built", self)
            count_label.setEnabled(False)
            self._grid.addWidget(count_label, row, 1)
            update = QToolButton(self)
            update.setText("Update")
            update.setToolTip(f"Index new and changed files in {name}, and drop deleted ones.")
            update.clicked.connect(lambda _c=False, n=name: self.update_requested.emit(n))
            self._grid.addWidget(update, row, 2)
            rebuild = QToolButton(self)
            rebuild.setText("Rebuild")
            rebuild.setToolTip(f"Re-index every file in {name} from scratch.")
            rebuild.clicked.connect(lambda _c=False, n=name: self.rebuild_requested.emit(n))
            self._grid.addWidget(rebuild, row, 3)
            self._buttons += [update, rebuild]
        self._empty_label.setVisible(not self._rows)
        self._apply_busy()

    def set_busy(self, busy: bool, status: str = "") -> None:
        """While an index is being built, every button is disabled; one
        build at a time keeps the embedding endpoint from being flooded."""
        self._busy = busy
        self.set_status(status)
        self._apply_busy()

    def set_status(self, text: str) -> None:
        self._status_label.setText(text)
        self._status_label.setVisible(bool(text))

    @property
    def is_busy(self) -> bool:
        return self._busy

    @property
    def names(self) -> list[str]:
        return [name for name, _count in self._rows]

    def summary(self) -> str:
        """One line for the collapsed section header."""
        if self._busy:
            return "building…"
        count = len(self._rows)
        if count == 0:
            return "none"
        if count == 1:
            return self._rows[0][0]
        return f"{count} knowledge bases"

    def _apply_busy(self) -> None:
        for button in self._buttons:
            button.setEnabled(not self._busy)


__all__ = ["KnowledgePanel"]
