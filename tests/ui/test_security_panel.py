"""``SecurityPanel``: safety mode, scripting, interpreter, allowed commands."""

from __future__ import annotations

from aida.ui.qt.security_panel import SecurityPanel


def _panel(**overrides) -> SecurityPanel:
    panel = SecurityPanel()
    settings = dict(
        safety_mode="confirm",
        scripting_enabled=True,
        command_allowlist=["git status"],
        python_interpreter="/opt/env/bin/python",
        global_allowlist=["ls"],
    )
    settings.update(overrides)
    panel.set_settings(**settings)
    return panel


def _record(signal) -> list:
    received: list = []
    signal.connect(received.append)
    return received


def test_set_settings_shows_values_and_emits_nothing(qapp) -> None:
    panel = SecurityPanel()
    emitted = [
        _record(panel.safety_mode_changed),
        _record(panel.scripting_enabled_changed),
        _record(panel.command_allowlist_changed),
    ]
    panel.set_settings(
        safety_mode="relaxed",
        scripting_enabled=True,
        command_allowlist=["git status", "git log *"],
        python_interpreter="/opt/env/bin/python",
        global_allowlist=["ls"],
    )
    assert panel.safety_mode == "relaxed"
    assert panel.command_allowlist == ["git status", "git log *"]
    assert panel.python_interpreter == "/opt/env/bin/python"
    assert "ls" in panel._global_label.text()
    assert all(received == [] for received in emitted)


def test_changing_the_mode_emits_it(qapp) -> None:
    panel = _panel()
    modes = _record(panel.safety_mode_changed)
    panel._mode_combo.setCurrentText("relaxed")
    assert modes == ["relaxed"]
    panel.set_safety_mode("confirm")  # an undo emits nothing
    assert modes == ["relaxed"]


def test_turning_scripting_off_greys_the_scripting_fields(qapp) -> None:
    panel = _panel()
    toggles = _record(panel.scripting_enabled_changed)
    panel._scripting_check.setChecked(False)
    assert toggles == [False]
    assert panel._command_list.isEnabled() is False
    assert panel._interpreter_edit.isEnabled() is False
    assert panel.summary() == "confirm · no scripts"


def test_add_edit_and_remove_commands(qapp) -> None:
    panel = _panel()
    lists = _record(panel.command_allowlist_changed)

    panel._on_add_command()
    new_row = panel._command_list.item(1)
    assert lists == []  # an empty row is not a command yet
    new_row.setText("git log *")
    assert lists == [["git status", "git log *"]]

    panel._command_list.clearSelection()
    panel._command_list.item(0).setSelected(True)
    panel._remove_command_button.click()
    assert lists[-1] == ["git log *"]
    assert panel.summary() == "confirm · 1 allowed command"


def test_add_command_skips_duplicates(qapp) -> None:
    panel = _panel()
    lists = _record(panel.command_allowlist_changed)
    panel.add_command("git status")
    panel.add_command("  ")
    assert lists == []
    panel.add_command("du *")
    assert lists == [["git status", "du *"]]


def test_interpreter_edit_and_browse(qapp, monkeypatch) -> None:
    panel = _panel()
    paths = _record(panel.python_interpreter_changed)
    panel._interpreter_edit.setText("/usr/bin/python3")
    panel._on_interpreter_edited()
    monkeypatch.setattr(
        "aida.ui.qt.security_panel.QFileDialog.getOpenFileName",
        lambda *a, **k: ("/opt/other/bin/python", ""),
    )
    panel._browse_button.click()
    assert paths == ["/usr/bin/python3", "/opt/other/bin/python"]


def test_unsaved_marker(qapp) -> None:
    panel = _panel()
    panel.set_unsaved(True)
    assert panel.has_unsaved_changes is True
    assert panel._save_button.text().endswith("*")
    panel.set_unsaved(False)
    assert panel._unsaved_label.isHidden()
