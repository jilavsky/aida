"""Toolbar switchers (PLAN.md Phase 5): workspace selector, profile
selector, source/target folder display, and the MCP quick panel.

Each widget here only knows about plain data (workspace/profile/server
names) and emits a signal when the user changes something — it never talks
to ``ChatBridge`` or ``aida.workspace``/``aida.config`` directly. That
wiring (switching mid-session starting a new conversation after
confirmation, actually persisting a "save to workspace" edit, etc.) belongs
to ``aida.ui.qt.main_window``, which is the one place that's allowed to
know about both the GUI and the session/config layers at once.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from aida.ui.qt._qt import (
    QCheckBox,
    QComboBox,
    QDesktopServices,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QGuiApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPalette,
    QPushButton,
    QSize,
    QSizePolicy,
    QStyle,
    Qt,
    QTimer,
    QToolButton,
    QUrl,
    QVBoxLayout,
    QWidget,
    Signal,
)
from aida.ui.qt.elided_label import ElidedLabel
from aida.ui.qt.folder_check import FolderReachability
from aida.ui.qt.path_list import native_path
from aida.ui.qt.rich_text import plain_text_html

NO_WORKSPACE_LABEL = "(no workspace)"

#: How many columns of server checkboxes ``McpQuickPanel`` lays out. Two
#: rather than more because the session column is only as wide as
#: ``FolderDisplay``'s buttons make it, and a real MCP server name
#: ("aievaluator", "pyirena-mcp", "axis-cam-mcp") needs most of half of
#: that; a third column would start eliding names.
MCP_PANEL_COLUMNS = 2

#: Text colour of an MCP server whose last start failed (the status-bar
#: scheduler warning uses the same red), and the lighter red used on a dark
#: palette, where the first has too little contrast to read.
FAILED_SERVER_COLOR = "#b00020"
FAILED_SERVER_COLOR_DARK = "#ff6b6b"


def failed_server_color(widget: QWidget) -> str:
    """The failed-server red that reads on ``widget``'s background."""
    dark = widget.palette().color(QPalette.ColorRole.Window).lightness() < 128
    return FAILED_SERVER_COLOR_DARK if dark else FAILED_SERVER_COLOR


def _menu_text(text: str) -> str:
    """``text`` as a menu or button label: a single ``&`` would otherwise
    mark a keyboard shortcut and disappear (``R&D`` showing as ``RD``)."""
    return text.replace("&", "&&")


class _ServerCheckBox(QCheckBox):
    """A server's checkbox whose name is shortened in the middle when the
    column is narrow, rather than widening the column; the full name is
    in the tooltip."""

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.full_name = name
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        # The whole name until the layout gives the box its width.
        self.setText(_menu_text(name))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self._indicator_width() + self.fontMetrics().horizontalAdvance("…") * 3, 0)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        hint = super().sizeHint()
        width = self._indicator_width() + self.fontMetrics().horizontalAdvance(self.full_name)
        return QSize(width + 4, hint.height())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._elide()

    def _indicator_width(self) -> int:
        style = self.style()
        return style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth, None, self) + (
            style.pixelMetric(QStyle.PixelMetric.PM_CheckBoxLabelSpacing, None, self)
        )

    def _elide(self) -> None:
        available = self.width() - self._indicator_width() - 4
        shown = self.fontMetrics().elidedText(
            self.full_name, Qt.TextElideMode.ElideMiddle, max(available, 1)
        )
        self.setText(_menu_text(shown))


