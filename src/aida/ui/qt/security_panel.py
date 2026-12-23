"""``SecurityPanel``: what the agent may do without asking, for the active
workspace — safety mode, whether it may run scripts and commands, which
Python runs them, and which commands need no confirmation.

Like ``FolderDisplay``, every edit applies to the running chat at once
(``MainWindow`` pushes it into the session) and **Save to Workspace** keeps
it for future chats. The allowed commands are an editable list: **Add**
starts a new row, a double-click edits one, **Remove** (or Delete) drops
the selected ones. Commands allowed in every workspace (Settings) are shown
below it, read-only.
"""

from __future__ import annotations

from pathlib import Path

from aida.ui.qt._qt import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    Qt,
    QToolButton,
    QVBoxLayout,
    QWidget,
    Signal,
)

#: Rows of the allowed-commands list visible without scrolling.
COMMAND_ROWS_VISIBLE = 5

SAFETY_MODE_TOOLTIPS = {
    "confirm": "Ask before every write or delete, even inside the workspace's folders.",
    "relaxed": "Write and delete inside the workspace's folders without asking; "
    "anything outside them still asks.",
}


class _CommandList(QListWidget):
    """Editable rows; Delete or Backspace asks to remove the selected ones."""

    delete_pressed = Signal()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self.state() != QAbstractItemView.State.EditingState and event.key() in (
            Qt.Key.Key_Delete,
            Qt.Key.Key_Backspace,
        ):
            self.delete_pressed.emit()
            return
        super().keyPressEvent(event)


