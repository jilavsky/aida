"""Tests for aida.ui.qt.workspace_management_dialog (U1) — same
config-CRUD-only, no-bridge-needed pattern as
tests/ui/test_mcp_management_dialog.py's Add/Edit/Remove tests."""

from __future__ import annotations

from pathlib import Path

from aida.config.settings import (
    KnowledgeBaseConfig,
    McpConfig,
    McpServerConfig,
    ProviderProfile,
    QuickTask,
    load_settings,
    load_workspaces_config,
)
from aida.ui.qt._qt import QDialog, QMessageBox
from aida.ui.qt.workspace_management_dialog import WorkspaceFormDialog, WorkspaceManagementDialog
from aida.workspace.workspaces import WorkspaceConfig
from tests.ui._qt_test_utils import save_settings


def _settings_with_a_profile(aida_home: Path):
    settings = load_settings()
    settings.providers.profiles["mock-profile"] = ProviderProfile(
        name="mock-profile", kind="openai_compat", model="mock-model"
    )
    return settings


# --- WorkspaceFormDialog ------------------------------------------------------


def test_workspace_form_seeds_fields_when_editing(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    workspace = WorkspaceConfig(
        name="pyirena",
        profile="mock-profile",
        source_folders=["/data/in"],
        target_folder="/data/out",
        sidecar_folder_name="figures",
        mcp_group="analysis",
        system_prompt="You are a SAXS expert.",
        safety="confirm",
        scripting_enabled=False,
        python_interpreter="/usr/bin/python3",
        command_allowlist=["git status"],
        script_timeout_seconds=180.0,
        templates_dir="/data/templates",
        saved_scripts_dir="/data/scripts",
    )
    dialog = WorkspaceFormDialog(
        settings=settings, skills_dir=aida_home / "skills", workspace=workspace
    )

    assert dialog._name_edit.isReadOnly()
    assert dialog._name_edit.text() == "pyirena"
    assert dialog._profile_combo.currentText() == "mock-profile"
    assert dialog._source_folders_edit.paths() == ["/data/in"]
    assert dialog._target_folder_edit.text() == "/data/out"
    assert dialog._mcp_group_combo.currentText() == "analysis"
    assert dialog._system_prompt_edit.toPlainText() == "You are a SAXS expert."
    assert not dialog._scripting_checkbox.isChecked()
    assert dialog._interpreter_edit.text() == "/usr/bin/python3"
    assert dialog._command_allowlist_edit.toPlainText() == "git status"
    assert dialog._script_timeout_spin.value() == 180
    assert dialog._templates_dir_edit.text() == "/data/templates"
    assert dialog._saved_scripts_dir_edit.text() == "/data/scripts"


def test_workspace_form_scripting_folders_round_trip_into_result_config(qapp, aida_home: Path):
    """templates_dir/saved_scripts_dir were the last two WorkspaceConfig
    fields with no GUI control at all — CLI or hand-edited workspaces.yaml
    only — which mattered because templates_dir is the field that teaches
    the model a workspace's house conventions for generated scripts."""
    settings = _settings_with_a_profile(aida_home)
    dialog = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    dialog._name_edit.setText("usaxs-plans")
    dialog._templates_dir_edit.setText("  /repo/templates  ")
    dialog._saved_scripts_dir_edit.setText("/repo/users/jan/scripts")

    config = dialog.result_config()

    assert config.templates_dir == "/repo/templates"
    assert config.saved_scripts_dir == "/repo/users/jan/scripts"


def test_workspace_form_blank_scripting_folders_become_none(qapp, aida_home: Path):
    """Empty means "unset", not an empty string — saved_scripts_dir=None is
    what makes it fall back to <target_folder>/saved_scripts."""
    settings = _settings_with_a_profile(aida_home)
    workspace = WorkspaceConfig(
        name="pyirena", templates_dir="/data/templates", saved_scripts_dir="/data/scripts"
    )
    dialog = WorkspaceFormDialog(
        settings=settings, skills_dir=aida_home / "skills", workspace=workspace
    )
    dialog._templates_dir_edit.setText("")
    dialog._saved_scripts_dir_edit.setText("   ")

    config = dialog.result_config()

    assert config.templates_dir is None
    assert config.saved_scripts_dir is None


def test_workspace_form_defaults_when_adding(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    dialog = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    assert dialog._profile_combo.currentText() == "(none)"
    assert dialog._mcp_group_combo.currentText() == "none"
    assert dialog._safety_combo.currentData() == "confirm"
    assert dialog._scripting_checkbox.isChecked()
    assert dialog._script_timeout_spin.value() == 30


def test_workspace_form_script_timeout_round_trips_into_result_config(qapp, aida_home: Path):
    """B5: the GUI's Script/command timeout field is the last thing this
    dialog reconstructs into a WorkspaceConfig — before this, the field
    didn't exist at all, so an edited timeout would have silently been
    lost (result_config() rebuilds a fresh WorkspaceConfig from just the
    form widgets, same footgun that already applies to templates_dir/
    saved_scripts_dir, which this dialog still doesn't expose)."""
    settings = _settings_with_a_profile(aida_home)
    dialog = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    dialog._name_edit.setText("ws")
    dialog._script_timeout_spin.setValue(600)

    config = dialog.result_config()
    assert config.script_timeout_seconds == 600.0


def test_workspace_form_result_config_reflects_edited_fields(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    dialog = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    dialog._name_edit.setText("pyirena")
    dialog._profile_combo.setCurrentText("mock-profile")
    dialog._source_folders_edit.set_paths(["/data/one", "/data/two"])
    dialog._target_folder_edit.setText("/data/out")
    dialog._command_allowlist_edit.setPlainText("git status\ngit log *")

    config = dialog.result_config()
    assert config.name == "pyirena"
    assert config.profile == "mock-profile"
    assert config.source_folders == ["/data/one", "/data/two"]
    assert config.target_folder == "/data/out"
    assert config.command_allowlist == ["git status", "git log *"]


def test_workspace_form_cleans_up_pasted_folder_paths(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    dialog = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    dialog._name_edit.setText("notes")
    dialog._source_folders_edit.set_paths(['"/data/My Notes"', "file:///data/USAXS%20runs"])
    dialog._target_folder_edit.setText("  '/data/My Output'  ")

    config = dialog.result_config()
    assert config.source_folders == ["/data/My Notes", "/data/USAXS runs"]
    assert config.target_folder == "/data/My Output"


def test_workspace_form_none_profile_selection_maps_to_none(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    dialog = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    dialog._name_edit.setText("ws")
    assert dialog._profile_combo.currentText() == "(none)"
    assert dialog.result_config().profile is None


def test_workspace_form_lists_configured_skills_and_knowledge_bases(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    settings.knowledge.knowledge_bases["papers"] = KnowledgeBaseConfig(name="papers")
    skills_dir = aida_home / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    (skills_dir / "saxs-basics.md").write_text("SAXS basics.", encoding="utf-8")

    dialog = WorkspaceFormDialog(settings=settings, skills_dir=skills_dir)

    skill_names = [dialog._skills_list.item(i).text() for i in range(dialog._skills_list.count())]
    assert "saxs-basics" in skill_names
    kb_names = [dialog._kb_list.item(i).text() for i in range(dialog._kb_list.count())]
    assert "papers" in kb_names


def test_workspace_form_checked_skills_and_kbs_round_trip(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    settings.knowledge.knowledge_bases["papers"] = KnowledgeBaseConfig(name="papers")
    skills_dir = aida_home / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    (skills_dir / "saxs-basics.md").write_text("SAXS basics.", encoding="utf-8")

    workspace = WorkspaceConfig(name="pyirena", skills=["saxs-basics"], knowledge_bases=["papers"])
    dialog = WorkspaceFormDialog(settings=settings, skills_dir=skills_dir, workspace=workspace)

    config = dialog.result_config()
    assert config.skills == ["saxs-basics"]
    assert config.knowledge_bases == ["papers"]


def test_workspace_form_shows_mcp_groups_from_settings(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    settings.mcp = McpConfig(
        servers={
            "pyirena-mcp": McpServerConfig(
                name="pyirena-mcp", command="/opt/x", groups=["analysis"]
            )
        }
    )
    dialog = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    group_names = [
        dialog._mcp_group_combo.itemText(i) for i in range(dialog._mcp_group_combo.count())
    ]
    assert "analysis" in group_names


def test_workspace_form_rejects_a_blank_name(qapp, aida_home: Path, monkeypatch):
    settings = _settings_with_a_profile(aida_home)
    dialog = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(True))
    dialog._on_accept()
    assert warned == [True]


def test_workspace_form_warns_when_relaxed_mode_is_newly_enabled(
    qapp, aida_home: Path, monkeypatch
):
    settings = _settings_with_a_profile(aida_home)
    dialog = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    dialog._name_edit.setText("ws")
    dialog._safety_combo.setCurrentIndex(dialog._safety_combo.findData("relaxed"))

    warned = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *a, **k: (warned.append(True), QMessageBox.StandardButton.Cancel)[1],
    )
    dialog._on_accept()

    assert warned == [True]
    assert dialog.result() != QDialog.DialogCode.Accepted  # Cancel on the warning blocks the save


def test_workspace_form_does_not_warn_when_already_relaxed(qapp, aida_home: Path, monkeypatch):
    settings = _settings_with_a_profile(aida_home)
    workspace = WorkspaceConfig(name="ws", safety="relaxed")
    dialog = WorkspaceFormDialog(
        settings=settings, skills_dir=aida_home / "skills", workspace=workspace
    )

    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(True))
    dialog._on_accept()

    assert warned == []
    assert dialog.result() == QDialog.DialogCode.Accepted


# --- WorkspaceManagementDialog: config CRUD ----------------------------------


def test_dialog_lists_configured_workspaces(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["pyirena"] = WorkspaceConfig(name="pyirena")
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")
    assert dialog._workspace_list.count() == 1
    assert dialog._workspace_list.item(0).text() == "pyirena"


def test_dialog_with_no_workspaces_is_empty(qapp, aida_home: Path):
    dialog = WorkspaceManagementDialog(load_settings(), aida_home / "skills")
    assert dialog._workspace_list.count() == 0
    assert "no workspace selected" in dialog._details_label.text()


def test_add_workspace_persists_to_settings_and_disk(qapp, aida_home: Path, monkeypatch):
    settings = _settings_with_a_profile(aida_home)
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")

    form = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    form._name_edit.setText("pyirena")
    form._profile_combo.setCurrentText("mock-profile")
    form._target_folder_edit.setText("/data/out")
    monkeypatch.setattr(
        "aida.ui.qt.workspace_management_dialog.WorkspaceFormDialog", lambda **kw: form
    )
    monkeypatch.setattr(form.__class__, "exec", lambda self: QDialog.DialogCode.Accepted)

    dialog._on_add()

    assert "pyirena" in settings.workspaces.workspaces
    reloaded = load_workspaces_config(aida_home)
    assert "pyirena" in reloaded.workspaces
    assert reloaded.workspaces["pyirena"].target_folder == "/data/out"


def test_add_workspace_rejects_a_duplicate_name(qapp, aida_home: Path, monkeypatch):
    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["pyirena"] = WorkspaceConfig(name="pyirena")
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")

    form = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    form._name_edit.setText("pyirena")
    monkeypatch.setattr(
        "aida.ui.qt.workspace_management_dialog.WorkspaceFormDialog", lambda **kw: form
    )
    monkeypatch.setattr(form.__class__, "exec", lambda self: QDialog.DialogCode.Accepted)
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(True))

    dialog._on_add()

    assert warned == [True]
    assert len(settings.workspaces.workspaces) == 1


def test_remove_workspace_deletes_it(qapp, aida_home: Path, monkeypatch):
    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["pyirena"] = WorkspaceConfig(name="pyirena")
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")
    dialog._workspace_list.setCurrentRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)

    dialog._on_remove()

    assert "pyirena" not in settings.workspaces.workspaces
    assert dialog._workspace_list.count() == 0


def test_remove_workspace_cancelled_keeps_it(qapp, aida_home: Path, monkeypatch):
    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["pyirena"] = WorkspaceConfig(name="pyirena")
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")
    dialog._workspace_list.setCurrentRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)

    dialog._on_remove()

    assert "pyirena" in settings.workspaces.workspaces


def test_detail_panel_shows_validation_warnings(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["pyirena"] = WorkspaceConfig(
        name="pyirena", source_folders=["/no/such/folder"]
    )
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")
    dialog._workspace_list.setCurrentRow(0)
    assert "source folder not currently reachable" in dialog._details_label.text()


def test_editing_a_workspace_keeps_fields_the_form_does_not_show(
    qapp, aida_home: Path, monkeypatch
):
    """Bug report: "I can add Quick tasks into workspace, but these seem to
    disappear." The form rebuilt the whole WorkspaceConfig from its own
    widgets, so pressing OK in the Workspaces… dialog reset every field it
    doesn't display — quick_tasks above all, which are edited in the main
    window's panel and never here.

    templates_dir/saved_scripts_dir have widgets of their own now, so they
    are asserted here as a plain unchanged round-trip rather than as a
    carry-over; quick_tasks is still the carry-over this guards."""
    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["pyirena"] = WorkspaceConfig(
        name="pyirena",
        target_folder="/data/out",
        quick_tasks=[QuickTask(name="Reduce data", text="Reduce today's USAXS runs.")],
        templates_dir="/data/templates",
        saved_scripts_dir="/data/scripts",
    )
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")
    dialog._workspace_list.setCurrentRow(0)

    form = WorkspaceFormDialog(
        settings=settings,
        skills_dir=aida_home / "skills",
        workspace=settings.workspaces.workspaces["pyirena"],
    )
    form._target_folder_edit.setText("/data/elsewhere")  # the edit the user actually made
    monkeypatch.setattr(
        "aida.ui.qt.workspace_management_dialog.WorkspaceFormDialog", lambda **kw: form
    )
    monkeypatch.setattr(form.__class__, "exec", lambda self: QDialog.DialogCode.Accepted)

    dialog._on_edit()

    saved = load_workspaces_config(aida_home).workspaces["pyirena"]
    assert saved.target_folder == "/data/elsewhere"
    assert [t.name for t in saved.quick_tasks] == ["Reduce data"]
    assert saved.templates_dir == "/data/templates"
    assert saved.saved_scripts_dir == "/data/scripts"


def test_adding_a_workspace_starts_with_no_quick_tasks(qapp, aida_home: Path, monkeypatch):
    """The carry-over must not leak across dialogs — a brand-new workspace
    has nothing to carry over from."""
    settings = _settings_with_a_profile(aida_home)
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")

    form = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    form._name_edit.setText("fresh")
    monkeypatch.setattr(
        "aida.ui.qt.workspace_management_dialog.WorkspaceFormDialog", lambda **kw: form
    )
    monkeypatch.setattr(form.__class__, "exec", lambda self: QDialog.DialogCode.Accepted)

    dialog._on_add()

    assert load_workspaces_config(aida_home).workspaces["fresh"].quick_tasks == []


def test_workspace_details_list_the_quick_tasks(qapp, aida_home: Path):
    """So "are my quick tasks actually stored?" is answerable from the GUI."""
    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["pyirena"] = WorkspaceConfig(
        name="pyirena",
        quick_tasks=[QuickTask(name="Reduce data", text="Reduce today's USAXS runs.")],
    )
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")
    dialog._workspace_list.setCurrentRow(0)

    assert "quick_tasks: Reduce data" in dialog._details_label.text()


def test_workspace_details_show_the_scripting_folders(qapp, aida_home: Path):
    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["plans"] = WorkspaceConfig(
        name="plans", templates_dir="/repo/templates"
    )
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")
    dialog._workspace_list.setCurrentRow(0)

    text = dialog._details_label.text()
    assert "templates_dir: /repo/templates" in text
    # Unset reads as its effective behaviour, not a bare "(none)".
    assert "saved_scripts_dir: (default: <target_folder>/saved_scripts)" in text


def _edit_in_dialog(dialog, settings, aida_home: Path, name: str, monkeypatch, edit) -> None:
    """Edit workspace ``name`` through the dialog's Edit… form; ``edit``
    changes the form's widgets."""
    form = WorkspaceFormDialog(
        settings=settings,
        skills_dir=aida_home / "skills",
        workspace=settings.workspaces.workspaces[name],
    )
    edit(form)
    monkeypatch.setattr(
        "aida.ui.qt.workspace_management_dialog.WorkspaceFormDialog", lambda **kw: form
    )
    monkeypatch.setattr(form.__class__, "exec", lambda self: QDialog.DialogCode.Accepted)
    for row in range(dialog._workspace_list.count()):
        if dialog._workspace_list.item(row).text() == name:
            dialog._workspace_list.setCurrentRow(row)
    dialog._on_edit()


def test_editing_one_workspace_keeps_what_another_window_saved(qapp, aida_home: Path, monkeypatch):
    """Window B sets w2 to confirm and adds notes, and changes the notes of
    w1, while window A's Workspaces… dialog is open; A then edits w1's
    target folder. Every one of B's changes is still saved."""
    from aida.config.settings import update_workspace_config

    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["w1"] = WorkspaceConfig(name="w1", target_folder="/a")
    settings.workspaces.workspaces["w2"] = WorkspaceConfig(name="w2", safety="relaxed")
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")

    update_workspace_config("w2", {"safety": "confirm", "notes": "check the beam"})
    update_workspace_config("w1", {"notes": "from window B"})

    _edit_in_dialog(
        dialog,
        settings,
        aida_home,
        "w1",
        monkeypatch,
        lambda form: form._target_folder_edit.setText("/b"),
    )

    saved = load_workspaces_config(aida_home).workspaces
    assert saved["w1"].target_folder == "/b"
    assert saved["w1"].notes == "from window B"
    assert saved["w2"].safety == "confirm"
    assert saved["w2"].notes == "check the beam"
    # The dialog now shows what is saved, including B's changes.
    assert settings.workspaces.workspaces["w2"].safety == "confirm"


def test_workspaces_dialog_starts_from_the_saved_file(qapp, aida_home: Path, monkeypatch):
    """A workspace changed by another window before the dialog opened is
    shown, and edited, as saved — not as this window loaded it."""
    from aida.config.settings import update_workspace_config

    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["w1"] = WorkspaceConfig(name="w1", safety="relaxed")
    save_settings(settings)
    update_workspace_config("w1", {"safety": "confirm"})  # window B
    update_workspace_config(
        "w3", if_missing=WorkspaceConfig(name="w3")
    )  # window B adds a workspace

    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")

    names = [dialog._workspace_list.item(i).text() for i in range(dialog._workspace_list.count())]
    assert names == ["w1", "w3"]
    assert settings.workspaces.workspaces["w1"].safety == "confirm"


def test_removing_a_workspace_keeps_one_another_window_added(qapp, aida_home: Path, monkeypatch):
    from aida.config.settings import update_workspace_config

    settings = _settings_with_a_profile(aida_home)
    settings.workspaces.workspaces["w1"] = WorkspaceConfig(name="w1")
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")
    update_workspace_config("w2", if_missing=WorkspaceConfig(name="w2"))  # window B

    dialog._workspace_list.setCurrentRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog._on_remove()

    assert set(load_workspaces_config(aida_home).workspaces) == {"w2"}


def test_adding_a_workspace_another_window_added_meanwhile_is_refused(
    qapp, aida_home: Path, monkeypatch
):
    from aida.config.settings import update_workspace_config

    settings = _settings_with_a_profile(aida_home)
    save_settings(settings)
    dialog = WorkspaceManagementDialog(settings, aida_home / "skills")
    update_workspace_config(
        "w1", if_missing=WorkspaceConfig(name="w1", notes="window B's")
    )  # window B

    form = WorkspaceFormDialog(settings=settings, skills_dir=aida_home / "skills")
    form._name_edit.setText("w1")
    monkeypatch.setattr(
        "aida.ui.qt.workspace_management_dialog.WorkspaceFormDialog", lambda **kw: form
    )
    monkeypatch.setattr(form.__class__, "exec", lambda self: QDialog.DialogCode.Accepted)
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a[1]))
    dialog._on_add()

    assert warnings == ["Already Exists"]
    assert load_workspaces_config(aida_home).workspaces["w1"].notes == "window B's"


def test_workspace_form_asks_before_saving_a_broad_typed_pattern(
    qapp, aida_home: Path, monkeypatch
):
    settings = _settings_with_a_profile(aida_home)
    workspace = WorkspaceConfig(name="w", command_allowlist=["python *"])
    dialog = WorkspaceFormDialog(
        settings=settings, skills_dir=aida_home / "skills", workspace=workspace
    )
    asked: list[str] = []
    answer = {"value": QMessageBox.StandardButton.No}

    def fake_exec(box):
        asked.append(box.text())
        return answer["value"]

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    # A pattern saved before is not asked about again; a new broad one is.
    dialog._command_allowlist_edit.setPlainText("python *\ncurl *\ngit log *")
    dialog._on_accept()
    assert len(asked) == 1 and "'curl *'" in asked[0] and "python" not in asked[0]
    assert dialog.result() != QDialog.DialogCode.Accepted

    answer["value"] = QMessageBox.StandardButton.Yes
    dialog._on_accept()
    assert dialog.result() == QDialog.DialogCode.Accepted