class UserSelector(QWidget):
    """Who (or what) new conversations are labelled with.

    Editable on purpose: names are not registered anywhere — one exists
    because a conversation used it — so typing is how the first
    conversation for a new person or project is created.

    **Emits on commit, never per keystroke.** The obvious wiring,
    ``currentTextChanged``, fires on every character typed into an editable
    combo: typing "jan" would emit "j", "ja", "jan" and — because
    ``user_changed`` restarts the session — tear down and rebuild the
    session three times while the user was still typing the first letter of
    a name. Tests that call ``setCurrentText`` never see it, because that
    sets the whole string at once. So the signal comes from ``activated``
    (a real pick from the list) and ``editingFinished`` (Return, or focus
    leaving the box) instead, and a committed value equal to the last one
    is swallowed rather than restarting the session for nothing.
    """

    user_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("User:", self))
        self._combo = QComboBox(self)
        self._combo.setEditable(True)
        self._combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        # Without this the box sizes itself to its *widest item*, and the
        # widest item on a fresh install is the empty "no user" entry — so
        # it collapsed to about two characters and could not show, let
        # alone let you type, a name. The other selectors get away with it
        # because their items are always real names.
        self._combo.setMinimumContentsLength(18)
        self._combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        # An editable combo looks exactly like a read-only one, so without
        # this nothing tells you that typing is how a new name is made —
        # which is the only way to add one.
        self._combo.lineEdit().setPlaceholderText("(no user) — type a name to add")
        self._combo.setToolTip(
            "Labels new conversations, for filtering the list — a person on a shared "
            "machine, or a project. Type a new name and press Return to add one; "
            "File ▸ Manage Users… renames or clears existing ones.\n\n"
            "This is organization, not security: anyone can pick any name, and it "
            "does not restrict access to anything."
        )
        #: The last value actually committed, so a no-op commit (Return on
        #: an unchanged box, or focus simply passing through) is not
        #: mistaken for a switch.
        self._committed = ""
        self._combo.activated.connect(lambda _index: self._commit())
        self._combo.lineEdit().editingFinished.connect(self._commit)
        layout.addWidget(self._combo)

    def _commit(self) -> None:
        value = self._combo.currentText().strip()
        if value == self._committed:
            return
        self._committed = value
        self.user_changed.emit(value)

    def set_users(self, names: list[str], *, current: str | None = None) -> None:
        self._combo.blockSignals(True)
        self._combo.lineEdit().blockSignals(True)
        self._combo.clear()
        self._combo.addItem("")
        self._combo.addItems(names)
        self._combo.setCurrentText(current or "")
        self._combo.lineEdit().blockSignals(False)
        self._combo.blockSignals(False)
        # Repopulating is not a user action, so it must not look like one
        # on the next commit either.
        self._committed = (current or "").strip()

    def current_user(self) -> str:
        return self._combo.currentText().strip()


class WorkspaceSelector(QWidget):
    """A dropdown of configured workspace names, plus an explicit
    "(no workspace)" option — switching triggers ``workspace_changed`` with
    ``""`` for that option, a real name otherwise. Doesn't decide what
    switching *does* (that's a new conversation, after confirmation, per
    PLAN.md) — just reports the choice."""

    workspace_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("Workspace:", self))
        self._combo = QComboBox(self)
        self._combo.currentTextChanged.connect(self._on_changed)
        layout.addWidget(self._combo)

    def set_workspaces(self, names: list[str], *, current: str | None = None) -> None:
        self._combo.blockSignals(True)
        self._combo.clear()
        self._combo.addItem(NO_WORKSPACE_LABEL)
        self._combo.addItems(names)
        if current:
            index = self._combo.findText(current)
            if index >= 0:
                self._combo.setCurrentIndex(index)
        self._combo.blockSignals(False)

    def current_workspace(self) -> str:
        text = self._combo.currentText()
        return "" if text == NO_WORKSPACE_LABEL else text

    def _on_changed(self, text: str) -> None:
        self.workspace_changed.emit("" if text == NO_WORKSPACE_LABEL else text)


class ProfileSelector(QWidget):
    """A dropdown of configured provider profile names. Switching mid
    conversation is allowed (Phase 2 semantics — history carries over)."""

    profile_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("Profile:", self))
        self._combo = QComboBox(self)
        self._combo.currentTextChanged.connect(self._on_changed)
        layout.addWidget(self._combo)

    def set_profiles(
        self,
        names: list[str],
        *,
        current: str | None = None,
        capability_notes: dict[str, str] | None = None,
    ) -> None:
        """``capability_notes`` (U7 paper cut: "capability_notes is stored
        but shown nowhere") sets each entry's tooltip to its profile's
        ``ProviderProfile.capability_notes``, when non-empty — e.g. "small
        local model — prefer lean MCP groups"."""
        self._combo.blockSignals(True)
        self._combo.clear()
        self._combo.addItems(names)
        notes = capability_notes or {}
        for index, name in enumerate(names):
            note = notes.get(name)
            if note:
                self._combo.setItemData(index, plain_text_html(note), Qt.ItemDataRole.ToolTipRole)
        if current:
            index = self._combo.findText(current)
            if index >= 0:
                self._combo.setCurrentIndex(index)
        self._combo.blockSignals(False)

    def current_profile(self) -> str:
        return self._combo.currentText()

    def set_current(self, name: str) -> None:
        index = self._combo.findText(name)
        if index >= 0:
            self._combo.blockSignals(True)
            self._combo.setCurrentIndex(index)
            self._combo.blockSignals(False)

    def _on_changed(self, text: str) -> None:
        if text:
            self.profile_changed.emit(text)


