"""``SecurityPanel``: safety mode, scripting, interpreter, allowed commands."""

from __future__ import annotations

from aida.ui.qt._qt import QToolButton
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
    panel._mode_combo.setCurrentIndex(panel._mode_combo.findData("relaxed"))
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
    assert panel.summary() == "asks before changes · no scripts"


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
    assert panel.summary() == "asks before changes · 1 allowed command"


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
        "aida.ui.qt.python_field.QFileDialog.getOpenFileName",
        lambda *a, **k: ("/opt/other/bin/python", ""),
    )
    # Not a click: the button opens its menu in a blocking native loop.
    panel._python_field._fill_menu()
    panel._python_field._menu.actions()[-1].trigger()  # "Browse for a File…"
    assert paths == ["/usr/bin/python3", "/opt/other/bin/python"]


def test_unsaved_marker(qapp) -> None:
    panel = _panel()
    panel.set_unsaved(True)
    assert panel.has_unsaved_changes is True
    assert panel._save_button.text().endswith("*")
    panel.set_unsaved(False)
    assert panel._unsaved_label.isHidden()


def test_add_reuses_a_blank_row(qapp) -> None:
    """Each click on Add used to leave another empty row behind."""
    panel = SecurityPanel()
    for _ in range(3):
        panel._add_command_button.click()
    assert panel._command_list.count() == 1


def test_editing_a_row_into_a_duplicate_shows_it_once(qapp) -> None:
    panel = SecurityPanel()
    panel.add_command("ls")
    panel.add_command("pwd")
    panel._command_list.item(1).setText("ls")
    assert panel.command_allowlist == ["ls"]
    assert panel._command_list.count() == 1


def test_a_pasted_interpreter_path_loses_its_quotes(qapp) -> None:
    panel = SecurityPanel()
    emitted: list[str] = []
    panel.python_interpreter_changed.connect(emitted.append)
    panel._interpreter_edit.setText('"/opt/my env/bin/python"')
    panel._on_interpreter_edited()
    assert emitted == ["/opt/my env/bin/python"]
    assert panel._interpreter_edit.text() == "/opt/my env/bin/python"


def test_save_reports_an_interpreter_still_being_typed(qapp) -> None:
    """On macOS a click does not take focus, so the line edit's
    editingFinished has not fired when Save is clicked."""
    panel = SecurityPanel()
    order: list[str] = []
    panel.python_interpreter_changed.connect(lambda path: order.append(f"edit {path}"))
    panel.save_to_workspace_requested.connect(lambda: order.append("save"))
    panel._interpreter_edit.setText("/opt/py/bin/python")  # typed, focus never left
    panel._save_button.click()
    assert order == ["edit /opt/py/bin/python", "save"]


def test_global_allowlist_line_can_be_updated_on_its_own(qapp) -> None:
    panel = SecurityPanel()
    panel.set_global_allowlist(["ls", "pwd"])
    assert "ls, pwd" in panel._global_label.text()
    panel.set_global_allowlist([])
    assert panel._global_label.text() == ""


def test_found_environments_menu_fills_the_interpreter(qapp, monkeypatch) -> None:
    from aida.coding.interpreters import PythonEnvironment

    monkeypatch.setattr(
        "aida.ui.qt.python_field.find_python_environments",
        lambda: [
            PythonEnvironment("AIDA's own (aida)", "/opt/conda/envs/aida/bin/python"),
            PythonEnvironment("pyirena", "/opt/conda/envs/pyirena/bin/python"),
        ],
    )
    panel = _panel()
    paths = _record(panel.python_interpreter_changed)
    menu = panel._python_field._menu
    panel._python_field._fill_menu()
    labels = [action.text() for action in menu.actions()]
    assert "pyirena — /opt/conda/envs/pyirena/bin/python" in labels
    # The environments come first; browsing for a file is the last entry,
    # and any click on the button opens this menu (no split-button arrow).
    assert labels[0] == "Environments found on this computer:"
    assert labels[-1] == "Browse for a File…"
    assert panel._choose_button.popupMode() == QToolButton.ToolButtonPopupMode.InstantPopup
    assert panel._choose_button.text() == "Choose ▼"
    next(a for a in menu.actions() if a.text().startswith("pyirena")).trigger()
    assert panel._interpreter_edit.text() == "/opt/conda/envs/pyirena/bin/python"
    next(a for a in menu.actions() if a.text().startswith("AIDA's own")).trigger()
    assert panel._interpreter_edit.text() == ""  # empty means AIDA's own Python
    assert paths == ["/opt/conda/envs/pyirena/bin/python", ""]


def test_test_button_reports_version_and_pyirena(qapp, monkeypatch) -> None:
    from aida.coding.interpreters import PythonProbe
    from tests.ui._qt_test_utils import pump_until

    monkeypatch.setattr(
        "aida.ui.qt.python_field.probe_python",
        lambda path: PythonProbe(ok=True, version="3.12.4", pyirena="1.3.1"),
    )
    panel = _panel()
    panel._python_field.test_button.click()
    label = panel._python_field.result_label
    assert pump_until(qapp, lambda: label.text() == "Python 3.12.4 · pyIrena 1.3.1")


def _type_command(qapp, panel: SecurityPanel, text: str) -> None:
    from tests.ui._qt_test_utils import pump_until

    panel._on_add_command()
    row = panel._command_list.item(panel._command_list.count() - 1)
    # Add opened an editor on the new row; typing ends by closing it.
    panel._command_list.closePersistentEditor(row)
    row.setText(text)
    pump_until(qapp, lambda: not panel._asking_about_patterns, timeout=2.0)


def test_a_typed_broad_pattern_is_asked_about_and_dropped_on_no(qapp, monkeypatch) -> None:
    from aida.ui.qt._qt import QMessageBox

    panel = _panel()
    lists = _record(panel.command_allowlist_changed)
    asked: list[str] = []

    def answer_no(box):
        asked.append(box.text())
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "exec", answer_no)
    _type_command(qapp, panel, "curl *")

    assert len(asked) == 1 and "'curl *'" in asked[0]
    assert lists == []
    assert panel.command_allowlist == ["git status"]
    texts = [panel._command_list.item(i).text() for i in range(panel._command_list.count())]
    assert texts == ["git status"]


def test_a_typed_broad_pattern_is_kept_on_yes(qapp, monkeypatch) -> None:
    from aida.ui.qt._qt import QMessageBox

    panel = _panel()
    lists = _record(panel.command_allowlist_changed)
    monkeypatch.setattr(QMessageBox, "exec", lambda box: QMessageBox.StandardButton.Yes)
    _type_command(qapp, panel, "git *")

    assert lists == [["git status", "git *"]]


def test_a_narrow_typed_pattern_is_not_asked_about(qapp, monkeypatch) -> None:
    from aida.ui.qt._qt import QMessageBox

    panel = _panel()
    lists = _record(panel.command_allowlist_changed)
    asked: list = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: asked.append(box) or 0)
    _type_command(qapp, panel, "git log *")

    assert asked == []
    assert lists == [["git status", "git log *"]]
