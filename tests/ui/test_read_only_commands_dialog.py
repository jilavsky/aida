"""``ReadOnlyCommandsDialog`` and where it is offered."""

from __future__ import annotations

from aida.ui.qt._qt import QDialog, QPlainTextEdit, Qt
from aida.ui.qt.read_only_commands_dialog import (
    ReadOnlyCommandsDialog,
    add_read_only_commands_to,
)
from aida.workspace.command_allowlist import read_only_patterns


def _row(dialog: ReadOnlyCommandsDialog, pattern: str):
    for row in range(dialog.list.count()):
        item = dialog.list.item(row)
        if item.data(Qt.ItemDataRole.UserRole) == pattern:
            return item
    raise AssertionError(pattern)


def test_every_read_only_pattern_is_offered_unticked(qapp):
    dialog = ReadOnlyCommandsDialog([])
    assert dialog.list.count() == len(read_only_patterns())
    assert dialog.chosen() == []


def test_already_allowed_patterns_are_ticked_and_greyed(qapp):
    dialog = ReadOnlyCommandsDialog(["git status"])
    item = _row(dialog, "git status")
    assert item.checkState() == Qt.CheckState.Checked
    assert not item.flags() & Qt.ItemFlag.ItemIsEnabled
    assert dialog.chosen() == []  # not added a second time


def test_chosen_returns_the_newly_ticked_patterns(qapp):
    dialog = ReadOnlyCommandsDialog([])
    _row(dialog, "git log *").setCheckState(Qt.CheckState.Checked)
    _row(dialog, "pip list").setCheckState(Qt.CheckState.Checked)
    assert set(dialog.chosen()) == {"git log *", "pip list"}


def test_adding_to_a_text_box_appends_lines(qapp, monkeypatch):
    monkeypatch.setattr(
        ReadOnlyCommandsDialog, "ask", staticmethod(lambda existing, parent=None: ["pip list"])
    )
    edit = QPlainTextEdit("git status\n\n")
    add_read_only_commands_to(edit)
    assert edit.toPlainText() == "git status\npip list"


def test_cancelling_adds_nothing(qapp, monkeypatch):
    monkeypatch.setattr(ReadOnlyCommandsDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    assert ReadOnlyCommandsDialog.ask([]) == []


def test_the_security_panel_adds_the_chosen_patterns(qapp, monkeypatch):
    from aida.ui.qt.security_panel import SecurityPanel

    monkeypatch.setattr(
        ReadOnlyCommandsDialog, "ask", staticmethod(lambda existing, parent=None: ["pip list"])
    )
    panel = SecurityPanel()
    panel.set_settings(
        safety_mode="confirm",
        scripting_enabled=True,
        python_interpreter="",
        command_allowlist=["git status"],
        global_allowlist=[],
    )
    # In Add's drop-down, so the narrow column does not widen.
    actions = [a.text() for a in panel._add_command_button.menu().actions()]
    assert actions == ["Add Read-Only Commands…"]
    emitted = []
    panel.command_allowlist_changed.connect(emitted.append)
    panel._on_add_read_only()
    assert panel.command_allowlist == ["git status", "pip list"]
    assert emitted == [["git status", "pip list"]]
    rows = [panel._command_list.item(r).text() for r in range(panel._command_list.count())]
    assert rows == ["git status", "pip list"]