#: The file manager's name, for "Open in …".
FILE_MANAGER_NAME = {"darwin": "Finder", "win32": "Explorer"}.get(sys.platform, "File Manager")

#: Shown before a folder that cannot be reached now.
UNREACHABLE_MARK = "⚠ "


def folder_menu(path: str, parent: QWidget, *, unreachable: bool | None = None) -> QMenu:
    """The right-click menu of a folder in the Folders section: open it in
    the file manager, copy its path. ``unreachable`` is the last known
    answer (``FolderReachability``); the disk is not asked here, since a
    share that stopped answering would freeze the menu. Open is offered
    unless the folder is known to be unreachable."""
    menu = QMenu(parent)
    open_action = menu.addAction(f"Open in {FILE_MANAGER_NAME}")
    open_action.setEnabled(unreachable is not True and "{" not in path)
    open_action.triggered.connect(
        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).expanduser())))
    )
    menu.addAction("Copy Path").triggered.connect(lambda: QGuiApplication.clipboard().setText(path))
    return menu


def _show_folder(label: ElidedLabel, path: str, unreachable: bool | None) -> None:
    """Put ``path`` in ``label``, marked when it is known to be unreachable
    (``None``, not checked yet, shows it unmarked)."""
    if unreachable:
        label.set_full_text(UNREACHABLE_MARK + path)
        label.setToolTip(
            plain_text_html(
                f"{path}\nNot reachable now: no such folder, or its drive is not mounted."
            )
        )
    else:
        label.set_full_text(path)


def _attach_folder_menu(widget: QWidget, path_of, unreachable_of=lambda: None) -> None:
    """Right-click on ``widget`` shows ``folder_menu`` for ``path_of()``,
    with ``unreachable_of()`` as the last known reachability."""
    widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def _popup(position) -> None:
        path = path_of()
        if path:
            folder_menu(path, widget, unreachable=unreachable_of()).popup(
                widget.mapToGlobal(position)
            )

    widget.customContextMenuRequested.connect(_popup)


class _RemovableFolderRow(QWidget):
    """One source-folder row: the path, shortened in the middle to fit the
    column (full path as tooltip, marked when unreachable), a small × that
    removes it, and a right-click menu (open, copy path)."""

    remove_requested = Signal(str)

    def __init__(
        self, path: str, parent: QWidget | None = None, *, unreachable: bool | None = None
    ) -> None:
        super().__init__(parent)
        self.path = path
        self.unreachable = unreachable
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 0, 0)
        self.label = ElidedLabel("", self)
        _show_folder(self.label, path, unreachable)
        layout.addWidget(self.label, stretch=1)
        _attach_folder_menu(self, lambda: self.path, lambda: self.unreachable)
        remove_button = QToolButton(self)
        remove_button.setText("✕")
        remove_button.setAutoRaise(True)
        remove_button.setToolTip(plain_text_html(f"Remove {path} from the source folders"))
        remove_button.setAccessibleName(f"Remove source folder {path}")
        remove_button.clicked.connect(lambda: self.remove_requested.emit(self.path))
        layout.addWidget(remove_button)

    def show_reachability(self, unreachable: bool) -> None:
        self.unreachable = unreachable
        _show_folder(self.label, self.path, unreachable)


