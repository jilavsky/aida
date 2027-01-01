"""Pick known read-only commands to add to the allowed commands.

Offered next to every editor of the allowed commands (the Security section,
the workspace editor, Settings), so a useful list does not have to be
typed, and does not start from broad patterns like ``python *``. The list
is ``aida.workspace.command_allowlist.read_only_patterns``: commands that
only read, whatever their arguments. A path outside the workspace's folders
still asks (``SafetyGuard.authorize_execute``).
"""

from __future__ import annotations

from aida.ui.qt._qt import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    Qt,
    QVBoxLayout,
    QWidget,
)
from aida.workspace.command_allowlist import read_only_patterns

#: Item data holding a row's pattern.
_PATTERN_ROLE = Qt.ItemDataRole.UserRole


class ReadOnlyCommandsDialog(QDialog):
    """A checklist of the read-only patterns; the ones already allowed are
    shown ticked and greyed out."""

    def __init__(self, existing: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Read-Only Commands")
        layout = QVBoxLayout(self)
        intro = QLabel(
            "These commands only read. Ticked ones run without asking inside the "
            "workspace's folders; a path outside them still asks.",
            self,
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.list = QListWidget(self)
        allowed = set(existing)
        for pattern, description in read_only_patterns():
            item = QListWidgetItem(f"{pattern}    —  {description}", self.list)
            item.setData(_PATTERN_ROLE, pattern)
            if pattern in allowed:
                item.setCheckState(Qt.CheckState.Checked)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                item.setToolTip("Already allowed")
            else:
                item.setCheckState(Qt.CheckState.Unchecked)
        layout.addWidget(self.list)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(480, 460)

    def chosen(self) -> list[str]:
        """The newly ticked patterns, in list order."""
        chosen = []
        for row in range(self.list.count()):
            item = self.list.item(row)
            if (
                item.flags() & Qt.ItemFlag.ItemIsEnabled
                and item.checkState() == Qt.CheckState.Checked
            ):
                chosen.append(item.data(_PATTERN_ROLE))
        return chosen

    @staticmethod
    def ask(existing: list[str], parent: QWidget | None = None) -> list[str]:
        """Show the dialog; the patterns to add, empty when cancelled."""
        dialog = ReadOnlyCommandsDialog(existing, parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return []
        return dialog.chosen()


def add_read_only_commands_to(edit: QPlainTextEdit, parent: QWidget | None = None) -> None:
    """For an allowed-commands text box (one pattern per line): ask, then
    append the chosen patterns as new lines."""
    lines = [line.strip() for line in edit.toPlainText().splitlines() if line.strip()]
    added = ReadOnlyCommandsDialog.ask(lines, parent)
    if added:
        edit.setPlainText("\n".join([*lines, *added]))


__all__ = ["ReadOnlyCommandsDialog", "add_read_only_commands_to"]