class SecurityPanel(QGroupBox):
    """Safety mode, scripting, interpreter and allowed commands."""

    safety_mode_changed = Signal(str)
    scripting_enabled_changed = Signal(bool)
    command_allowlist_changed = Signal(list)
    python_interpreter_changed = Signal(str)
    save_to_workspace_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Security", parent)
        self._patterns: list[str] = []
        self._interpreter = ""
        self._unsaved = False

        layout = QVBoxLayout(self)
        layout.setSpacing(4)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Safety mode:", self))
        self._mode_combo = QComboBox(self)
        for mode, tooltip in SAFETY_MODE_TOOLTIPS.items():
            self._mode_combo.addItem(mode)
            self._mode_combo.setItemData(
                self._mode_combo.count() - 1, tooltip, Qt.ItemDataRole.ToolTipRole
            )
        self._mode_combo.currentTextChanged.connect(self._on_mode_changed)
        mode_row.addWidget(self._mode_combo)
        mode_row.addStretch(1)
        layout.addLayout(mode_row)

        self._scripting_check = QCheckBox("Allow running scripts and commands", self)
        self._scripting_check.setToolTip(
            "Off: the agent has no run_python_script or run_command in this workspace."
        )
        self._scripting_check.toggled.connect(self._on_scripting_toggled)
        layout.addWidget(self._scripting_check)

        interpreter_row = QHBoxLayout()
        interpreter_row.addWidget(QLabel("Python:", self))
        self._interpreter_edit = QLineEdit(self)
        self._interpreter_edit.setPlaceholderText("(the Python AIDA runs under)")
        self._interpreter_edit.setToolTip("The Python executable run_python_script uses.")
        self._interpreter_edit.editingFinished.connect(self._on_interpreter_edited)
        interpreter_row.addWidget(self._interpreter_edit, stretch=1)
        self._browse_button = QToolButton(self)
        self._browse_button.setText("Browse…")
        self._browse_button.clicked.connect(self._on_browse_interpreter)
        interpreter_row.addWidget(self._browse_button)
        layout.addLayout(interpreter_row)

        commands_header = QHBoxLayout()
        commands_label = QLabel("Allowed commands", self)
        font = commands_label.font()
        font.setBold(True)
        commands_label.setFont(font)
        commands_label.setToolTip(
            "run_command runs these without asking. A trailing * accepts any further "
            "arguments: git log * allows every git log."
        )
        commands_header.addWidget(commands_label)
        commands_header.addStretch(1)
        self._add_command_button = QToolButton(self)
        self._add_command_button.setText("Add")
        self._add_command_button.setToolTip("Add a command pattern, e.g. git status or git log *")
        self._add_command_button.clicked.connect(self._on_add_command)
        commands_header.addWidget(self._add_command_button)
        self._remove_command_button = QToolButton(self)
        self._remove_command_button.setText("Remove")
        self._remove_command_button.clicked.connect(self._on_remove_commands)
        commands_header.addWidget(self._remove_command_button)
        layout.addLayout(commands_header)

        self._command_list = _CommandList(self)
        self._command_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._command_list.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        row_height = self._command_list.fontMetrics().height() + 6
        self._command_list.setFixedHeight(
            COMMAND_ROWS_VISIBLE * row_height + 2 * self._command_list.frameWidth() + 4
        )
        self._command_list.itemChanged.connect(self._on_command_edited)
        self._command_list.delete_pressed.connect(self._on_remove_commands)
        layout.addWidget(self._command_list)

        self._global_label = QLabel("", self)
        self._global_label.setWordWrap(True)
        self._global_label.setEnabled(False)  # greyed: read-only here
        layout.addWidget(self._global_label)

        save_row = QHBoxLayout()
        self._unsaved_label = QLabel("", self)
        self._unsaved_label.setWordWrap(True)
        save_row.addWidget(self._unsaved_label, stretch=1)
        self._save_button = QPushButton("Save to Workspace", self)
        self._save_button.clicked.connect(self.save_to_workspace_requested.emit)
        # Natural width, right-aligned, like every panel button in the column.
        self._save_button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        save_row.addWidget(
            self._save_button, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom
        )
        layout.addLayout(save_row)

        self.set_settings(
            safety_mode="confirm",
            scripting_enabled=True,
            command_allowlist=[],
            python_interpreter=None,
            global_allowlist=[],
        )
        self.set_unsaved(False)

    # --- state -------------------------------------------------------------

    def set_settings(
        self,
        *,
        safety_mode: str,
        scripting_enabled: bool,
        command_allowlist: list[str],
        python_interpreter: str | None,
        global_allowlist: list[str],
    ) -> None:
        """Show a workspace's settings; emits nothing."""
        self._patterns = list(command_allowlist)
        self._interpreter = python_interpreter or ""
        for widget in (self._mode_combo, self._scripting_check):
            widget.blockSignals(True)
        try:
            self.set_safety_mode(safety_mode)
            self._scripting_check.setChecked(scripting_enabled)
        finally:
            for widget in (self._mode_combo, self._scripting_check):
                widget.blockSignals(False)
        self._interpreter_edit.setText(self._interpreter)
        self._refresh_command_rows()
        self._global_label.setText(
            "Also allowed in every workspace (Settings): " + ", ".join(global_allowlist)
            if global_allowlist
            else ""
        )
        self._global_label.setVisible(bool(global_allowlist))
        self._update_enabled()

    def set_safety_mode(self, mode: str) -> None:
        """Select ``mode`` without emitting (used to undo a cancelled change)."""
        blocked = self._mode_combo.blockSignals(True)
        try:
            index = self._mode_combo.findText(mode)
            self._mode_combo.setCurrentIndex(max(index, 0))
            self._mode_combo.setToolTip(SAFETY_MODE_TOOLTIPS.get(mode, ""))
        finally:
            self._mode_combo.blockSignals(blocked)

    def add_command(self, pattern: str) -> None:
        """Append ``pattern`` (if new) and emit the changed list."""
        pattern = pattern.strip()
        if not pattern or pattern in self._patterns:
            return
        self._patterns.append(pattern)
        self._refresh_command_rows()
        self.command_allowlist_changed.emit(list(self._patterns))

    def set_unsaved(self, unsaved: bool) -> None:
        self._unsaved = unsaved
        self._save_button.setText("Save to Workspace *" if unsaved else "Save to Workspace")
        self._unsaved_label.setText(
            "Applied to this chat. Save to keep it for future chats." if unsaved else ""
        )
        self._unsaved_label.setVisible(unsaved)

    @property
    def has_unsaved_changes(self) -> bool:
        return self._unsaved

    @property
    def safety_mode(self) -> str:
        return self._mode_combo.currentText()

    @property
    def scripting_enabled(self) -> bool:
        return self._scripting_check.isChecked()

    @property
    def command_allowlist(self) -> list[str]:
        return list(self._patterns)

    @property
    def python_interpreter(self) -> str | None:
        return self._interpreter or None

    def summary(self) -> str:
        """One line for the collapsed section header."""
        if not self.scripting_enabled:
            return f"{self.safety_mode} · no scripts"
        count = len(self._patterns)
        noun = "command" if count == 1 else "commands"
        return f"{self.safety_mode} · {count} allowed {noun}"

    # --- internals ---------------------------------------------------------

    def _refresh_command_rows(self) -> None:
        self._command_list.blockSignals(True)
        try:
            self._command_list.clear()
            for pattern in self._patterns:
                item = QListWidgetItem(pattern, self._command_list)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        finally:
            self._command_list.blockSignals(False)
        self._remove_command_button.setEnabled(bool(self._patterns))

    def _update_enabled(self) -> None:
        enabled = self._scripting_check.isChecked()
        for widget in (
            self._interpreter_edit,
            self._browse_button,
            self._command_list,
            self._add_command_button,
            self._remove_command_button,
        ):
            widget.setEnabled(enabled)
        if enabled:
            self._remove_command_button.setEnabled(bool(self._patterns))

    def _rows(self) -> list[str]:
        texts = (
            self._command_list.item(row).text().strip() for row in range(self._command_list.count())
        )
        return list(dict.fromkeys(text for text in texts if text))

    def _on_mode_changed(self, mode: str) -> None:
        self._mode_combo.setToolTip(SAFETY_MODE_TOOLTIPS.get(mode, ""))
        self.safety_mode_changed.emit(mode)

    def _on_scripting_toggled(self, checked: bool) -> None:
        self._update_enabled()
        self.scripting_enabled_changed.emit(checked)

    def _on_add_command(self) -> None:
        self._command_list.blockSignals(True)
        try:
            item = QListWidgetItem("", self._command_list)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        finally:
            self._command_list.blockSignals(False)
        self._command_list.setCurrentItem(item)
        self._command_list.editItem(item)

    def _on_command_edited(self, _item: QListWidgetItem) -> None:
        rows = self._rows()
        if rows == self._patterns:
            return
        self._patterns = rows
        self._remove_command_button.setEnabled(bool(rows))
        self.command_allowlist_changed.emit(list(rows))

    def _on_remove_commands(self) -> None:
        selected = self._command_list.selectedItems() or (
            [self._command_list.currentItem()] if self._command_list.currentItem() else []
        )
        if not selected:
            return
        for item in selected:
            self._command_list.takeItem(self._command_list.row(item))
        rows = self._rows()
        self._remove_command_button.setEnabled(bool(rows))
        if rows != self._patterns:
            self._patterns = rows
            self.command_allowlist_changed.emit(list(rows))

    def _on_interpreter_edited(self) -> None:
        text = self._interpreter_edit.text().strip()
        if text == self._interpreter:
            return
        self._interpreter = text
        self.python_interpreter_changed.emit(text)

    def _on_browse_interpreter(self) -> None:
        start = str(Path(self._interpreter).parent) if self._interpreter else ""
        path, _filter = QFileDialog.getOpenFileName(self, "Python Interpreter", start)
        if not path:
            return
        self._interpreter_edit.setText(path)
        self._interpreter = path
        self.python_interpreter_changed.emit(path)


__all__ = ["SecurityPanel"]