def _section_heading(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label


class FolderDisplay(QGroupBox):
    """The active workspace's source and target folders for *this* session.

    Every edit applies to the running chat at once (``MainWindow`` pushes it
    through ``ChatBridge.update_workspace_folders``); **Save to Workspace**
    keeps it for future chats (``save_to_workspace_requested``). Source
    folders are added with **Add** (a folder picker, plus folders other
    workspaces use, from its menu) or by dropping folders on the panel, and
    removed with each row's ×. The target folder has **Change…**.

    The command allowlist, interpreter and safety mode live in
    ``SecurityPanel``; the sidecar folder name in the workspace editor.
    """

    source_folders_changed = Signal(list)
    target_folder_changed = Signal(str)
    save_to_workspace_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Folders", parent)
        self._source_folders: list[str] = []
        self._target_folder: str | None = None
        self._suggested_folders: list[str] = []
        self._unsaved = False
        self.setAcceptDrops(True)
        #: Folder checks run off the GUI thread (a share that stopped
        #: answering must not freeze the window); the ⚠ follows the answers.
        self._reachability = FolderReachability(self)
        self._reachability.checked.connect(self._on_folder_checked)

        layout = QVBoxLayout(self)
        layout.setSpacing(4)

        source_header = QHBoxLayout()
        source_header.addWidget(_section_heading("Source folders", self))
        source_hint = QLabel("agent reads", self)
        source_hint.setEnabled(False)  # greyed: a hint, not a value
        source_header.addWidget(source_hint)
        source_header.addStretch(1)
        self._add_source_button = QToolButton(self)
        self._add_source_button.setText("Add…")
        self._add_source_button.setToolTip(
            "Add a source folder: pick one, choose one another workspace uses from the menu, "
            "or drop folders on this panel."
        )
        self._add_source_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self._add_source_menu = QMenu(self._add_source_button)
        self._add_source_menu.aboutToShow.connect(self._fill_add_source_menu)
        self._add_source_button.setMenu(self._add_source_menu)
        self._add_source_button.clicked.connect(self._on_add_source_folder)
        source_header.addWidget(self._add_source_button)
        layout.addLayout(source_header)

        self._source_label = QLabel("(none) — add one, or drop a folder here", self)
        self._source_label.setContentsMargins(12, 0, 0, 0)
        self._source_label.setEnabled(False)
        layout.addWidget(self._source_label)
        self._source_rows_layout = QVBoxLayout()
        self._source_rows_layout.setSpacing(0)
        layout.addLayout(self._source_rows_layout)

        target_header = QHBoxLayout()
        target_header.addWidget(_section_heading("Target folder", self))
        target_hint = QLabel("agent writes", self)
        target_hint.setEnabled(False)
        target_header.addWidget(target_hint)
        target_header.addStretch(1)
        change_target_button = QToolButton(self)
        change_target_button.setText("Change…")
        change_target_button.setToolTip("Pick the folder the agent writes reports and files to.")
        change_target_button.clicked.connect(self._on_change_target_folder)
        target_header.addWidget(change_target_button)
        layout.addLayout(target_header)
        self._target_label = ElidedLabel("(none)", self)
        self._target_label.setContentsMargins(12, 0, 0, 0)
        _attach_folder_menu(
            self._target_label,
            lambda: self._target_folder or "",
            lambda: self._reachability.known(self._target_folder or ""),
        )
        layout.addWidget(self._target_label)

        save_row = QHBoxLayout()
        # Bug report (2026-09): an edit here applies to the running chat at
        # once, but keeping it for future chats still takes Save — and
        # nothing said so, so "I added the folder" and "the workspace has the
        # folder" quietly meant different things.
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
        self.set_unsaved(False)

    # --- state -------------------------------------------------------------

    def set_folders(self, *, source_folders: list[str], target_folder: str | None) -> None:
        """Show the folders with their last known reachability, and check
        each again in the background (a share can come and go)."""
        self._source_folders = list(source_folders)
        self._target_folder = target_folder
        if target_folder:
            _show_folder(self._target_label, target_folder, self._reachability.known(target_folder))
        else:
            self._target_label.set_full_text("(none)")
        self._refresh_source_rows()
        for folder in dict.fromkeys([*self._source_folders, target_folder or ""]):
            self._reachability.request(folder)

    def _on_folder_checked(self, path: str, unreachable: bool) -> None:
        if path == self._target_folder:
            _show_folder(self._target_label, path, unreachable)
        for index in range(self._source_rows_layout.count()):
            row = self._source_rows_layout.itemAt(index).widget()
            if isinstance(row, _RemovableFolderRow) and row.path == path:
                row.show_reachability(unreachable)

    def set_suggested_folders(self, folders: list[str]) -> None:
        """Folders offered in the Add button's menu (those other workspaces
        use); any already in this workspace are left out when it opens."""
        self._suggested_folders = list(folders)

    def _refresh_source_rows(self) -> None:
        while self._source_rows_layout.count():
            item = self._source_rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._source_label.setVisible(not self._source_folders)
        for folder in self._source_folders:
            row = _RemovableFolderRow(folder, self, unreachable=self._reachability.known(folder))
            row.remove_requested.connect(self._on_remove_source_folder)
            self._source_rows_layout.addWidget(row)

    def set_unsaved(self, unsaved: bool) -> None:
        """Show (or clear) the "applied to this chat, not yet saved" state.

        The wording carries the whole distinction: users read a bare unsaved
        marker as "nothing has happened yet", the wrong conclusion here."""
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
    def source_folders(self) -> list[str]:
        return list(self._source_folders)

    @property
    def target_folder(self) -> str | None:
        return self._target_folder

    def summary(self) -> str:
        """One line for the collapsed section header."""
        target = Path(self._target_folder).name if self._target_folder else "none"
        count = len(self._source_folders)
        return f"{count} source · target {target}"

    # --- edits -------------------------------------------------------------

    def add_source_folders(self, folders: list[str]) -> None:
        added = [f for f in dict.fromkeys(folders) if f and f not in self._source_folders]
        if not added:
            return
        self._source_folders.extend(added)
        self._refresh_source_rows()
        self.source_folders_changed.emit(list(self._source_folders))

    def _fill_add_source_menu(self) -> None:
        self._add_source_menu.clear()
        browse = self._add_source_menu.addAction("Browse…")
        browse.triggered.connect(self._on_add_source_folder)
        offered = [f for f in self._suggested_folders if f not in self._source_folders]
        if offered:
            self._add_source_menu.addSeparator()
            heading = self._add_source_menu.addAction("Used in other workspaces:")
            heading.setEnabled(False)
            for folder in offered:
                action = self._add_source_menu.addAction(_menu_text(folder))
                action.triggered.connect(
                    lambda _checked=False, f=folder: self.add_source_folders([f])
                )

    def _on_add_source_folder(self) -> None:
        start = self._source_folders[-1] if self._source_folders else ""
        folder = native_path(QFileDialog.getExistingDirectory(self, "Add Source Folder", start))
        if folder:
            self.add_source_folders([folder])

    def _on_remove_source_folder(self, folder: str) -> None:
        if folder not in self._source_folders:
            return
        self._source_folders.remove(folder)
        self._refresh_source_rows()
        self.source_folders_changed.emit(list(self._source_folders))

    def _on_change_target_folder(self) -> None:
        folder = native_path(
            QFileDialog.getExistingDirectory(
                self, "Change Target Folder", self._target_folder or ""
            )
        )
        if not folder:
            return
        self.set_folders(source_folders=self._source_folders, target_folder=folder)
        self.target_folder_changed.emit(folder)

    # --- dropping folders on the panel --------------------------------------

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self.isEnabled() and _dropped_folders(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override
        folders = _dropped_folders(event.mimeData())
        if folders:
            self.add_source_folders(folders)
            event.acceptProposedAction()


def _dropped_folders(mime) -> list[str]:
    if not mime.hasUrls():
        return []
    paths = [native_path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]
    return [path for path in paths if Path(path).is_dir()]


class McpQuickPanel(QGroupBox):
    """Shows a checkbox per server currently known to ``mcp.json`` and lets
    the user start/stop each one directly — full server management
    (add/edit/remove servers, tool inspection, logs) is still Phase 7's
    ``McpManagementDialog``, reachable via the "MCP Servers…" button below
    the checkboxes.

    v1 shipped these checkboxes as if ticking one would change which
    servers start, but nothing was wired up — a real bug, fixed by
    disabling them (2026-08-22 note above the fix in
    planning/completed/improvement_plan_2026-08.md §1: "a misleading control is worse
    than no control"). This is the follow-up the user actually wanted
    instead of the read-only compromise: ticking/unticking now really
    starts/stops that server (``server_start_requested``/
    ``server_stop_requested`` — ``aida.ui.qt.main_window`` is the one place
    that turns those into real ``ChatBridge.start_mcp_server``/
    ``stop_mcp_server`` calls, same live-control pattern
    ``McpManagementDialog`` already used). Checked state is not
    self-maintained: it always reflects whatever ``set_servers`` was last
    told is actually running, so a failed start (bad command, server
    crashed) or a stop from the full management dialog shows up here
    correctly on the next refresh rather than the checkbox silently lying
    about what's really running.
    """

    enabled_servers_changed = Signal(list)
    server_start_requested = Signal(str)  # server name — user checked the box
    server_stop_requested = Signal(str)  # server name — user unchecked the box
    server_restart_requested = Signal(str)  # right-click ▸ Restart
    server_details_requested = Signal(str, str)  # (server name, dialog tab) — right-click
    manage_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("MCP Servers", parent)
        self._layout = QVBoxLayout(self)
        self._group_label = QLabel("Group: (none)", self)
        self._layout.addWidget(self._group_label)
        # Bug report: "I have about 15 of them (testing and evaluating) and
        # the list is getting needlessly long while the minimum width is
        # enforced by the buttons and objects in the Folders layout, so we
        # are wasting vertical space there." One checkbox per row left the
        # right-hand column twice as tall as it needed to be; the column is
        # already wide enough for two because FolderDisplay's buttons set
        # its minimum width. A dedicated grid (rather than the checkboxes
        # living in self._layout directly) so rebuilding the server list
        # never has to reason about where the group label and the manage
        # button sit.
        self._grid = QGridLayout()
        self._layout.addLayout(self._grid)
        self._checkboxes: dict[str, _ServerCheckBox] = {}
        self._running: set[str] = set()
        self._failed: dict[str, str] = {}
        # One line below the grid says which servers are starting and for
        # how long: in each checkbox it would widen the grid past the column.
        self._starting_label = QLabel("", self)
        self._starting_label.setWordWrap(True)
        self._starting_label.setEnabled(False)  # greyed: a status, not a control
        self._starting_label.setVisible(False)
        self._layout.addWidget(self._starting_label)
        #: Servers one of whose calls Stop left running (``busy``).
        self._busy_label = QLabel("", self)
        self._busy_label.setWordWrap(True)
        self._busy_label.setEnabled(False)  # greyed: a status, not a control
        self._busy_label.setVisible(False)
        self._layout.addWidget(self._busy_label)
        # A start can take up to the server's startup timeout (30 s by
        # default). Without a visible state the box looks refused, so a
        # starting server shows "starting… N s", ticking once a second.
        self._starting_since: dict[str, float] = {}
        self._starting_timer = QTimer(self)
        self._starting_timer.setInterval(1000)
        self._starting_timer.timeout.connect(self._update_starting_labels)
        self._manage_button = QPushButton("MCP Servers…", self)
        self._manage_button.clicked.connect(self.manage_requested)
        manage_row = QHBoxLayout()
        manage_row.addStretch(1)
        manage_row.addWidget(self._manage_button)
        self._layout.addLayout(manage_row)

    def set_servers(
        self,
        server_names: list[str],
        *,
        enabled: list[str],
        group_name: str | None,
        starting: list[str] | None = None,
        failed: dict[str, str] | None = None,
        busy: list[str] | None = None,
    ) -> None:
        """``enabled`` is which servers are *actually running right now*
        (``aida.mcp.manager.McpManager.running_server_names``), not merely
        which ones the workspace's ``mcp_group`` would resolve to — the
        checkbox is a live control now, so its checked state has to mean
        "running", not "would start". Rebuilding the checkboxes here (own
        signals blocked) rather than just calling ``setChecked`` on
        existing ones is deliberately the same "clear and rebuild" pattern
        as before, so a changed server list (workspace switch, a server
        added/removed via the management dialog) is always handled
        correctly too.

        ``starting`` servers are shown ticked, disabled and labelled with
        the seconds spent starting (on a line below the grid); ``failed``
        maps a server to its last start error, shown in red with the error
        as the tooltip. ``busy`` servers are still finishing a call that Stop
        left running, named on a line below the grid and in their tooltip."""
        self._group_label.setText(f"Group: {group_name or '(none)'}")
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._checkboxes.clear()

        enabled_set = set(enabled)
        starting_set = set(starting or []) - enabled_set
        busy_set = set(busy or [])
        self._busy_label.setText(
            "Finishing after Stop: " + ", ".join(sorted(busy_set)) if busy_set else ""
        )
        self._busy_label.setVisible(bool(busy_set))
        failed = failed or {}
        self._running = enabled_set
        self._failed = {name: error for name, error in failed.items() if name not in enabled_set}
        now = time.monotonic()
        self._starting_since = {
            name: self._starting_since.get(name, now) for name in sorted(starting_set)
        }
        # Column-major ("ls" order): names run *down* the left column and
        # continue down the right one, so an alphabetical list still reads
        # alphabetically. Row-major would interleave it (a, b / c, d),
        # which is exactly what makes a long list hard to scan.
        rows = (len(server_names) + MCP_PANEL_COLUMNS - 1) // MCP_PANEL_COLUMNS
        for index, name in enumerate(server_names):
            checkbox = _ServerCheckBox(name, self)
            checkbox.blockSignals(True)
            checkbox.setChecked(name in enabled_set or name in starting_set)
            checkbox.blockSignals(False)
            if name in starting_set:
                checkbox.setEnabled(False)
                checkbox.setToolTip(
                    plain_text_html(
                        f"Starting {name}: waiting for it to answer, until it does or times out."
                    )
                )
            elif name in failed and name not in enabled_set:
                checkbox.setStyleSheet(f"color: {failed_server_color(self)};")
                checkbox.setToolTip(
                    plain_text_html(f"Last start failed — tick to try again.\n\n{failed[name]}")
                )
            if name in busy_set:
                checkbox.setToolTip(
                    plain_text_html(
                        f"{name} is still finishing a call that Stop left running; "
                        "its outcome shows in the status bar when it ends."
                    )
                )
            if not checkbox.toolTip():
                checkbox.setToolTip(plain_text_html(name))
            checkbox.toggled.connect(lambda checked, name=name: self._on_toggle(name, checked))
            checkbox.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            checkbox.customContextMenuRequested.connect(
                lambda position, name=name, box=checkbox: self.server_menu(name).popup(
                    box.mapToGlobal(position)
                )
            )
            self._grid.addWidget(checkbox, index % rows, index // rows)
            self._checkboxes[name] = checkbox
        self._update_starting_labels()
        if self._starting_since:
            self._starting_timer.start()
        else:
            self._starting_timer.stop()

    @property
    def starting_servers(self) -> list[str]:
        return list(self._starting_since)

    def _update_starting_labels(self) -> None:
        now = time.monotonic()
        parts = []
        for name, since in self._starting_since.items():
            seconds = int(now - since)
            parts.append(f"{name} {seconds} s")
            checkbox = self._checkboxes.get(name)
            if checkbox is not None:
                checkbox.setToolTip(
                    plain_text_html(
                        f"Starting {name} for {seconds} s: waiting for it to answer, "
                        "until it does or times out."
                    )
                )
        self._starting_label.setText("Starting: " + ", ".join(parts) if parts else "")
        self._starting_label.setVisible(bool(parts))

    def server_menu(self, name: str) -> QMenu:
        """A server's right-click menu: Restart (a running or failed
        server), its error or its tool-call log in the MCP Servers dialog,
        and Copy Error for a server whose last start failed."""
        menu = QMenu(self)
        starting = name in self._starting_since
        restart = menu.addAction("Restart")
        restart.setEnabled(not starting and (name in self._running or name in self._failed))
        restart.triggered.connect(lambda: self.server_restart_requested.emit(name))
        if name in self._failed:
            menu.addAction("Show Error…").triggered.connect(
                lambda: self.server_details_requested.emit(name, "Details")
            )
        menu.addAction("Show Log…").triggered.connect(
            lambda: self.server_details_requested.emit(name, "Log")
        )
        copy = menu.addAction("Copy Error")
        copy.setEnabled(name in self._failed)
        copy.triggered.connect(
            lambda: QGuiApplication.clipboard().setText(self._failed.get(name, ""))
        )
        return menu

    def enabled_servers(self) -> list[str]:
        return [name for name, box in self._checkboxes.items() if box.isChecked()]

    def summary(self) -> str:
        """One line for the collapsed section header."""
        running = sum(
            1
            for name, box in self._checkboxes.items()
            if box.isChecked() and name not in self._starting_since
        )
        text = f"{running} of {len(self._checkboxes)} running"
        if self._starting_since:
            text += f", {len(self._starting_since)} starting"
        return text

    def _on_toggle(self, name: str, checked: bool) -> None:
        if checked:
            self.server_start_requested.emit(name)
        else:
            self.server_stop_requested.emit(name)
        self.enabled_servers_changed.emit(self.enabled_servers())


__all__ = ["FolderDisplay", "McpQuickPanel", "ProfileSelector", "WorkspaceSelector"]
