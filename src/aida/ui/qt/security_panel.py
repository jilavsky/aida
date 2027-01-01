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

from aida.config.paths import normalize_pasted_path
from aida.ui.qt._qt import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    Qt,
    QTimer,
    QToolButton,
    QVBoxLayout,
    QWidget,
    Signal,
)
from aida.ui.qt.forms import (
    confirm_broad_patterns,
    fill_safety_mode_combo,
    safety_mode_of,
    select_safety_mode,
)
from aida.ui.qt.python_field import PythonInterpreterField
from aida.ui.qt.read_only_commands_dialog import ReadOnlyCommandsDialog
from aida.workspace.command_allowlist import broad_pattern_warnings

#: The safety mode in the collapsed section's one-line summary.
SAFETY_MODE_SHORT = {"confirm": "asks before changes", "relaxed": "relaxed, no asking"}

#: Rows of the allowed-commands list visible without scrolling.
COMMAND_ROWS_VISIBLE = 5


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
        # A broad pattern typed into the list is asked about once its editor
        # has closed; edits reported meanwhile wait for that answer.
        self._asking_about_patterns = False
        self._interpreter = ""
        self._unsaved = False

        layout = QVBoxLayout(self)
        layout.setSpacing(4)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Safety mode:", self))
        self._mode_combo = QComboBox(self)
        fill_safety_mode_combo(self._mode_combo, "confirm")
        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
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
        python_label = QLabel("Python:", self)
        interpreter_row.addWidget(python_label, 0, Qt.AlignmentFlag.AlignTop)
        self._python_field = PythonInterpreterField(parent=self)
        self._interpreter_edit = self._python_field.edit
        self._choose_button = self._python_field.choose_button
        self._interpreter_edit.setToolTip("The Python executable run_python_script uses.")
        self._interpreter_edit.editingFinished.connect(self._on_interpreter_edited)
        self._python_field.path_chosen.connect(self._on_interpreter_chosen)
        interpreter_row.addWidget(self._python_field, stretch=1)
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
        # The read-only picker sits in Add's drop-down rather than on a
        # button of its own, which would widen this column's minimum.
        self._add_command_menu = QMenu(self._add_command_button)
        self._add_command_menu.addAction("Add Read-Only Commands…", self._on_add_read_only)
        self._add_command_button.setMenu(self._add_command_menu)
        self._add_command_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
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
        # A row left blank, or edited into a copy of another, is tidied once
        # its editor closes.
        self._command_list.itemDelegate().closeEditor.connect(
            lambda *_args: QTimer.singleShot(0, self._tidy_command_rows)
        )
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
        self._save_button.clicked.connect(self._on_save_clicked)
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
        self.set_global_allowlist(global_allowlist)
        self._update_enabled()

    def set_global_allowlist(self, patterns: list[str]) -> None:
        """Show the commands allowed in every workspace (Settings)."""
        self._global_label.setText(
            "Also allowed in every workspace (Settings): " + ", ".join(patterns) if patterns else ""
        )
        self._global_label.setVisible(bool(patterns))

    def commit_pending_edits(self) -> None:
        """Report an interpreter path or command row still being typed.

        Their edits are reported when the field loses focus, and on macOS
        clicking a button does not take focus, so a save handler calls this
        first."""
        if self._command_list.state() == QAbstractItemView.State.EditingState:
            index = self._command_list.currentIndex()
            editor = self._command_list.indexWidget(index) if index.isValid() else None
            if editor is not None:
                self._command_list.commitData(editor)
                self._command_list.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)
        self._on_interpreter_edited()

    def set_safety_mode(self, mode: str) -> None:
        """Select ``mode`` without emitting (used to undo a cancelled change)."""
        blocked = self._mode_combo.blockSignals(True)
        try:
            select_safety_mode(self._mode_combo, mode)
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
        """The config word, ``confirm`` or ``relaxed``."""
        return safety_mode_of(self._mode_combo)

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
        mode = SAFETY_MODE_SHORT.get(self.safety_mode, self.safety_mode)
        if not self.scripting_enabled:
            return f"{mode} · no scripts"
        count = len(self._patterns)
        noun = "command" if count == 1 else "commands"
        return f"{mode} · {count} allowed {noun}"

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
            self._python_field,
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

    def _on_mode_changed(self, _index: int) -> None:
        mode = self.safety_mode
        select_safety_mode(self._mode_combo, mode)  # refreshes the tooltip
        self.safety_mode_changed.emit(mode)

    def _on_scripting_toggled(self, checked: bool) -> None:
        self._update_enabled()
        self.scripting_enabled_changed.emit(checked)

    def _on_add_command(self) -> None:
        item = self._blank_row()
        if item is None:
            self._command_list.blockSignals(True)
            try:
                item = QListWidgetItem("", self._command_list)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            finally:
                self._command_list.blockSignals(False)
        self._command_list.setCurrentItem(item)
        self._command_list.editItem(item)

    def _blank_row(self) -> QListWidgetItem | None:
        for row in range(self._command_list.count()):
            item = self._command_list.item(row)
            if not item.text().strip():
                return item
        return None

    def _on_command_edited(self, _item: QListWidgetItem) -> None:
        if self._asking_about_patterns:
            return
        rows = self._rows()
        if rows != self._patterns:
            if broad_pattern_warnings(rows, self._patterns):
                # Not applied until the user answers: a broad pattern would
                # let the running chat run commands unasked meanwhile.
                self._asking_about_patterns = True
                QTimer.singleShot(0, self._confirm_edited_rows)
                return
            self._apply_rows(rows)
        if self._command_list.state() != QAbstractItemView.State.EditingState:
            self._tidy_command_rows()

    def _confirm_edited_rows(self) -> None:
        """Ask about the broad patterns typed into the list; a refused one
        is dropped from it, the other edits are kept."""
        if self._command_list.state() == QAbstractItemView.State.EditingState:
            QTimer.singleShot(50, self._confirm_edited_rows)
            return
        rows = self._rows()
        try:
            if not confirm_broad_patterns(self, rows, self._patterns):
                rows = [
                    row
                    for row in rows
                    if row in self._patterns or not broad_pattern_warnings([row], [])
                ]
        finally:
            self._asking_about_patterns = False
        if rows != self._patterns:
            self._apply_rows(rows)
        self._tidy_command_rows()

    def _apply_rows(self, rows: list[str]) -> None:
        self._patterns = rows
        self._remove_command_button.setEnabled(bool(rows))
        self.command_allowlist_changed.emit(list(rows))

    def _tidy_command_rows(self) -> None:
        """Show one row per allowed pattern: drop blank rows and duplicates
        an edit left behind. Waits while a row is being edited or a typed
        pattern is being asked about."""
        if self._asking_about_patterns:
            return
        if self._command_list.state() == QAbstractItemView.State.EditingState:
            return
        shown = [self._command_list.item(row).text() for row in range(self._command_list.count())]
        if shown != self._patterns:
            self._refresh_command_rows()

    def _on_add_read_only(self) -> None:
        self.commit_pending_edits()
        added = ReadOnlyCommandsDialog.ask(self._patterns, self)
        if added:
            self._apply_rows([*self._patterns, *added])
            self._refresh_command_rows()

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

    def _on_save_clicked(self) -> None:
        self.commit_pending_edits()
        self.save_to_workspace_requested.emit()

    def _on_interpreter_edited(self) -> None:
        # Quotes, shell escapes and file:// from a pasted path are removed,
        # as the workspace editor does when it saves.
        text = normalize_pasted_path(self._interpreter_edit.text())
        if text != self._interpreter_edit.text():
            self._interpreter_edit.setText(text)
        if text == self._interpreter:
            return
        self._interpreter = text
        self.python_interpreter_changed.emit(text)

    def _on_interpreter_chosen(self, path: str) -> None:
        """Browse… or the found-environments menu filled the field."""
        if path == self._interpreter:
            return
        self._interpreter = path
        self.python_interpreter_changed.emit(path)


__all__ = ["SecurityPanel"]
