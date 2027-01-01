"""``WorkspaceManagementDialog`` (U1, planning/completed/improvement_plan_2026-08.md
§3): add/edit/remove named workspaces (``workspaces.yaml``) entirely from
the GUI — previously the one config object with no GUI editor at all (every
other one — MCP servers, knowledge bases, and now providers/embeddings via
U2 — already had one), so a new user had to hand-write YAML or use
``aida workspace new`` from a terminal before AIDA's flagship "workspace ->
source/target folders -> tools" flow meant anything to them.

Structural precedent: mirrors ``aida.ui.qt.mcp_management_dialog`` (list
left; Add/Edit/Remove; form dialog; persisted the moment it happens, no
deferred "Save" step). An edit writes only the fields the form changed, over
workspaces.yaml as saved now (``update_workspace_config``), and Remove
deletes one entry the same way, so what another AIDA window saved for any
workspace is kept. The
folder-list fields (``source_folders``/``command_allowlist``) use the same
one-per-line ``QPlainTextEdit`` convention ``ServerFormDialog``/
``KnowledgeBaseFormDialog`` already use, rather than reusing
``aida.ui.qt.selectors.FolderDisplay`` — that widget is tightly coupled to
the *active chat session's* in-memory workspace state (its own
"Save to Workspace" step, `Remove`/`Change` buttons that mutate live
session folders), not a generic reusable list editor for arbitrary
``WorkspaceConfig`` objects being created or edited outside any session at
all; see ``knowledge_management_dialog``'s module docstring for the same
reasoning applied there first.

No live ``ChatBridge`` actions here (unlike MCP servers/knowledge bases, a
workspace has nothing to start/stop/rebuild) — switching *to* a saved
workspace remains the toolbar's ``WorkspaceSelector``'s job.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path

from aida.config.paths import normalize_pasted_path, workspaces_config_path
from aida.config.settings import (
    ConfigFileError,
    Settings,
    WorkspacesConfig,
    delete_workspace_config,
    load_workspaces_config,
    reload_for_editing,
    update_workspace_config,
)
from aida.core.context import list_skills
from aida.core.proc_lock import ConfigLockTimeoutError
from aida.mcp.groups import known_group_names
from aida.ui.qt._qt import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    Qt,
    QVBoxLayout,
    QWidget,
)
from aida.ui.qt.forms import (
    confirm_broad_patterns,
    fill_safety_mode_combo,
    form_layout,
    safety_mode_of,
)
from aida.ui.qt.path_list import PathListEdit
from aida.ui.qt.python_field import PythonInterpreterField
from aida.ui.qt.read_only_commands_dialog import add_read_only_commands_to
from aida.ui.qt.rich_text import plain_text_html
from aida.ui.qt.window_state import remember_dialog_size
from aida.workspace.safety import relaxed_mode_warning_if_newly_enabled
from aida.workspace.workspaces import (
    WorkspaceConfig,
    WorkspaceValidation,
    validate_workspace,
)

NO_MCP_GROUP_LABEL = "none"


# --- Add/Edit workspace sub-dialog -------------------------------------------


class WorkspaceFormDialog(QDialog):
    """Add (``workspace=None``) or edit (``workspace`` given) one
    ``WorkspaceConfig``."""

    def __init__(
        self,
        *,
        settings: Settings,
        skills_dir: Path,
        workspace: WorkspaceConfig | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._is_edit = workspace is not None
        # Kept so result_config() can carry forward the fields this form
        # does not show — see its docstring.
        self._original = workspace
        self._previous_safety = workspace.safety if workspace else None
        self.setWindowTitle("Edit Workspace" if self._is_edit else "Add Workspace")
        remember_dialog_size(self, 760, 720)

        layout = QVBoxLayout(self)

        # The form outgrew a fixed-height dialog: seventeen rows, several of
        # them multi-line editors. Scrolling the *form* rather than the whole
        # dialog keeps OK/Cancel permanently visible at the bottom — on a
        # laptop the alternative is a dialog taller than the screen whose
        # buttons cannot be reached.
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        # Vertically only. Left on, the form's own width hint (a label column
        # plus a field plus a Browse… button) exceeds the viewport and the
        # browse buttons scroll off the right edge instead of the fields
        # simply narrowing to fit.
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        form = form_layout(content)

        self._name_edit = QLineEdit(workspace.name if workspace else "", self)
        self._name_edit.setReadOnly(self._is_edit)  # name is the identity; not renameable in-place
        form.addRow("Name:", self._name_edit)

        self._profile_combo = QComboBox(self)
        self._profile_combo.addItem("(none)")
        self._profile_combo.addItems(sorted(settings.providers.profiles, key=str.casefold))
        if workspace and workspace.profile:
            index = self._profile_combo.findText(workspace.profile)
            if index >= 0:
                self._profile_combo.setCurrentIndex(index)
        form.addRow("Profile:", self._profile_combo)

        self._source_folders_edit = PathListEdit(
            list(workspace.source_folders) if workspace else [], parent=self
        )
        self._source_folders_edit.setToolTip("Folders the agent may read from.")
        form.addRow("Source folders:", self._source_folders_edit)

        target_row = QHBoxLayout()
        self._target_folder_edit = QLineEdit(workspace.target_folder if workspace else "", self)
        target_row.addWidget(self._target_folder_edit, stretch=1)
        target_browse = QPushButton("Browse…", self)
        target_browse.clicked.connect(self._on_browse_target)
        target_row.addWidget(target_browse)
        form.addRow("Target folder:", target_row)

        self._sidecar_edit = QLineEdit(
            workspace.sidecar_folder_name if workspace else "figures", self
        )
        form.addRow("Sidecar folder name:", self._sidecar_edit)

        self._mcp_group_combo = QComboBox(self)
        self._mcp_group_combo.addItem(NO_MCP_GROUP_LABEL)
        self._mcp_group_combo.addItems(
            [g for g in known_group_names(settings.mcp) if g != NO_MCP_GROUP_LABEL]
        )
        current_group = workspace.mcp_group if workspace else NO_MCP_GROUP_LABEL
        index = self._mcp_group_combo.findText(current_group)
        if index >= 0:
            self._mcp_group_combo.setCurrentIndex(index)
        else:
            self._mcp_group_combo.addItem(current_group)
            self._mcp_group_combo.setCurrentText(current_group)
        form.addRow("MCP group:", self._mcp_group_combo)

        self._skills_list = QListWidget(self)
        self._skills_list.setMaximumHeight(100)
        for info in list_skills(skills_dir):
            item = QListWidgetItem(info.name, self._skills_list)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked
                if workspace and info.name in workspace.skills
                else Qt.CheckState.Unchecked
            )
        form.addRow("Skills:", self._skills_list)

        self._kb_list = QListWidget(self)
        self._kb_list.setMaximumHeight(100)
        for name in sorted(settings.knowledge.knowledge_bases, key=str.casefold):
            item = QListWidgetItem(name, self._kb_list)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked
                if workspace and name in workspace.knowledge_bases
                else Qt.CheckState.Unchecked
            )
        form.addRow("Knowledge bases:", self._kb_list)

        self._safety_combo = QComboBox(self)
        fill_safety_mode_combo(self._safety_combo, workspace.safety if workspace else "confirm")
        form.addRow("Safety mode:", self._safety_combo)

        system_prompt_row = QVBoxLayout()
        self._system_prompt_edit = QPlainTextEdit(
            workspace.system_prompt if workspace else "", self
        )
        self._system_prompt_edit.setPlaceholderText(
            "Literal prompt text, or a path to a .md/.txt file (e.g. prompts/pyirena.md)"
        )
        self._system_prompt_edit.setMaximumHeight(80)
        system_prompt_row.addWidget(self._system_prompt_edit)
        load_file_button = QPushButton("Use a File Reference…", self)
        load_file_button.clicked.connect(self._on_pick_system_prompt_file)
        system_prompt_row.addWidget(load_file_button)
        form.addRow("System prompt:", system_prompt_row)

        # Everything that governs running code is boxed together rather than
        # scattered through the flat form: these six settings are only
        # meaningful in relation to each other (an interpreter and a
        # templates folder are inert if the checkbox above them is off), and
        # a workspace that never runs anything can now skip the whole block
        # at a glance.
        scripting_group = QGroupBox("Scripting", content)
        scripting_form = form_layout(scripting_group)

        self._scripting_checkbox = QCheckBox(
            "Allow running scripts/commands in this workspace", scripting_group
        )
        self._scripting_checkbox.setChecked(workspace.scripting_enabled if workspace else True)
        scripting_form.addRow("Enabled:", self._scripting_checkbox)

        self._python_field = PythonInterpreterField(
            (workspace.python_interpreter or "") if workspace else "",
            scripting_group,
            placeholder="(default: the interpreter AIDA itself runs under)",
        )
        self._interpreter_edit = self._python_field.edit
        scripting_form.addRow("Python interpreter:", self._python_field)

        self._command_allowlist_edit = QPlainTextEdit(
            "\n".join(workspace.command_allowlist) if workspace else "", scripting_group
        )
        self._command_allowlist_edit.setPlaceholderText(
            "One allowed command pattern per line, e.g. git status"
        )
        self._command_allowlist_edit.setMaximumHeight(80)
        scripting_form.addRow("Command allowlist:", self._command_allowlist_edit)
        self._read_only_commands_button = QPushButton("Add Read-Only Commands…", scripting_group)
        self._read_only_commands_button.clicked.connect(
            lambda: add_read_only_commands_to(self._command_allowlist_edit, self)
        )
        scripting_form.addRow("", self._read_only_commands_button)

        # B5: previously hardcoded to 30s with no per-workspace override —
        # a workspace whose scripts legitimately run long (a multi-minute
        # reduction/fit) had no way to raise it short of hand-editing
        # workspaces.yaml.
        self._script_timeout_spin = QSpinBox(scripting_group)
        self._script_timeout_spin.setRange(1, 3600)
        self._script_timeout_spin.setSuffix(" s")
        self._script_timeout_spin.setValue(
            int(workspace.script_timeout_seconds) if workspace else 30
        )
        scripting_form.addRow("Script/command timeout:", self._script_timeout_spin)

        templates_row = QHBoxLayout()
        self._templates_dir_edit = QLineEdit(
            workspace.templates_dir if workspace else "", scripting_group
        )
        self._templates_dir_edit.setPlaceholderText("(none)")
        self._templates_dir_edit.setToolTip(
            "A flat folder of .py files whose docstrings are shown to the model as this "
            "workspace's house conventions for generated scripts. The source is not sent — "
            "only each file's name and module docstring."
        )
        templates_row.addWidget(self._templates_dir_edit, stretch=1)
        templates_browse = QPushButton("Browse…", scripting_group)
        templates_browse.clicked.connect(self._on_browse_templates_dir)
        templates_row.addWidget(templates_browse)
        scripting_form.addRow("Templates folder:", templates_row)

        saved_scripts_row = QHBoxLayout()
        self._saved_scripts_dir_edit = QLineEdit(
            workspace.saved_scripts_dir if workspace else "", scripting_group
        )
        self._saved_scripts_dir_edit.setPlaceholderText("(default: <target folder>/saved_scripts)")
        self._saved_scripts_dir_edit.setToolTip(
            "Where the Code Editor's Save/Save As write scripts."
        )
        saved_scripts_row.addWidget(self._saved_scripts_dir_edit, stretch=1)
        saved_scripts_browse = QPushButton("Browse…", scripting_group)
        saved_scripts_browse.clicked.connect(self._on_browse_saved_scripts_dir)
        saved_scripts_row.addWidget(saved_scripts_browse)
        scripting_form.addRow("Saved scripts folder:", saved_scripts_row)

        form.addRow(scripting_group)

        scroll.setWidget(content)
        layout.addWidget(scroll, stretch=1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_browse_target(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Target Folder", self._target_folder_edit.text()
        )
        if folder:
            self._target_folder_edit.setText(folder)

    def _on_browse_templates_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Code Templates Folder", self._templates_dir_edit.text()
        )
        if folder:
            self._templates_dir_edit.setText(folder)

    def _on_browse_saved_scripts_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Saved Scripts Folder", self._saved_scripts_dir_edit.text()
        )
        if folder:
            self._saved_scripts_dir_edit.setText(folder)

    def _on_pick_system_prompt_file(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "System Prompt File", "", "Text/Markdown (*.md *.txt);;All files (*)"
        )
        if path:
            self._system_prompt_edit.setPlainText(path)

    def _checked_items(self, widget: QListWidget) -> list[str]:
        return [
            widget.item(row).text()
            for row in range(widget.count())
            if widget.item(row).checkState() == Qt.CheckState.Checked
        ]

    def _on_accept(self) -> None:
        if not self._name_edit.text().strip():
            QMessageBox.warning(self, "Name Required", "A workspace needs a name.")
            return
        new_safety = safety_mode_of(self._safety_combo)
        warning = relaxed_mode_warning_if_newly_enabled(self._previous_safety, new_safety)
        if warning:
            answer = QMessageBox.warning(
                self,
                "Relaxed Mode",
                plain_text_html(warning),
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Ok:
                return
        original = self._original.command_allowlist if self._original else []
        if not confirm_broad_patterns(self, self._command_allowlist(), original):
            return
        self.accept()

    def _command_allowlist(self) -> list[str]:
        return [
            line.strip()
            for line in self._command_allowlist_edit.toPlainText().splitlines()
            if line.strip()
        ]

    def result_config(self) -> WorkspaceConfig:
        """The edited workspace.

        Bug report: "I can add Quick tasks into workspace, but these seem to
        disappear." Root cause was here — this built a *fresh*
        ``WorkspaceConfig`` from the form's own widgets, so every field the
        form doesn't show reverted to its dataclass default the moment the
        user pressed OK in the Workspaces… dialog. ``quick_tasks`` (edited
        in the main window's own panel, never in this form) was silently
        emptied; ``templates_dir`` and ``saved_scripts_dir`` were reset to
        ``None`` the same way — those two now have widgets of their own in
        the Scripting group, so only ``quick_tasks`` and ``notes``, both
        edited in panels elsewhere, are still carried across.

        Carrying them over from ``self._original`` is deliberately explicit
        rather than a ``replace()`` over the whole dataclass: a new field
        added to ``WorkspaceConfig`` that this form *should* edit will show
        up as a missing widget here, not as a value that quietly survives
        editing.
        """
        original = self._original
        profile = self._profile_combo.currentText()
        mcp_group = self._mcp_group_combo.currentText()
        return WorkspaceConfig(
            name=self._name_edit.text().strip(),
            profile=None if profile == "(none)" else profile,
            source_folders=[
                normalize_pasted_path(path) for path in self._source_folders_edit.paths()
            ],
            target_folder=normalize_pasted_path(self._target_folder_edit.text()) or None,
            sidecar_folder_name=self._sidecar_edit.text().strip() or "figures",
            mcp_group=mcp_group or NO_MCP_GROUP_LABEL,
            skills=self._checked_items(self._skills_list),
            system_prompt=self._system_prompt_edit.toPlainText().strip() or None,
            safety=safety_mode_of(self._safety_combo),
            knowledge_bases=self._checked_items(self._kb_list),
            command_allowlist=self._command_allowlist(),
            python_interpreter=normalize_pasted_path(self._interpreter_edit.text()) or None,
            scripting_enabled=self._scripting_checkbox.isChecked(),
            script_timeout_seconds=float(self._script_timeout_spin.value()),
            templates_dir=normalize_pasted_path(self._templates_dir_edit.text()) or None,
            saved_scripts_dir=normalize_pasted_path(self._saved_scripts_dir_edit.text()) or None,
            # Not editable in this form — preserved, not reset:
            quick_tasks=list(original.quick_tasks) if original else [],
            notes=original.notes if original else "",
        )


def _workspace_detail_lines(
    workspace: WorkspaceConfig, validation: WorkspaceValidation
) -> list[str]:
    lines = [
        f"name: {workspace.name}",
        f"profile: {workspace.profile or '(none)'}",
        f"source_folders: {', '.join(workspace.source_folders) or '(none)'}",
        f"target_folder: {workspace.target_folder or '(none)'}",
        f"sidecar_folder_name: {workspace.sidecar_folder_name}",
        f"mcp_group: {workspace.mcp_group}",
        f"skills: {', '.join(workspace.skills) or '(none)'}",
        f"knowledge_bases: {', '.join(workspace.knowledge_bases) or '(none)'}",
        f"safety: {workspace.safety}",
        f"scripting_enabled: {workspace.scripting_enabled}",
        f"python_interpreter: {workspace.python_interpreter or '(default)'}",
        f"command_allowlist: {', '.join(workspace.command_allowlist) or '(none)'}",
        f"script_timeout_seconds: {workspace.script_timeout_seconds:g}",
        f"templates_dir: {workspace.templates_dir or '(none)'}",
        (
            "saved_scripts_dir: "
            f"{workspace.saved_scripts_dir or '(default: <target_folder>/saved_scripts)'}"
        ),
        f"quick_tasks: {', '.join(t.name for t in workspace.quick_tasks) or '(none)'}",
        f"notes: {'(set)' if workspace.notes.strip() else '(none)'}",
        f"system_prompt: {'(set)' if workspace.system_prompt else '(none)'}",
    ]
    if validation.warnings:
        lines.append("")
        lines.append("warnings:")
        lines.extend(f"- {w}" for w in validation.warnings)
    return lines


# --- Main dialog ---------------------------------------------------------


class WorkspaceManagementDialog(QDialog):
    def __init__(self, settings: Settings, skills_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Workspaces")
        remember_dialog_size(self, 820, 540)
        self._settings = settings
        self._skills_dir = skills_dir
        # Starts from workspaces.yaml as saved now, not this window's copy.
        self._settings.workspaces, _mtime = reload_for_editing(
            workspaces_config_path(), load_workspaces_config, settings.workspaces
        )

        outer = QHBoxLayout(self)

        left = QVBoxLayout()
        self._workspace_list = QListWidget(self)
        self._workspace_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._workspace_list.currentItemChanged.connect(lambda *_: self._refresh_detail())
        left.addWidget(self._workspace_list)

        buttons_col = QVBoxLayout()
        for label, handler in [
            ("Add…", self._on_add),
            ("Edit…", self._on_edit),
            ("Remove…", self._on_remove),
        ]:
            button = QPushButton(label, self)
            button.clicked.connect(handler)
            buttons_col.addWidget(button)
        buttons_col.addStretch(1)
        left.addLayout(buttons_col)
        outer.addLayout(left, stretch=1)

        details_box = QGroupBox("Details", self)
        details_layout = QVBoxLayout(details_box)
        self._details_label = QLabel(self)
        self._details_label.setWordWrap(True)
        self._details_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details_layout.addWidget(self._details_label)
        details_layout.addStretch(1)
        outer.addWidget(details_box, stretch=2)

        self._refresh_workspace_list()

    # --- rendering -----------------------------------------------------------

    def _configs(self) -> dict[str, WorkspaceConfig]:
        return self._settings.workspaces.workspaces

    def _selected_name(self) -> str | None:
        item = self._workspace_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _refresh_workspace_list(self) -> None:
        previous = self._selected_name()
        self._workspace_list.clear()
        for name in sorted(self._configs(), key=str.casefold):
            item = QListWidgetItem(name, self._workspace_list)
            item.setData(Qt.ItemDataRole.UserRole, name)
            if name == previous:
                self._workspace_list.setCurrentItem(item)
        if self._workspace_list.currentItem() is None and self._workspace_list.count():
            self._workspace_list.setCurrentRow(0)
        self._refresh_detail()

    def _refresh_detail(self) -> None:
        name = self._selected_name()
        workspace = self._configs().get(name) if name else None
        if workspace is None:
            self._details_label.setText("(no workspace selected)")
            return
        validation = validate_workspace(self._settings, workspace)
        self._details_label.setText("\n".join(_workspace_detail_lines(workspace, validation)))

    # --- add/edit/remove -------------------------------------------------

    def _on_add(self) -> None:
        dialog = WorkspaceFormDialog(
            settings=self._settings, skills_dir=self._skills_dir, parent=self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        config = dialog.result_config()
        saved_now, _mtime = reload_for_editing(
            workspaces_config_path(), load_workspaces_config, self._settings.workspaces
        )
        if config.name in self._configs() or config.name in saved_now.workspaces:
            QMessageBox.warning(
                self,
                "Already Exists",
                plain_text_html(f"A workspace named {config.name!r} already exists."),
            )
            return
        self._write(lambda: update_workspace_config(config.name, if_missing=config))

    def _on_edit(self) -> None:
        name = self._selected_name()
        workspace = self._configs().get(name) if name else None
        if workspace is None:
            return
        dialog = WorkspaceFormDialog(
            settings=self._settings, skills_dir=self._skills_dir, workspace=workspace, parent=self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dialog.result_config()
        changes = {
            f.name: getattr(updated, f.name)
            for f in dataclasses.fields(WorkspaceConfig)
            if f.name != "name" and getattr(updated, f.name) != getattr(workspace, f.name)
        }
        if not changes:
            return
        # A workspace another window removed meanwhile is saved again, whole.
        self._write(lambda: update_workspace_config(name, changes, if_missing=updated))

    def _on_remove(self) -> None:
        name = self._selected_name()
        if not name:
            return
        answer = QMessageBox.question(
            self,
            "Remove Workspace",
            plain_text_html(
                f"Remove workspace {name!r}? Its source/target folders and files are left untouched."
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._write(lambda: delete_workspace_config(name))

    def _write(self, save: Callable[[], WorkspacesConfig]) -> None:
        """Run one locked write of workspaces.yaml and show what it saved,
        which includes what other windows saved; a failed write is shown
        and changes nothing."""
        try:
            self._settings.workspaces = save()
        except (ConfigFileError, ConfigLockTimeoutError, OSError) as exc:
            QMessageBox.warning(self, "Could Not Save Workspaces", plain_text_html(str(exc)))
        self._refresh_workspace_list()


__all__ = ["WorkspaceFormDialog", "WorkspaceManagementDialog"]
