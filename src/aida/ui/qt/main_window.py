"""``MainWindow`` (PLAN.md Phase 5): assembles every widget built so far
into the actual application window and is the one place allowed to know
about both Qt *and* the session/config/persistence layers at once — every
other widget in ``aida.ui.qt`` only knows plain data and signals.

Responsibilities, each mapping directly to a Phase 5 acceptance criterion:

- start a session via ``ChatBridge`` on construction and wire its signals
  to ``ChatPanel``/``InputBox`` (the flagship demo path)
- workspace switch -> confirm -> start a *new* conversation in that
  workspace
- profile switch -> ``ChatBridge.switch_profile`` (history carries over)
- conversations sidebar -> resume/delete/cleanup, backed by
  ``aida.persistence``
- Settings dialog -> font size takes effect immediately, without restart
- window geometry/font size persisted to ``AppConfig`` on close
"""

from __future__ import annotations

import copy
import dataclasses
import html
import time
from pathlib import Path

from aida import __version__ as AIDA_VERSION
from aida._docs import docs_url
from aida.coding.runner import DEFAULT_RUN_TIMEOUT_SECONDS
from aida.config.logging_setup import configure_logging, get_logger
from aida.config.paths import (
    config_dir,
    ensure_records_dir,
    ensure_scratch_dir,
    skills_dir,
)
from aida.config.settings import (
    AppConfig,
    ConfigFileError,
    QuickTask,
    Settings,
    WorkflowConfig,
    WorkflowStep,
    list_workflow_names,
    load_settings,
    load_workspaces_config,
    merge_list_edits,
    merge_workspace_fields,
    save_workflow,
)
from aida.config.store import ConfigStore
from aida.config.users import resolve_active_user, resolve_workspace_for_user
from aida.core.agent import INTERRUPTIBLE_TOOLS
from aida.core.confirmation import REMEMBERABLE_ACTIONS, ConfirmAnswer
from aida.core.context import SkillInfo, list_skills
from aida.core.cost import estimate_cost_usd
from aida.core.events import (
    ContextTrimmed,
    ConversationTitled,
    ProviderRetrying,
    ToolCallFinished,
    ToolCallStarted,
)
from aida.core.proc_lock import ConfigLockTimeoutError
from aida.persistence.cleanup import delete_conversation, list_conversations_older_than
from aida.persistence.recorder import ConversationRecorder
from aida.persistence.store import TITLE_MANUAL, ArtifactRecord, ConversationStore
from aida.providers.base import ImageRef
from aida.ui.qt import raised_buttons
from aida.ui.qt._qt import (
    QAction,
    QActionGroup,
    QApplication,
    QDesktopServices,
    QDialog,
    QInputDialog,
    QKeySequence,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    Qt,
    QTimer,
    QToolBar,
    QUrl,
    QVBoxLayout,
    QWidget,
)
from aida.ui.qt.bridge import AsyncLoopThread, ChatBridge
from aida.ui.qt.chat_panel import ChatPanel
from aida.ui.qt.code_editor_dialog import CodeEditorDialog
from aida.ui.qt.collapsible import CollapsibleSection
from aida.ui.qt.column_splitter import ColumnSplitter
from aida.ui.qt.conversation_header import ConversationHeader
from aida.ui.qt.conversations_sidebar import ConversationsSidebar
from aida.ui.qt.icon import app_icon
from aida.ui.qt.input_box import InputBox
from aida.ui.qt.knowledge_management_dialog import (
    KnowledgeManagementDialog,
    chunk_count_for,
    ingest_embedding_profile,
    ingest_summary,
    ingest_warnings,
)
from aida.ui.qt.knowledge_panel import KnowledgePanel
from aida.ui.qt.mcp_management_dialog import McpManagementDialog
from aida.ui.qt.new_window import spawn_new_window
from aida.ui.qt.notes_panel import NotesPanel
from aida.ui.qt.onboarding_dialog import OnboardingDialog
from aida.ui.qt.profiles_dialog import ProfilesDialog
from aida.ui.qt.quick_tasks_panel import QuickTaskData, QuickTasksPanel
from aida.ui.qt.rich_text import plain_text_html
from aida.ui.qt.schedule_management_dialog import ScheduleManagementDialog
from aida.ui.qt.scheduler_bridge import SchedulerBridge
from aida.ui.qt.security_panel import SecurityPanel
from aida.ui.qt.selectors import (
    FolderDisplay,
    McpQuickPanel,
    ProfileSelector,
    UserSelector,
    WorkspaceSelector,
)
from aida.ui.qt.settings_dialog import SettingsDialog
from aida.ui.qt.skills_panel import SkillData, SkillsPanel
from aida.ui.qt.tool_call_group import DEFAULT_TOOL_CALL_DISPLAY, TOOL_CALL_DISPLAY_MODES
from aida.ui.qt.tool_confirm_dialog import ToolCallConfirmDialog
from aida.ui.qt.users_dialog import UsersDialog
from aida.ui.qt.window_state import (
    DEFAULT_WINDOW_SIZE,
    apply_font_size,
    apply_new_window_geometry,
    apply_window_state,
    capture_window_state,
    dialog_sizes,
)
from aida.ui.qt.workflow_management_dialog import WorkflowFormDialog, WorkflowManagementDialog
from aida.ui.qt.workspace_management_dialog import WorkspaceManagementDialog
from aida.workspace.command_allowlist import suggest_pattern, wildcard_pattern_warning
from aida.workspace.safety import (
    SAFETY_MODE_DESCRIPTIONS,
    SAFETY_MODE_LABELS,
    relaxed_mode_warning_if_newly_enabled,
)
from aida.workspace.workspaces import (
    WorkspaceConfig,
    get_workspace,
    list_workspace_names,
)

#: The workspace fields the Folders and Security panels edit, and Save to
#: Workspace writes. Every other field belongs to the workspace editor or
#: to a panel that saves on its own (notes, quick tasks, skills).
PANEL_WORKSPACE_FIELDS = (
    "source_folders",
    "target_folder",
    "safety",
    "scripting_enabled",
    "command_allowlist",
    "python_interpreter",
)

#: How a question names each of ``PANEL_WORKSPACE_FIELDS``.
_PANEL_FIELD_LABELS = {
    "source_folders": "source folders",
    "target_folder": "target folder",
    "safety": "safety mode",
    "scripting_enabled": "scripts on or off",
    "command_allowlist": "allowed commands",
    "python_interpreter": "Python interpreter",
}


def _panel_field_labels(field_names: list[str]) -> str:
    return ", ".join(_PANEL_FIELD_LABELS.get(name, name) for name in field_names)


def _panel_fields_differ(a: WorkspaceConfig, b: WorkspaceConfig) -> bool:
    return any(getattr(a, name) != getattr(b, name) for name in PANEL_WORKSPACE_FIELDS)


#: How often the window looks for config files another AIDA window saved.
#: Only a stat() of six small files; a dialog open in this window pauses it.
CONFIG_POLL_INTERVAL_MS = 2000

#: How the status bar names each config file when its changes are taken in.
_CONFIG_FILE_LABELS = {
    "app": "settings",
    "providers": "providers",
    "workspaces": "workspaces",
    "mcp": "MCP servers",
    "knowledge": "knowledge bases",
    "schedules": "schedules",
}

#: Text colour of the status-bar badge shown while relaxed mode is on: an
#: orange that reads on light and dark backgrounds.
RELAXED_BADGE_COLOR = "#d9730d"

#: The three columns of the main window's splitter, left to right.
CONVERSATIONS_COLUMN = 0
CHAT_COLUMN = 1
SESSION_COLUMN = 2

#: Width (px) shared by the toolbar's operating buttons — New Chat, Code
#: Editor and Documentation — so they read as a matched set. A floor, not a
#: cap: if a label needs more room (large system font), all three widen
#: together rather than clipping it.
TOOLBAR_BUTTON_WIDTH = 150

#: Fallback widths for the three columns (conversations / chat / session
#: panels) before the user has dragged anything. Proportions rather than
#: pixels: QSplitter.setSizes normalizes whatever it is given to the actual
#: width, so the same numbers behave on a laptop and on a 4K monitor.
DEFAULT_COLUMN_WEIGHTS = (22, 52, 26)

#: Below this a column counts as dragged shut rather than merely narrow —
#: what the View menu's tick marks report (see ``_sync_view_menu``).
COLLAPSED_COLUMN_WIDTH = 8

#: Never squeeze the chat column below this to reopen a side column; the
#: chat is what the window is for.
MIN_CHAT_WIDTH = 240

#: How long after the last splitter drag the chosen column widths are
#: written to config.yaml. ``splitterMoved`` fires continuously during a
#: drag; without a delay every pixel of movement would rewrite the file.
SPLITTER_SAVE_DELAY_MS = 800

#: How often the status-bar "Session total" / "Context" labels refresh
#: *while a turn is running* (user request: "while we are running a long
#: session, the costs do not get updated... every 2-5 minutes when a long
#: session is running"). Both labels used to repaint only on
#: ``turn_finished``, so a turn that spends twenty minutes in a tool loop
#: showed the totals from before it started — even though ``ChatSession``
#: accumulates usage per model round trip as the turn progresses, so the
#: numbers were already there to read.
#:
#: 30s rather than the requested minutes because a tick costs nothing that
#: scales with session length: two attribute reads plus one pass over the
#: in-memory message list for the fullness estimate (no I/O, no network, no
#: provider call). Cheap enough to be a poll, frequent enough that the
#: number is never meaningfully behind.
USAGE_REFRESH_INTERVAL_MS = 30_000


#: Starts the note added to an attached PDF's text when some pages have no
#: text layer; also how the status-bar hint finds such attachments.
SCANNED_ATTACHMENT_MARKER = "[Some pages of this PDF have no text layer."


#: Why a shell command asks, by ``ConfirmationRequest.reason``.
COMMAND_REASON_TEXT = {
    "outside_folders": "The folder is outside the workspace's folders, so this always asks.",
    "not_allowed": "The command is not on the workspace's allowed commands.",
    "path_outside": (
        "The command is allowed, but it names a path outside the workspace's folders, so "
        "this always asks. To stop it asking, add that folder to the workspace's folders."
    ),
}


def _command_confirmation_html(request) -> str:
    """The text of a shell command's confirmation: the command in
    fixed-width type, then the folder it runs in and why it asks, each on
    its own line."""
    command = html.escape(request.path, quote=False)
    lines = [
        "<p><b>Run this command?</b></p>",
        f'<p style="font-family: monospace; white-space: pre-wrap;">{command}</p>',
    ]
    if request.cwd:
        lines.append(f"<p>In folder: {html.escape(request.cwd, quote=False)}</p>")
    outside = getattr(request, "outside_paths", ())
    if outside:
        shown = "<br>".join(html.escape(path, quote=False) for path in outside)
        lines.append(
            f'<p>Outside the folders:<br><span style="font-family: monospace;">{shown}</span></p>'
        )
    reason = COMMAND_REASON_TEXT.get(request.reason or "")
    if reason:
        lines.append(f"<p>{html.escape(reason, quote=False)}</p>")
    return "".join(lines)


def _pdf_has_scanned_pages(path: str) -> bool:
    """Whether an attached PDF has pages without a text layer; ``False`` if
    it cannot be checked."""
    from aida.documents.readers import INTERACTIVE_MAX_PDF_PAGES, pdf_needs_conversion

    try:
        return pdf_needs_conversion(Path(path), INTERACTIVE_MAX_PDF_PAGES)
    except Exception:  # noqa: BLE001 - a hint, never a reason to fail an attachment
        return False


def _skill_data(info: SkillInfo) -> SkillData:
    """Skills panel row: the file path, plus the ``description:`` from a
    SKILL.md-style frontmatter block when there is one — downloaded skills
    usually carry one, and it says what the skill is for better than its
    file name does."""
    tooltip = str(info.path)
    try:
        lines = info.path.read_text(encoding="utf-8").splitlines()[:40]
    except OSError:
        return SkillData(name=info.name, tooltip=tooltip)
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                break
            if line.startswith("description:"):
                description = line.partition(":")[2].strip().strip("\"'")
                if description:
                    tooltip = f"{description}\n\n{tooltip}"
                break
    return SkillData(name=info.name, tooltip=tooltip)


class MainWindow(QMainWindow):
    def __init__(
        self,
        settings: Settings,
        loop_thread: AsyncLoopThread,
        *,
        start_kwargs: dict | None = None,
        parent: QWidget | None = None,
        is_new_window: bool = False,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self._logger = get_logger("ui")
        self._loop_thread = loop_thread
        #: True for a process launched by File ▸ New Window (the hidden
        #: ``--new-window`` flag in aida.ui.qt.app). Such a window is
        #: placed by ``apply_new_window_geometry`` instead of the saved
        #: geometry, and ``closeEvent`` must not persist its geometry back
        #: to config.yaml — the saved position/size belongs to the primary
        #: window. Everything else (session, scheduler, shared ~/.aida) is
        #: identical; the cross-process machinery in aida.core.proc_lock and
        #: the WAL database already guard concurrent use.
        self._is_new_window = is_new_window
        self._current_workspace_config: WorkspaceConfig | None = None
        #: The saved workspace that ``_current_workspace_config``'s panel
        #: fields started from. A panel field that differs from it is an
        #: unsaved edit; a saved field that differs from it was changed by
        #: the workspace editor or another window (merge_workspace_fields).
        self._workspace_baseline: WorkspaceConfig | None = None
        #: MCP servers with a start or restart in flight, from the click (or
        #: ``mcp_server_starting``) until ``mcp_server_start_finished``.
        self._mcp_starting: set[str] = set()
        #: MCP servers a starting session is still waiting for, and since
        #: when; the status bar counts the seconds (_show_startup_wait).
        self._mcp_startup_waiting: list[str] = []
        self._startup_wait_since: float | None = None
        self._startup_wait_timer = QTimer(self)
        self._startup_wait_timer.setInterval(1000)
        self._startup_wait_timer.timeout.connect(self._show_startup_wait)
        #: Name of the tool call currently in flight, or None. Only used to
        #: tell the user what a pending Stop is waiting on (see
        #: _on_cancel_requested) — the transcript tracks tool calls
        #: properly on its own. Must exist before any bridge signal is
        #: wired, since _on_event_received maintains it.
        self._running_tool_name: str | None = None
        self.setWindowTitle("AIDA")
        self.setWindowIcon(app_icon())

        # Phase 10: one SchedulerBridge for the whole app run, deliberately
        # not part of _wire_bridge_signals/_restart_session — it must keep
        # running across every "New Chat"/workspace switch (see its own
        # docstring), unlike self.bridge, which is replaced on exactly
        # those. Connected once, never reconnected.
        #
        # Constructed *first*, before any UI or bridge signal is wired,
        # because several of those handlers report user activity into
        # `scheduler_bridge.activity` — nothing may connect to a handler
        # that touches it before it exists. `start()` still happens last,
        # once everything it can notify is in place.
        self._schedule_failure_count = 0
        self.scheduler_bridge = SchedulerBridge(loop_thread, parent=self)
        self.scheduler_bridge.activity.quiet_period_seconds = (
            settings.app.scheduler_quiet_period_seconds
        )
        self.scheduler_bridge.run_started.connect(self._on_schedule_run_started)
        self.scheduler_bridge.run_finished.connect(self._on_schedule_run_finished)
        self.scheduler_bridge.deferred_changed.connect(self._on_schedule_deferred_changed)
        self.scheduler_bridge.health_changed.connect(self._on_scheduler_health_changed)

        # Column widths: the widths the user dragged are saved a beat after
        # the drag stops (see _on_splitter_moved), and a column hidden from
        # the View menu remembers how wide it was so showing it again gives
        # back the same layout. Both have to exist before _build_ui, which
        # is where the splitter is built and connected.
        self._splitter_save_timer = QTimer(self)
        self._splitter_save_timer.setSingleShot(True)
        self._splitter_save_timer.setInterval(SPLITTER_SAVE_DELAY_MS)
        self._splitter_save_timer.timeout.connect(self._save_splitter_sizes)
        self._remembered_column_widths: dict[int, int] = {}
        # Configuration dialogs reopen at the size they were closed at. A
        # dialog records its size while it closes, before the code that
        # opened it has saved anything; the write waits for the event loop.
        self._pending_dialog_sizes: dict[str, list[int]] = {}
        self._dialog_size_timer = QTimer(self)
        self._dialog_size_timer.setSingleShot(True)
        self._dialog_size_timer.setInterval(0)
        self._dialog_size_timer.timeout.connect(self._flush_dialog_sizes)
        dialog_sizes.attach(lambda: self.settings.app.dialog_sizes, self._on_dialog_size_recorded)
        #: Every read and write of the config files goes through this
        #: (``aida.config.store``): saves merge with what other AIDA windows
        #: saved, and their changes are taken in while this window is open.
        self.config_store = ConfigStore(self.settings)
        self.config_store.on_external_change = self._on_config_changed_elsewhere
        self._pending_config_changes: set[str] = set()
        #: Set once the window starts closing: no more redraws for config
        #: changes, since the chat loop they reach may already be gone.
        self._closing = False
        self._config_poll_timer = QTimer(self)
        self._config_poll_timer.setInterval(CONFIG_POLL_INTERVAL_MS)
        self._config_poll_timer.timeout.connect(self._poll_config_files)

        self._build_ui()
        self._wire_ui_signals()
        self._config_poll_timer.start()

        # Only runs between turn_started and turn_finished — see
        # USAGE_REFRESH_INTERVAL_MS and _on_usage_refresh_tick. Idle totals
        # cannot change, so there is nothing to poll for outside a turn.
        self._usage_refresh_timer = QTimer(self)
        self._usage_refresh_timer.setInterval(USAGE_REFRESH_INTERVAL_MS)
        self._usage_refresh_timer.timeout.connect(self._on_usage_refresh_tick)

        self.bridge = ChatBridge(loop_thread, self)
        self._wire_bridge_signals()
        self.bridge.start(settings, **(start_kwargs or {}))

        self.scheduler_bridge.start()

        if self._is_new_window:
            # The saved geometry would place this window exactly on top of
            # the one that spawned it (see apply_new_window_geometry).
            apply_new_window_geometry(self)
        else:
            apply_window_state(self, settings.app)
        # After applying window state, never before: the saved column widths
        # are only meaningful against the window width they were saved at,
        # and the default proportions are computed from the live width.
        self._restore_splitter_sizes()
        # Both the transcript and the View menu exist by now (_build_ui
        # built the menu bar first, then chat_panel) — this touches both.
        self._apply_tool_display_mode()
        self._refresh_conversations_sidebar()
        self._refresh_workspace_selector()
        self._refresh_profile_selector()

    # --- construction ----------------------------------------------------

    def _build_ui(self) -> None:
        self._build_menu_bar()

        toolbar = QToolBar("Session", self)
        self.addToolBar(toolbar)
        # Left to right in the order the choices actually depend on each
        # other: who is working, which workspace they want, and only then
        # which provider — each narrowing the one after it. User first also
        # matches how a shared beamline machine is picked up: you say who
        # you are before you say what you are doing.
        self.user_selector = UserSelector(self)
        toolbar.addWidget(self.user_selector)
        self.user_selector.user_changed.connect(self._on_user_changed)
        self.workspace_selector = WorkspaceSelector(self)
        toolbar.addWidget(self.workspace_selector)
        self.profile_selector = ProfileSelector(self)
        toolbar.addWidget(self.profile_selector)

        # Bug report: "How do I create a new chat within same Workspace?
        # ... something which will not contain the history from prior
        # chat." Previously the only way to reset history was switching
        # workspaces (or profiles, which explicitly keep history) —
        # _on_new_chat_requested reuses the same _restart_session machinery
        # pinned to the workspace/profile already active.
        # New Chat and Code Editor are raised QPushButtons, like
        # Documentation, not toolbar QActions: a toolbar QAction renders as
        # a flat QToolButton that does not read as a button.
        new_chat_shortcut = QKeySequence("Ctrl+N")
        self.new_chat_button = QPushButton("New Chat", self)
        self.new_chat_button.setToolTip(
            "Start a fresh conversation in the current workspace/profile "
            "— the old one stays saved in the sidebar "
            f"({new_chat_shortcut.toString(QKeySequence.SequenceFormat.NativeText)})."
        )
        raised_buttons.set_role(self.new_chat_button, "neutral")
        self.new_chat_button.clicked.connect(self._on_new_chat_requested)
        toolbar.addWidget(self.new_chat_button)

        # The shortcut is a shortcut-only action on the window, like Stop
        # (Esc) and Focus Input (Ctrl+L), so it keeps working when the
        # toolbar is hidden (a button's own shortcut would not).
        new_chat_action = QAction("New Chat", self)
        new_chat_action.setShortcut(new_chat_shortcut)
        new_chat_action.triggered.connect(self._on_new_chat_requested)
        self.addAction(new_chat_action)

        # Phase 9: code templates/editor/execution.
        self.code_editor_button = QPushButton("Code Editor…", self)
        self.code_editor_button.setToolTip(
            "Write, save and run a Python script against the current "
            "workspace's saved-scripts folder."
        )
        raised_buttons.set_role(self.code_editor_button, "neutral")
        self.code_editor_button.clicked.connect(self.open_code_editor_dialog)
        toolbar.addWidget(self.code_editor_button)

        # And that is the whole toolbar. Everything that used to follow
        # here — MCP Servers…, Knowledge Bases…, Providers…, Workspaces…,
        # Workflows…, Schedules…, Settings… — now lives in the Configure
        # menu (see _build_menu_bar). Bug report: "for a regular user the
        # next should be all buried in some kind of menu, since the
        # following are basically configuration items, each opening a
        # helper screen and not something my user at the beamline uses for
        # operation." What is left is exactly the operating set: say who
        # you are, pick a workspace and a provider, start a chat, open the
        # code editor. Setup is a menu away, not one stray click from the
        # New Chat button.

        # Everything after this spacer is pushed to the right-hand end of
        # the toolbar. An expanding blank widget is the standard Qt way to
        # do it — QToolBar has no right-align of its own.
        spacer = QWidget(self)
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)

        # A *visible* documentation button, not only the Help menu entry.
        # pyIrena — which most of this audience already runs — puts a red
        # docs button in the same corner, and matching it is worth more
        # here than the usual "red means destructive" convention: someone
        # who has never opened a menu bar in this app will still recognise
        # the thing they use next door. The Help ▸ Documentation item stays
        # for anyone who looks there first.
        self.documentation_button = QPushButton("Documentation", self)
        self.documentation_button.setToolTip(
            f"Open the AIDA documentation in your web browser\n{docs_url()}"
        )
        raised_buttons.set_role(self.documentation_button, "help")
        self.documentation_button.clicked.connect(self._on_open_documentation)
        toolbar.addWidget(self.documentation_button)

        toolbar_buttons = (
            self.new_chat_button,
            self.code_editor_button,
            self.documentation_button,
        )
        for button in toolbar_buttons:
            button.ensurePolished()  # so sizeHint includes the stylesheet padding
        toolbar_button_width = max(
            TOOLBAR_BUTTON_WIDTH, *(b.sizeHint().width() for b in toolbar_buttons)
        )
        for button in toolbar_buttons:
            button.setFixedWidth(toolbar_button_width)

        self.sidebar = ConversationsSidebar(self)
        # Bug report: "unless user renames the chat, the chat name is start
        # of the user question — rarely useful", and nothing in the window
        # showed the name at all. See ConversationHeader and
        # _update_conversation_header.
        self.conversation_header = ConversationHeader(self)
        self.chat_panel = ChatPanel(self)
        self.input_box = InputBox(self)
        # Both disabled while a chat starts: an edit made then would be
        # replaced by the workspace when the chat is ready (see
        # _refresh_folder_display). Security stays disabled without a
        # workspace.
        self.folder_display = FolderDisplay(self)
        self.folder_display.setEnabled(False)
        self.security_panel = SecurityPanel(self)
        self.security_panel.setEnabled(False)
        self.mcp_panel = McpQuickPanel(self)
        self.knowledge_panel = KnowledgePanel(self)
        self.knowledge_panel.setEnabled(False)
        #: The knowledge base an Update/Rebuild from the panel is building.
        self._kb_panel_ingest: str | None = None
        #: A retired bridge kept until the panel build it runs reports.
        self._kb_build_bridge: ChatBridge | None = None
        self.skills_panel = SkillsPanel(self)
        # Disabled until a session is ready: toggles apply to the live chat.
        self.skills_panel.setEnabled(False)
        self.quick_tasks_panel = QuickTasksPanel(self)
        # Disabled until _refresh_quick_tasks_panel says otherwise:
        # quick tasks are workspace-scoped, and until the first session
        # is ready there is no workspace to save them to. Left enabled,
        # the panel accepted an Add during startup that
        # _on_quick_tasks_changed then dropped on the floor.
        self.quick_tasks_panel.setEnabled(False)
        # Same workspace-scoped rule, same reason (see NotesPanel).
        self.notes_panel = NotesPanel(self)
        self.notes_panel.setEnabled(False)

        chat_column = QWidget(self)
        chat_layout = QVBoxLayout(chat_column)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        # Above the transcript, not above the input box: the name belongs
        # with the thing it names, and from here it stays put while the
        # conversation scrolls under it.
        chat_layout.addWidget(self.conversation_header)
        chat_layout.addWidget(self.chat_panel, stretch=1)
        chat_layout.addWidget(self.input_box)

        session_column = QWidget(self)
        session_layout = QVBoxLayout(session_column)
        session_layout.setContentsMargins(0, 0, 0, 0)
        # User request: "we need to make the right tab vertically
        # scrollable, so user can actually get to the content. Maybe
        # better, we could make the different subwindows in the right panel
        # collapsible." Both — collapsing is what makes four stacked panels
        # usable, the scroll area is what guarantees the content is always
        # reachable even with everything expanded. Collapsed state is
        # restored from AppConfig and saved on every toggle.
        self._sections: dict[str, CollapsibleSection] = {}
        for title, panel in (
            ("Folders", self.folder_display),
            ("Security", self.security_panel),
            ("MCP Servers", self.mcp_panel),
            ("Knowledge Bases", self.knowledge_panel),
            ("Skills", self.skills_panel),
            ("Quick Tasks", self.quick_tasks_panel),
            ("Workspace Notes", self.notes_panel),
        ):
            section = CollapsibleSection(title, panel, session_column)
            section.set_collapsed(title in self.settings.app.collapsed_panels)
            section.toggled.connect(self._on_section_toggled)
            self._sections[title] = section
            session_layout.addWidget(section)
        session_layout.addStretch(1)

        session_scroll = QScrollArea(self)
        self._session_scroll = session_scroll
        session_scroll.setWidget(session_column)
        session_scroll.setWidgetResizable(True)
        session_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._splitter = ColumnSplitter(self)
        self._splitter.addWidget(self.sidebar)
        self._splitter.addWidget(chat_column)
        self._splitter.addWidget(session_scroll)
        # Arrow buttons on the two side handles, for users who never find the
        # drag; they do exactly what View > Show Conversations / Show
        # Session Panels do.
        self._splitter.add_column_toggle(CONVERSATIONS_COLUMN, name="the conversations list")
        self._splitter.add_column_toggle(SESSION_COLUMN, name="the session panels")
        self._splitter.column_toggle_requested.connect(self._toggle_column)
        self._splitter.setStretchFactor(CHAT_COLUMN, 1)  # it gets the extra space
        # Bug report: "The right one width is flexible ... Left one is fixed
        # width or hidden. Can you tweak the settings for the left one so I
        # can also change its width as I want. I cannot fit this on smaller
        # screens." Nothing here ever declared the left column fixed — its
        # own contents did (a row of four buttons a QSplitter cannot shrink
        # past), which is fixed in ConversationsSidebar. What is left to do
        # here is let both side columns collapse to nothing by drag and
        # remember the widths the user picked; setChildrenCollapsible is
        # Qt's default but stated explicitly, because "drag it away
        # entirely" is now a documented part of how this window is used
        # (View > Show Conversations is the way back).
        self._splitter.setChildrenCollapsible(True)
        self._splitter.splitterMoved.connect(self._on_splitter_moved)
        self.setCentralWidget(self._splitter)

        self.statusBar().showMessage("Starting session…")
        # Bug report: "Can we get cost estimate... at this moment it is a
        # black box." A permanent status-bar label (not a transient
        # showMessage(), which this session-start message would clobber)
        # so it stays visible turn over turn — see _update_usage_label.
        self._usage_label = QLabel("", self)
        self.statusBar().addPermanentWidget(self._usage_label)
        # PLAN.md §1.3 / planning/completed/context_management.md §3.5: fullness
        # ("how close to the wall am I"), a different question from the
        # ever-growing cumulative total the label above already answers —
        # a separate permanent label so the two are never confused with
        # each other, see _update_context_label.
        self._context_label = QLabel("", self)
        self.statusBar().addPermanentWidget(self._context_label)
        # Relaxed mode is easy to miss with the Security section scrolled
        # away or collapsed; this stays in sight while it is on. A click
        # opens the Security section.
        self._relaxed_badge = QPushButton(SAFETY_MODE_LABELS["relaxed"], self)
        self._relaxed_badge.setFlat(True)
        self._relaxed_badge.setStyleSheet(f"color: {RELAXED_BADGE_COLOR}; font-weight: bold;")
        self._relaxed_badge.setToolTip(
            SAFETY_MODE_DESCRIPTIONS["relaxed"] + " Click to change it in the Security section."
        )
        self._relaxed_badge.clicked.connect(self._show_security_section)
        self._relaxed_badge.hide()
        self.statusBar().addPermanentWidget(self._relaxed_badge)
        # Phase 10 (planning/completed/phase10_scheduling_design.md §7: "a failed run
        # should be loud the next time the GUI opens — a persistent banner,
        # not a log line"). A flat QPushButton rather than a QLabel: it
        # needs to be clickable (opens the Schedules dialog, which already
        # shows each schedule's last-run status/error — reusing that
        # instead of building a second "recent failures" list dialog) and
        # hidden entirely when there is nothing to report, unlike the two
        # always-visible labels above.
        self._schedule_failures_button = QPushButton("", self)
        self._schedule_failures_button.setFlat(True)
        self._schedule_failures_button.clicked.connect(self._on_schedule_failures_clicked)
        self._schedule_failures_button.hide()
        self.statusBar().addPermanentWidget(self._schedule_failures_button)
        # A due job held back because the user is mid-something (see
        # _scheduler_should_defer). Distinct from the failure button above:
        # this one is transient and self-clearing — it reflects whatever
        # the scheduler's latest tick reported as waiting, and disappears
        # on its own the moment the job actually runs.
        self._schedule_pending_button = QPushButton("", self)
        self._schedule_pending_button.setFlat(True)
        self._schedule_pending_button.clicked.connect(self.open_schedule_management_dialog)
        self._schedule_pending_button.hide()
        self.statusBar().addPermanentWidget(self._schedule_pending_button)
        # The scheduler itself failing (a poll error such as a broken config
        # file, or the loop stopping) — used to be a log line only, while
        # scheduled jobs silently stopped running. Clears itself when the
        # next poll succeeds.
        self._scheduler_health_button = QPushButton("", self)
        self._scheduler_health_button.setFlat(True)
        self._scheduler_health_button.setStyleSheet("color: #b00020;")
        self._scheduler_health_button.clicked.connect(self.open_schedule_management_dialog)
        self._scheduler_health_button.hide()
        self.statusBar().addPermanentWidget(self._scheduler_health_button)

    def _build_menu_bar(self) -> None:
        """U7 paper cut: "A menu bar (File/Help) with 'Open config folder',
        'Open records folder', 'Documentation', 'About' — cheap
        discoverability for exactly the folders users otherwise have to
        find by hand." The app previously had no menu bar at all — every
        action lived on the toolbar."""
        # ``menuBar().addMenu("&Title")`` instead of constructing the QMenu
        # with an explicit parent looks equivalent — Qt's own addMenu()
        # overload parents the new menu to the bar — but PySide6 6.9.x
        # hands the returned QMenu to Python's garbage collector anyway,
        # so the C++ menu is destroyed the moment the local name goes out
        # of scope and every later use raises "Internal C++ object
        # (QMenu) already deleted". Constructing with a parent first keeps
        # ownership on the C++ side on every supported PySide6.
        file_menu = QMenu("&File", self.menuBar())
        self.menuBar().addMenu(file_menu)
        # A second, independent AIDA GUI process (see the new_window
        # module). Ctrl+Shift+N, not Ctrl+N: Ctrl+N is New Chat, and two
        # window actions on one key make Qt fire neither.
        new_window_action = QAction("New Window", self)
        new_window_action.setShortcut(QKeySequence("Ctrl+Shift+N"))
        new_window_action.triggered.connect(self._on_new_window)
        file_menu.addAction(new_window_action)

        file_menu.addSeparator()

        open_config_action = QAction("Open Config Folder", self)
        open_config_action.triggered.connect(self._on_open_config_folder)
        file_menu.addAction(open_config_action)

        open_records_action = QAction("Open Records Folder", self)
        open_records_action.triggered.connect(self._on_open_records_folder)
        file_menu.addAction(open_records_action)

        # The user box on the toolbar is free text and nothing validates a
        # typed name, so "Jan"/"jan"/"Jam" split one person's history with
        # no way to repair it from inside the app. That is what this is
        # for — renaming (and merging) an existing label, or clearing one.
        manage_users_action = QAction("Manage Users…", self)
        manage_users_action.triggered.connect(self.open_users_dialog)
        file_menu.addAction(manage_users_action)

        open_attachments_action = QAction("Open Conversation Folder", self)
        open_attachments_action.triggered.connect(self._on_open_conversation_folder)
        file_menu.addAction(open_attachments_action)

        # Bug report: "Agents seem to be saving temporary files ... in
        # random places" — this is the one well-known scratch folder every
        # MCP server subprocess now gets launched in (aida.core.session,
        # aida.mcp.server), surfaced the same "cheap discoverability" way as
        # the config/records folders above so the user can find and clean
        # it out without hunting for it.
        open_scratch_action = QAction("Open Scratch Folder", self)
        open_scratch_action.triggered.connect(self._on_open_scratch_folder)
        file_menu.addAction(open_scratch_action)

        # Bug report: "the skills folder ... is hidden quite well in a
        # normally invisible folder". Skills are plain Markdown the user is
        # expected to write and edit by hand, but ~/.aida is not visible in
        # Finder/Explorer by default — the same discoverability gap the
        # three entries above already close for the other hidden folders.
        # The Skills dialog (MCP Servers… ▸ Skills) has its own Open Folder
        # button next to the path, for whoever is already in there.
        open_skills_action = QAction("Open Skills Folder", self)
        open_skills_action.triggered.connect(self._on_open_skills_folder)
        file_menu.addAction(open_skills_action)

        # Bug report: users doing a long instrument-run analysis wanted a
        # clean, self-contained snapshot of the current conversation (not
        # the always-on background transcript this session already keeps
        # in the configured Records folder) to drop into e.g. an Obsidian
        # vault — see aida.persistence.recorder.export_transcript_to.
        export_conversation_action = QAction("Export Conversation As…", self)
        export_conversation_action.triggered.connect(self._on_export_current_conversation)
        file_menu.addAction(export_conversation_action)

        file_menu.addSeparator()

        # Moving a setup between machines (planning/completed/portability.md) used to
        # be file-by-file copying out of ~/.aida, with no way to tell which
        # of it was safe to hand to someone else — a real mcp.json here had
        # an API key sitting in plain text in a server's env block. These
        # two write and read a bundle that carries the configuration,
        # tokenizes the machine-specific paths, and never carries a secret.
        export_setup_action = QAction("Export Setup…", self)
        export_setup_action.triggered.connect(self._on_export_setup)
        file_menu.addAction(export_setup_action)

        import_setup_action = QAction("Import Setup…", self)
        import_setup_action.triggered.connect(self._on_import_setup)
        file_menu.addAction(import_setup_action)

        file_menu.addSeparator()

        # PLAN.md §1.3 / planning/completed/context_management.md §3.4: GUI parity
        # with the CLI's /compact — summarize older turns at a natural task
        # boundary rather than only ever compacting automatically mid-turn.
        # Retained on self (it used to be a bare local) so _on_turn_started/
        # _on_turn_finished can disable it: compaction replaces the whole
        # message list after awaiting a summarization round trip, which run
        # against a live turn discards whatever that turn appended in the
        # meantime. ChatSession refuses it outright now, but a menu item
        # that is simply greyed out is a better answer than one that can be
        # clicked only to report an error.
        self.compact_action = QAction("Compact Conversation", self)
        self.compact_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        self.compact_action.triggered.connect(self._on_compact_requested)
        file_menu.addAction(self.compact_action)

        # Phase 10: the other way a WorkflowConfig gets built, alongside
        # the Workflows… toolbar dialog's from-scratch Add — derives one
        # step per user message already in this conversation rather than
        # asking the user to retype prompts they already sent once.
        save_as_workflow_action = QAction("Save Conversation as Workflow…", self)
        save_as_workflow_action.triggered.connect(self._on_save_conversation_as_workflow)
        file_menu.addAction(save_as_workflow_action)

        # Bug report: "Left one is fixed width or hidden ... I cannot fit
        # this on smaller screens." Both side columns are now freely
        # resizable *and* collapsible by dragging their splitter handle —
        # which leaves one gap: a column dragged all the way shut has no
        # handle left that is easy to find. These are the way back, and the
        # way out of any layout that ended up unusable.
        view_menu = QMenu("&View", self.menuBar())
        self.menuBar().addMenu(view_menu)
        # Checkable rather than two "Show…"/"Hide…" pairs, so the menu also
        # *reports* the current layout; _sync_view_menu keeps the ticks
        # honest when the change came from a drag instead of from here.
        # Bound methods, not lambdas capturing ``self``: PySide connects a
        # bound method weakly, so the window stays collectable — a lambda
        # here kept a closed-over MainWindow alive past its test/teardown,
        # long enough for a queued startup_failed to reopen a modal on a
        # window nobody could see.
        self._column_actions: dict[int, QAction] = {}
        conversations_action = QAction("Conversations Column", self)
        conversations_action.setCheckable(True)
        conversations_action.setChecked(True)
        conversations_action.triggered.connect(self._on_toggle_conversations_column)
        view_menu.addAction(conversations_action)
        self._column_actions[CONVERSATIONS_COLUMN] = conversations_action

        session_action = QAction("Session Column", self)
        session_action.setCheckable(True)
        session_action.setChecked(True)
        session_action.triggered.connect(self._on_toggle_session_column)
        view_menu.addAction(session_action)
        self._column_actions[SESSION_COLUMN] = session_action

        view_menu.addSeparator()
        reset_widths_action = QAction("Reset Column Widths", self)
        reset_widths_action.triggered.connect(self._reset_column_widths)
        view_menu.addAction(reset_widths_action)

        view_menu.addSeparator()
        # Bug report: "there are so many tool calls, that I do not see the
        # other prior parts of the chat... my users at the beamline may not
        # be that interested and want relatively short version". Three
        # modes rather than a single on/off, because "readable" and
        # "invisible" are different asks — see
        # aida.ui.qt.tool_call_group. Exclusive and checkable, so the menu
        # also reports the current mode, same pattern as the column
        # toggles above.
        tool_calls_menu = QMenu("Tool Calls", view_menu)
        view_menu.addMenu(tool_calls_menu)
        self._tool_display_group = QActionGroup(self)
        self._tool_display_group.setExclusive(True)
        self._tool_display_actions: dict[str, QAction] = {}
        for mode, label in (
            ("hidden", "Hidden"),
            ("grouped", "Grouped"),
            ("expanded", "Expanded"),
        ):
            action = QAction(label, self)
            action.setCheckable(True)
            action.setData(mode)
            self._tool_display_group.addAction(action)
            tool_calls_menu.addAction(action)
            self._tool_display_actions[mode] = action
        # Bound method, not a lambda capturing self — see the column
        # toggles' comment above for why that matters here.
        self._tool_display_group.triggered.connect(self._on_tool_display_mode_chosen)

        # Bug report: "the order of items in the top bar is not intuitive
        # ... should all the others actually be moved to the menu bar at
        # the top where we have File and View menus? It would be much
        # cleaner for beamline operations and normal users." All seven
        # configuration dialogs that used to sit on the toolbar live here
        # now, grouped by what they configure: first the four objects a
        # session is built out of (a workspace picks a provider, an MCP
        # group and knowledge bases), then the two that run work without
        # anyone watching, then the app itself.
        configure_menu = QMenu("&Configure", self.menuBar())
        self.menuBar().addMenu(configure_menu)

        workspaces_action = QAction("Workspaces…", self)
        workspaces_action.triggered.connect(self.open_workspace_management_dialog)
        configure_menu.addAction(workspaces_action)

        # U2/U1: provider/embedding profiles and workspaces were previously
        # only editable by hand-editing providers.yaml/workspaces.yaml — the
        # two config objects everything else (a session, a workspace, a
        # knowledge base) ultimately depends on.
        providers_action = QAction("Providers…", self)
        providers_action.triggered.connect(self.open_profiles_dialog)
        configure_menu.addAction(providers_action)

        mcp_action = QAction("MCP Servers…", self)
        mcp_action.triggered.connect(self.open_mcp_management_dialog)
        configure_menu.addAction(mcp_action)

        knowledge_action = QAction("Knowledge Bases…", self)
        knowledge_action.triggered.connect(self.open_knowledge_management_dialog)
        configure_menu.addAction(knowledge_action)

        configure_menu.addSeparator()

        # Phase 10: same "nothing to start/stop in the active session"
        # reasoning WorkspaceManagementDialog's own docstring gives for why
        # it needs no bridge — a workflow is a stored document, not
        # something running in this session either.
        workflows_action = QAction("Workflows…", self)
        workflows_action.triggered.connect(self.open_workflow_management_dialog)
        configure_menu.addAction(workflows_action)

        # Schedules run against whichever workspace their workflow names,
        # independent of the interactive session too.
        schedules_action = QAction("Schedules…", self)
        schedules_action.triggered.connect(self.open_schedule_management_dialog)
        configure_menu.addAction(schedules_action)

        # Last, and deliberately without a separator above it. Qt's default
        # TextHeuristicRole moves any action whose text starts with
        # "Settings" into the application menu on macOS (AIDA ▸ Settings…,
        # ⌘, — exactly where a Mac user looks for it), so on that platform
        # this item is not in the Configure menu at all and a separator
        # here would be left dangling at the bottom of it. On Windows and
        # Linux the role resolves to nothing and the item stays put.
        settings_action = QAction("Settings…", self)
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
        settings_action.triggered.connect(self.open_settings_dialog)
        configure_menu.addAction(settings_action)

        help_menu = QMenu("&Help", self.menuBar())
        self.menuBar().addMenu(help_menu)
        docs_action = QAction("Documentation", self)
        docs_action.triggered.connect(self._on_open_documentation)
        help_menu.addAction(docs_action)

        about_action = QAction("About AIDA", self)
        about_action.triggered.connect(self._on_show_about)
        help_menu.addAction(about_action)

        # Two shortcut-only actions (Claude/ChatGPT-desktop-familiar), not
        # menu items — registered directly on the window (`self.addAction`)
        # rather than a QMenu, since there is nothing sensible to click.
        # Both are wired to a small wrapper method rather than the object
        # they act on directly: `self.bridge`/`self.input_box` don't exist
        # yet at this point in construction (`_build_menu_bar` runs first,
        # before either is built — see `__init__`/`_build_ui`), but a bound
        # method on `self` resolves its own attributes lazily, only when
        # actually triggered, by which point both exist.
        self.stop_action = QAction("Stop", self)
        self.stop_action.setShortcut(QKeySequence("Esc"))
        self.stop_action.setEnabled(False)  # enabled only while a turn is running
        self.stop_action.triggered.connect(self._on_stop_shortcut)
        self.addAction(self.stop_action)

        focus_input_action = QAction("Focus Input", self)
        focus_input_action.setShortcut(QKeySequence("Ctrl+L"))
        focus_input_action.triggered.connect(self._on_focus_input_shortcut)
        self.addAction(focus_input_action)

    def _on_stop_shortcut(self) -> None:
        if self.bridge.is_busy:
            self._on_cancel_requested()

    def _on_focus_input_shortcut(self) -> None:
        self.input_box.focus_input()

    def _on_new_window(self) -> None:
        """File ▸ New Window — start a second, independent AIDA GUI process.

        How the process is started lives in ``aida.ui.qt.new_window``; the
        child gets ``--new-window`` and places itself at 75% of the screen
        instead of on top of this one. Shared ~/.aida state (WAL database,
        config write locks, scheduler lock) needs nothing here.
        """
        error = spawn_new_window()
        if error is not None:
            QMessageBox.warning(self, "AIDA — New Window", plain_text_html(error))

    def _on_open_config_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(config_dir())))

    def _on_open_records_folder(self) -> None:
        QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(ensure_records_dir(self.settings.app.records_dir)))
        )

    def _on_open_conversation_folder(self) -> None:
        """Open the attachment folder for the current conversation.

        This deliberately uses the recorder's pure lookup and does not
        create an empty folder for a conversation with no attachments.
        """
        session = self.bridge.session
        recorder = session.recorder if session is not None else None
        if recorder is None:
            self.statusBar().showMessage("No conversation open yet.", 5000)
            return
        directory = recorder.attachments_dir()
        if not directory.is_dir():
            self.statusBar().showMessage("Nothing has been attached to this conversation.", 5000)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def _on_open_scratch_folder(self) -> None:
        QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(ensure_scratch_dir(self.settings.app.scratch_dir)))
        )

    def _on_open_skills_folder(self) -> None:
        # skills_dir() creates the folder if it is missing — which matters
        # here, since openUrl on a path that does not exist does nothing
        # and a fresh install has never written a skill.
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(skills_dir())))

    def _on_export_setup(self) -> None:
        from aida.portability import export_bundle, format_export
        from aida.ui.qt.portability_dialog import BundleReportDialog, ExportSetupDialog

        dialog = ExportSetupDialog(self, default_dir=Path.home())
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        destination = dialog.destination()
        try:
            result = export_bundle(destination, include_personal=dialog.include_personal())
        except OSError as exc:
            QMessageBox.warning(
                self, "Export Setup", plain_text_html(f"Could not write {destination}:\n{exc}")
            )
            return
        BundleReportDialog("Setup Exported", format_export(result), self).exec()

    def _prompt_export_destination(self) -> tuple[str, str] | None:
        """The dialog half of both "Export Conversation As…" entry points,
        shared because it never touches a recorder — only *how* the actual
        write happens differs between them (see the two call sites): the
        active session's recorder must be driven from the bridge's
        background loop thread that owns its SQLite connection
        (``ChatBridge.export_conversation``), while a past conversation's
        freshly-built ``ConversationRecorder`` can be used directly, right
        here on the Qt thread, since nothing else is using it.

        Returns ``(destination, tool_result_mode)``, or ``None`` if the
        dialog was cancelled or no destination was given."""
        from aida.ui.qt.export_conversation_dialog import ExportConversationDialog

        default_destination = str(ensure_records_dir(self.settings.app.records_dir))
        dialog = ExportConversationDialog(
            default_destination=default_destination,
            default_tool_result_mode=self.settings.app.transcript_tool_results,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        destination = dialog.destination()
        if not destination:
            QMessageBox.warning(self, "Export Conversation", "Choose a destination folder.")
            return None
        return destination, dialog.tool_result_mode()

    def _on_export_current_conversation(self) -> None:
        """File → Export Conversation As…, for the *active* session.

        Bug report: this used to call ``session.recorder.export_transcript_to``
        directly here on the Qt thread, which raised ``sqlite3.
        ProgrammingError: SQLite objects created in a thread can only be
        used in that same thread`` — the recorder's ``ConversationStore``
        connection was created on ``ChatBridge``'s background
        ``AsyncLoopThread`` (inside ``_start``/``start_session``), not the
        Qt thread this menu action runs on. The actual write is now
        dispatched onto that same loop thread via
        ``ChatBridge.export_conversation``; the result comes back via its
        ``conversation_export_finished``/``_failed`` signals, wired in
        ``_wire_bridge_signals``.
        """
        session = self.bridge.session
        if session is None or session.recorder is None:
            self.statusBar().showMessage("No conversation open yet.", 5000)
            return
        prompt = self._prompt_export_destination()
        if prompt is None:
            return
        destination, tool_result_mode = prompt
        self.statusBar().showMessage("Exporting conversation…")
        self.bridge.export_conversation(destination, tool_result_mode)

    def _on_conversation_export_finished(self, path: str) -> None:
        self.statusBar().clearMessage()
        QMessageBox.information(
            self, "Conversation Exported", plain_text_html(f"Exported transcript to:\n{path}")
        )

    def _on_conversation_export_failed(self, message: str) -> None:
        self.statusBar().clearMessage()
        QMessageBox.warning(self, "Export Conversation", plain_text_html(message))

    def _on_export_requested(self, conversation_id: str) -> None:
        """Sidebar context menu's "Export…" for a past conversation — builds
        a ``resume=True`` recorder the same way
        ``aida.cli.conversations.cmd_export`` does, purely to reach
        ``export_transcript_to``; this never opens/resumes the chat. Safe to
        call directly on the Qt thread (unlike the active-session path
        above): this ``ConversationStore`` is freshly opened right here and
        used nowhere else, so it never crosses threads."""
        from aida.artifacts.store import ArtifactStore
        from aida.persistence.recorder import ConversationNotFoundError

        prompt = self._prompt_export_destination()
        if prompt is None:
            return
        destination, tool_result_mode = prompt

        with ConversationStore() as store:
            try:
                recorder = ConversationRecorder(
                    store,
                    ArtifactStore(),
                    ensure_records_dir(self.settings.app.records_dir),
                    conversation_id=conversation_id,
                    resume=True,
                    transcript_tool_results=self.settings.app.transcript_tool_results,
                )
            except ConversationNotFoundError as exc:
                QMessageBox.warning(self, "Export Conversation", plain_text_html(str(exc)))
                return
            try:
                path = recorder.export_transcript_to(
                    Path(destination), tool_result_mode=tool_result_mode
                )
            except OSError as exc:
                QMessageBox.warning(
                    self,
                    "Export Conversation",
                    plain_text_html(f"Could not write to {destination}:\n{exc}"),
                )
                return
        QMessageBox.information(
            self, "Conversation Exported", plain_text_html(f"Exported transcript to:\n{path}")
        )

    def _on_import_setup(self) -> None:
        """Import a bundle, then reload — an import rewrites the very config
        files this window is holding in ``self.settings``, so anything it
        added would otherwise stay invisible until the next launch."""
        from aida.portability import BundleError, format_import, import_bundle
        from aida.ui.qt.portability_dialog import BundleReportDialog, ImportSetupDialog

        dialog = ImportSetupDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        source = dialog.source()
        if not source.name:
            return
        try:
            report = import_bundle(
                source,
                conflict=dialog.conflict(),
                apply_app_settings=dialog.apply_app_settings(),
                select=dialog.selection(),
                path_overrides=dialog.path_overrides(),
            )
        except (BundleError, OSError) as exc:
            QMessageBox.warning(self, "Import Setup", plain_text_html(str(exc)))
            return
        # Mutate the existing Settings in place rather than rebinding it:
        # other objects (the bridge, the panels) hold a reference to the same
        # instance, and swapping only MainWindow's attribute would leave them
        # reading the pre-import config.
        fresh = load_settings()
        self.settings.app = fresh.app
        self.settings.providers = fresh.providers
        self.settings.workspaces = fresh.workspaces
        self.settings.mcp = fresh.mcp
        self.settings.knowledge = fresh.knowledge
        self.settings.schedules = fresh.schedules
        self._refresh_profile_selector()
        self._refresh_workspace_selector()
        self._refresh_mcp_panel()
        BundleReportDialog("Setup Imported", format_import(report), self).exec()

    def _on_compact_requested(self) -> None:
        """ "Compact Conversation" File-menu action — see
        ChatBridge.compact_context's docstring for why success reuses the
        normal event_received path (same status-bar/context-label handling
        as an automatic mid-turn compaction) while only the "nothing
        happened" outcomes get their own status-bar message here."""
        self.statusBar().showMessage("Compacting conversation…")
        self.bridge.compact_context()

    def _on_compaction_failed(self, message: str) -> None:
        self.statusBar().showMessage(message, 8000)

    def _on_open_documentation(self) -> None:
        """Open the docs home page on Read the Docs in the system browser.

        Deliberately the hosted site rather than the `docs/` folder of
        whatever is installed locally: a `pip install` does not ship the
        docs, and a user who cloned months ago would be reading a stale
        tree while believing it current. `docs_url()` picks `stable` for a
        release and `latest` for a dev or pre-release version.
        """
        QDesktopServices.openUrl(QUrl(docs_url()))

    def _on_show_about(self) -> None:
        QMessageBox.about(
            self,
            "About AIDA",
            f"AIDA — AI Data Assistant\nVersion {AIDA_VERSION}\n\n"
            "A local scientific agent workbench.\n\n"
            "https://github.com/jilavsky/aida\n"
            f"Documentation: {docs_url()}",
        )

    def _wire_ui_signals(self) -> None:
        self.input_box.send_requested.connect(self._on_send_requested)
        self.input_box.folder_dropped.connect(self._on_folder_dropped)
        self.sidebar.resume_requested.connect(self._on_resume_requested)
        self.sidebar.delete_requested.connect(self._on_delete_requested)
        self.sidebar.delete_many_requested.connect(self._on_delete_many_requested)
        self.sidebar.move_to_user_requested.connect(self._on_move_conversations_to_user)
        self.sidebar.pin_requested.connect(self._on_pin_conversations_requested)
        self.sidebar.archive_requested.connect(self._on_archive_conversations_requested)
        self.sidebar.cleanup_requested.connect(self._on_cleanup_requested)
        self.sidebar.rename_requested.connect(self._on_rename_requested)
        self.sidebar.export_requested.connect(self._on_export_requested)
        self._pending_content_search = ""
        self._content_search_timer = QTimer(self)
        self._content_search_timer.setSingleShot(True)
        self._content_search_timer.timeout.connect(self._run_conversation_content_search)
        self.sidebar.search_query_changed.connect(self._on_conversations_search_query_changed)
        self.conversation_header.rename_requested.connect(self._on_header_rename_requested)
        self.chat_panel.code_editor_requested.connect(self._on_code_editor_requested)
        self.chat_panel.open_in_code_editor_requested.connect(
            self._on_open_in_code_editor_requested
        )
        self.chat_panel.continue_requested.connect(self._on_continue_requested)
        # A file dropped on the transcript attaches exactly as one dropped
        # on the prompt box does — the transcript is where people look
        # while they work, so it is where they aim. The InputBox owns what
        # an attachment *is*; the transcript only reports the drop.
        self.chat_panel.urls_dropped.connect(self.input_box.accept_dropped_urls)
        self.workspace_selector.workspace_changed.connect(self._on_workspace_changed)
        self.profile_selector.profile_changed.connect(self._on_profile_changed)
        self.folder_display.source_folders_changed.connect(self._on_source_folders_changed)
        self.folder_display.target_folder_changed.connect(self._on_target_folder_changed)
        self.folder_display.save_to_workspace_requested.connect(self._on_save_folders_to_workspace)
        self.security_panel.safety_mode_changed.connect(self._on_safety_mode_changed)
        self.security_panel.scripting_enabled_changed.connect(self._on_scripting_enabled_changed)
        self.security_panel.command_allowlist_changed.connect(self._on_command_allowlist_changed)
        self.security_panel.python_interpreter_changed.connect(self._on_python_interpreter_changed)
        self.security_panel.save_to_workspace_requested.connect(self._on_save_folders_to_workspace)
        self.knowledge_panel.update_requested.connect(
            lambda name: self._on_kb_ingest_requested(name, rebuild=False)
        )
        self.knowledge_panel.rebuild_requested.connect(
            lambda name: self._on_kb_ingest_requested(name, rebuild=True)
        )
        self.knowledge_panel.manage_requested.connect(self.open_knowledge_management_dialog)
        self.knowledge_panel.cancel_requested.connect(self._on_kb_cancel_requested)
        self.mcp_panel.manage_requested.connect(self.open_mcp_management_dialog)
        self.mcp_panel.server_start_requested.connect(self._on_mcp_server_start_requested)
        self.mcp_panel.server_stop_requested.connect(self._on_mcp_server_stop_requested)
        self.mcp_panel.server_restart_requested.connect(self._on_mcp_server_restart_requested)
        self.mcp_panel.server_details_requested.connect(
            lambda name, tab: self.open_mcp_management_dialog(server=name, tab=tab)
        )
        self.skills_panel.skills_changed.connect(self._on_skills_changed)
        self.skills_panel.reload_requested.connect(self._on_skills_reload_requested)
        self.skills_panel.save_to_workspace_requested.connect(self._on_save_skills_to_workspace)
        self.quick_tasks_panel.task_selected.connect(self._on_quick_task_selected)
        self.quick_tasks_panel.tasks_changed.connect(self._on_quick_tasks_changed)
        self.notes_panel.notes_changed.connect(self._on_notes_changed)
        # Phase 10: typing counts as activity for the scheduler's quiet
        # period, and half-written text blocks a scheduled run outright —
        # a job must never start in the middle of the user composing a
        # prompt.
        self.input_box.text_changed.connect(self._on_input_text_changed)

    def _on_input_text_changed(self) -> None:
        self._note_user_activity()
        self.scheduler_bridge.activity.has_unsent_text = bool(self.input_box.text().strip())

    def _note_user_activity(self) -> None:
        """Called on every signal meaning "the user is still working", to
        restart the scheduler's quiet period. Writes into the *bridge's*
        plain state object rather than storing anything on the window: the
        background loop reads it, and must never hold a reference to a
        widget it can outlive (see ``UserActivityState``)."""
        self.scheduler_bridge.activity.note_activity()

    def _wire_bridge_signals(self) -> None:
        # Every connection here must have *this window* as the receiver, so
        # that _unwire_bridge_signals' single `bridge.disconnect(self)` can
        # actually undo all of them. Two shapes used to slip through: a
        # connection whose receiver is a child widget
        # (`event_received -> self.chat_panel.handle_event` — receiver is
        # the chat panel, not the window) and a bare lambda (no receiver at
        # all). Both survived "retiring" a bridge, so a superseded session's
        # remaining events rendered into the *new* chat panel and flipped
        # the new input box's busy state. Plain bound methods on self keep
        # the receiver correct by construction.
        self.bridge.session_ready.connect(self._on_session_ready)
        self.bridge.startup_mcp_waiting.connect(self._on_startup_mcp_waiting)
        self.bridge.kb_ingest_finished.connect(self._on_kb_ingest_finished)
        self.bridge.kb_ingest_failed.connect(self._on_kb_ingest_failed)
        self.bridge.kb_ingest_progress.connect(self._on_kb_ingest_progress)
        self.bridge.kb_ingest_cancelled.connect(self._on_kb_ingest_cancelled)
        self.bridge.startup_failed.connect(self._on_startup_failed)
        self.bridge.event_received.connect(self._on_event_received)
        self.bridge.turn_started.connect(self._on_turn_started)
        self.bridge.turn_finished.connect(self._on_turn_finished)
        self.bridge.turn_finished.connect(self._update_usage_label)
        self.bridge.turn_finished.connect(self._update_context_label)
        self.bridge.turn_failed.connect(self._on_turn_failed)
        self.bridge.confirmation_requested.connect(self._on_confirmation_requested)
        self.bridge.profile_switched.connect(self._on_profile_switched)
        self.bridge.profile_switch_failed.connect(self._on_profile_switch_failed)
        self.bridge.compaction_failed.connect(self._on_compaction_failed)
        self._mcp_starting.clear()
        self._end_startup_wait()
        self.bridge.mcp_server_status_changed.connect(self._on_mcp_server_status_changed)
        self.bridge.mcp_server_starting.connect(self._on_mcp_server_starting)
        self.bridge.mcp_server_start_finished.connect(self._on_mcp_server_start_finished)
        self.bridge.mcp_server_action_failed.connect(self._on_mcp_server_action_failed)
        self.bridge.workspace_folders_applied.connect(self._on_workspace_folders_applied)
        self.bridge.workspace_folders_apply_failed.connect(self._on_workspace_folders_apply_failed)
        self.bridge.security_settings_applied.connect(self._on_workspace_folders_applied)
        self.bridge.security_settings_apply_failed.connect(self._on_security_settings_apply_failed)
        self.bridge.global_folders_applied.connect(self._on_global_folders_applied)
        self.bridge.global_folders_apply_failed.connect(self._on_global_folders_apply_failed)
        self.bridge.skills_applied.connect(self._on_skills_applied)
        self.bridge.skills_apply_failed.connect(self._on_skills_apply_failed)
        self.bridge.conversation_export_finished.connect(self._on_conversation_export_finished)
        self.bridge.conversation_export_failed.connect(self._on_conversation_export_failed)
        self.input_box.cancel_requested.connect(self._on_cancel_requested)
        self.profile_selector.profile_changed.connect(self.bridge.switch_profile)

    def _on_event_received(self, event: object) -> None:
        """Forward one ``AgentEvent`` to the chat panel.

        Deliberately a method on the window rather than
        ``bridge.event_received.connect(self.chat_panel.handle_event)``:
        that connection's receiver is the *chat panel*, so
        ``bridge.disconnect(self)`` never dropped it and a retired bridge
        kept painting into the live panel. See ``_wire_bridge_signals``."""
        if isinstance(event, ContextTrimmed):
            # The status bar, not the transcript: routine trimming should not
            # interrupt the chat. Also fires for a manual "Compact
            # Conversation" (ChatBridge.compact_context re-emits the event).
            # Only "can't get under budget" is worth a banner in the chat,
            # because the next request may be refused.
            if event.summarized:
                prefix = "Context compacted"
            elif event.dropped_turns:
                prefix = "Context trimmed"
            else:
                prefix = "Context"
            self.statusBar().showMessage(
                f"{prefix}: {event.describe()}", 20000 if event.over_budget else 8000
            )
            if event.over_budget:
                self.chat_panel.add_warning_banner(
                    "The conversation is too large to compact further", [event.describe()]
                )
            self._update_context_label()
        elif isinstance(event, ConversationTitled):
            # The conversation just named itself from its own content
            # (aida.core.titling). Only ever emitted when the name
            # actually changed, so both the header and the sidebar row can
            # be refreshed unconditionally here. The status-bar line is
            # how the user learns the rename happened at all rather than
            # noticing the strip above the transcript quietly differ.
            self._update_conversation_header()
            self._refresh_conversations_sidebar()
            self.statusBar().showMessage(f"Conversation named: {event.title}", 5000)
        elif isinstance(event, ProviderRetrying):
            # A transient provider failure (Argo busy, overloaded, rate
            # limited) is being resent after a backoff — aida.providers.retry.
            # Without this the "Working…" label just keeps counting through
            # up to half a minute of waiting with no hint why. Status bar,
            # like ContextTrimmed: it is not an error, and if the retry
            # succeeds there is nothing for the transcript to keep.
            self.statusBar().showMessage(
                f"Provider busy ({event.message}) — retrying in {event.delay_seconds:.0f} s "
                f"(attempt {event.attempt + 1} of {event.max_attempts})",
                int((event.delay_seconds + 10) * 1000),
            )
        elif isinstance(event, ToolCallStarted):
            # Which tool is in flight, for the "Stopping…" label: a script
            # or command is ended at once, any other tool is waited for.
            self._running_tool_name = event.tool_name
        elif isinstance(event, ToolCallFinished):
            self._running_tool_name = None
        self.chat_panel.handle_event(event)

    def _on_cancel_requested(self) -> None:
        """Stop, from the button or from Esc.

        The turn ends at the next checkpoint rather than the instant this
        runs, which is why the acknowledgement matters: without it, pressing
        Stop produced no visible change at all and looked broken (user
        report, 2026-10). A model mid-answer stops within a token, and a
        running script or command is ended at once
        (``AgentLoop.cancel``); another tool call in flight (an MCP call,
        a file write) is the remaining wait, and the label names it.
        """
        self.bridge.cancel()
        tool = self._running_tool_name
        if tool in INTERRUPTIBLE_TOOLS:
            detail = f"ending {tool}"
        else:
            detail = f"waiting for {tool}" if tool else ""
        self.input_box.set_stopping(detail)
        self.stop_action.setEnabled(False)

    def _on_turn_started(self) -> None:
        self._running_tool_name = None
        self.input_box.set_busy(True)
        self._set_session_mutating(True)
        self.stop_action.setEnabled(True)
        self._usage_refresh_timer.start()
        self.scheduler_bridge.activity.turn_in_flight = True
        self._note_user_activity()

    def _on_turn_finished(self) -> None:
        self._running_tool_name = None
        self.input_box.set_busy(False)
        self.stop_action.setEnabled(False)
        self._set_session_mutating(False)
        self._usage_refresh_timer.stop()
        self._restore_undelivered_messages()
        self.scheduler_bridge.activity.turn_in_flight = False
        # The first turn is where the recorder derives the placeholder
        # title from the opening message, and there is no event for that —
        # a ConversationTitled only fires for a *model*-generated name.
        # Refreshing here is what puts a name in the header the moment the
        # conversation has one at all.
        self._update_conversation_header()
        # The sidebar lists a conversation only once it holds a message, so
        # a new chat first appears (with its open-here mark) after its
        # first turn. Refreshing only then, not after every turn, keeps the
        # list's scroll position and selection.
        conversation_id = self._active_conversation_id(self.bridge)
        if conversation_id is not None and not self.sidebar.knows_conversation(conversation_id):
            self._refresh_conversations_sidebar()
        # The quiet period the scheduler waits out is measured from here,
        # not from turn *start* — a ten-minute tool loop shouldn't count as
        # ten minutes of the user being idle.
        self._note_user_activity()

    def _show_startup_warnings(self, session) -> None:
        """Warnings ``start_session`` collected (skipped knowledge bases,
        MCP servers that failed to start, too many tools): one banner in
        the chat and a status-bar hint. Informational notices (folders
        created, tool counts) stay in the log; the MCP panel shows those."""
        warnings = [
            notice
            for notice in getattr(session, "startup_notices", [])
            if notice.level == "warning"
        ]
        if not warnings:
            return
        self.chat_panel.add_startup_notices([n.line for n in warnings])
        # Still starts with "Ready": that is the session's "started" signal
        # for anything reading the status bar.
        self.statusBar().showMessage(
            f"Ready — {session.profile_name} — {len(warnings)} startup warning(s), "
            "see the notice in the chat",
            10000,
        )

    def _set_session_mutating(self, busy: bool) -> None:
        """Enable/disable the controls that mutate session state from
        outside a turn.

        Only the input box used to be disabled while a turn ran, which left
        two live controls that rewrite the very state the turn is using: the
        profile selector (a switch closes the provider the running
        ``AgentLoop`` is streaming from) and Compact Conversation (its final
        slice assignment is computed before an awaited summarization call
        and would drop everything the turn appended during it).
        ``ChatSession`` enforces this itself as well — the CLI and any
        future caller never come through here — but disabling them is what
        stops a user reaching an error they cannot act on."""
        self.profile_selector.setEnabled(not busy)
        self.compact_action.setEnabled(not busy)

    def _restore_undelivered_messages(self) -> None:
        """Put queued text the turn never reached back in the input box.

        A turn that ends (or is stopped) a moment after the user hits Enter
        would otherwise swallow what they typed — it was accepted by the
        queue, never delivered, and nothing in the transcript would show it
        ever existed. Prepended to whatever is already in the box rather
        than replacing it, so a second interjection typed in the meantime
        survives too.
        """
        pending = self.bridge.take_undelivered_messages()
        if not pending:
            return
        existing = self.input_box.text().strip()
        restored = "\n\n".join([*pending, existing] if existing else pending)
        self.input_box.set_text(restored)
        self.statusBar().showMessage(
            "The turn ended before your queued message was sent — it's back in the input box", 8000
        )

    def _on_usage_refresh_tick(self) -> None:
        """Repaint the two status-bar totals mid-turn.

        Reads exactly what ``turn_finished`` reads, just sooner: the
        session's running token counters (updated on the loop thread as
        each ``UsageInfo`` arrives — ``ChatSession.send``) and its context
        estimate. Both are plain in-memory reads of data the loop thread
        only ever *appends* to, so a tick can at worst render a count that
        is one round trip stale, and the next tick corrects it. Nothing
        here touches the session's state, the provider, or the DB.
        """
        session = self.bridge.session
        if session is None:
            self._usage_refresh_timer.stop()
            return
        self._update_usage_label()
        self._update_context_label()

    def _unwire_bridge_signals(self, bridge: ChatBridge) -> None:
        """Undo ``_wire_bridge_signals`` for a bridge being retired, in both
        directions: ``bridge.disconnect(self)`` drops the bridge's own
        signals into this window — which now covers every one of them, see
        ``_wire_bridge_signals`` — and the two explicit calls drop the
        widget-to-bridge connections, where the *bridge* is the receiver and
        so isn't covered by that first call."""
        bridge.disconnect(self)
        self.input_box.cancel_requested.disconnect(self._on_cancel_requested)
        self.profile_selector.profile_changed.disconnect(bridge.switch_profile)

    # --- session lifecycle -----------------------------------------------

    def _on_startup_mcp_waiting(self, names: list[str]) -> None:
        if not names:
            self._end_startup_wait()
            self.statusBar().showMessage("Starting session…")
            self._refresh_mcp_panel()
            return
        if self._startup_wait_since is None:
            self._startup_wait_since = time.monotonic()
        self._mcp_startup_waiting = list(names)
        self._startup_wait_timer.start()
        self._show_startup_wait()
        self._refresh_mcp_panel()

    def _show_startup_wait(self) -> None:
        """Say which MCP servers a starting session waits for, and how long
        it has waited: a server that never answers holds startup until its
        timeout (30 s by default), and a silent window reads as a hang."""
        if not self._mcp_startup_waiting or self._startup_wait_since is None:
            return
        seconds = int(time.monotonic() - self._startup_wait_since)
        names = ", ".join(self._mcp_startup_waiting)
        noun = "server" if len(self._mcp_startup_waiting) == 1 else "servers"
        self.statusBar().showMessage(
            f"Starting session — waiting for MCP {noun} {names}… {seconds} s"
        )

    def _end_startup_wait(self) -> None:
        self._startup_wait_timer.stop()
        self._startup_wait_since = None
        self._mcp_startup_waiting = []

    def _on_session_ready(self) -> None:
        self._end_startup_wait()
        session = self.bridge.session
        if session is None:
            # Defensive: every handler here reads through self.bridge, so a
            # signal that arrives while the current bridge has no session
            # (a superseded bridge finishing its start, a test driving the
            # handler directly) used to raise AttributeError straight out of
            # a Qt slot — leaving the window stuck on "Starting session…"
            # with the sidebar, MCP panel and folder display never
            # refreshed. _restart_session now disconnects superseded
            # bridges, so this should be unreachable; it stays as a guard
            # because a crash in a Qt slot is silent to the user.
            self._logger.debug("session_ready with no active session — ignoring")
            return
        # A bridge retired mid-turn never emits turn_finished (ChatBridge
        # gates every emit on _closing), so stop the poll here too — a
        # session that has just become ready is idle by definition.
        self._usage_refresh_timer.stop()
        self.statusBar().showMessage(f"Ready — {session.profile_name}", 5000)
        if session.recorder is not None:
            self._load_resumed_history(session.recorder.conversation_id)
        self._show_startup_warnings(session)
        self._refresh_mcp_panel()
        self._refresh_folder_display()
        self._refresh_knowledge_panel()
        self._refresh_skills_panel()
        self._refresh_quick_tasks_panel()
        self._refresh_notes_panel()
        self._refresh_section_summaries()
        self._refresh_conversations_sidebar()
        self._update_conversation_header()
        # Bug report: "I restored prior session and have selected local AI
        # ... I suspect it must be using cloud (Argo)." Root cause:
        # _refresh_profile_selector() was previously only ever called once,
        # synchronously in __init__ *before* bridge.start()'s async session
        # construction had even resolved a profile — self.bridge.session
        # was still None at that point, so the dropdown fell back to
        # whichever profile sorts first alphabetically and was never
        # corrected once the real session became ready. The dropdown could
        # therefore show a profile that was never actually in use, for
        # every session (not just resumed ones).
        self._refresh_profile_selector()
        # Same bug, same fix, workspace side: __init__'s one-time
        # _refresh_workspace_selector() call (right after bridge.start())
        # also runs before start_session()'s async resolution of the actual
        # workspace has completed, so it always reads self.bridge.session
        # as None and the toolbar dropdown falls back to "(no workspace)" —
        # even though the session that finishes starting a moment later is
        # correctly using the real (e.g. last-used) workspace the whole
        # time. Unlike the profile selector, nothing ever refreshed this
        # dropdown again afterward for a normal startup/resume, so it was
        # stuck on "(no workspace)" for the rest of the session. Refreshing
        # here, once the session is actually ready, fixes it the same way.
        self._refresh_workspace_selector()
        self._save_last_session_selection()
        self._update_usage_label()
        self._update_context_label()

    def _update_usage_label(self) -> None:
        """Bug report: "Can we get cost estimate as I got to other tool?
        Or token use may be better... at this moment it is a black box."
        Reads ChatSession's own running totals (aida.cli.chat.ChatSession
        accumulates them from UsageInfo events in send()) rather than
        needing a dedicated ChatBridge signal — session is already reachable
        from the Qt thread. A fresh/history-only session with no usage yet
        just shows zeros rather than being left blank, so the label doesn't
        look broken.

        "Session total:" (PLAN.md §1.3, context_management.md §3.5) — was
        just "Tokens:" until the fullness label below existed alongside it;
        renamed so the two ("the whole session so far" vs. "how full is
        the window right now") can never be confused with each other."""
        session = self.bridge.session
        if session is None:
            self._usage_label.setText("")
            return
        # B2: priced at the active profile's own rate when it has one, same
        # fallback-to-default behavior as the CLI's session-total line.
        cost = estimate_cost_usd(
            session.total_input_tokens,
            session.total_output_tokens,
            input_usd_per_million=session.profile.usd_per_m_input,
            output_usd_per_million=session.profile.usd_per_m_output,
        )
        self._usage_label.setText(
            f"Session total: {session.total_input_tokens:,} in / {session.total_output_tokens:,} out "
            f"(~${cost:.3f} est.)"
        )

    def _update_context_label(self) -> None:
        """PLAN.md §1.3, context_management.md §3.5: fullness ("how close
        to the wall am I"), not the ever-growing cumulative total
        ``_update_usage_label`` shows — reads ``ChatSession.context_fullness()``
        so this can never disagree with the number that actually drives
        trimming/compaction. Refreshed after every turn and after any
        compaction (automatic or manual — see ``_on_event_received``)."""
        session = self.bridge.session
        if session is None:
            self._context_label.setText("")
            return
        used, budget = session.context_fullness()
        if not budget:
            self._context_label.setText("Context: trimming disabled")
            return
        pct = round(100 * used / budget)
        self._context_label.setText(f"Context: {used // 1000:,}k / {budget // 1000:,}k ({pct}%)")

    def _save_last_session_selection(self) -> None:
        """ "App does not seem to open with last set of settings": persists
        the now-active workspace/profile to ``AppConfig`` every time a
        session actually starts, so the *next* launch of ``aida-gui`` (with
        no --workspace/--profile flag — see ``aida.ui.qt.app.main``) reopens
        the same one instead of landing on "No profile given". Saved
        immediately rather than only on window close, so it survives a
        crash or a force-quit."""
        session = self.bridge.session
        if session is None:
            return
        workspace_name = session.recorder.workspace_name if session.recorder else None
        self.settings.app.last_workspace_name = workspace_name
        self.settings.app.last_profile_name = session.profile_name
        self._save_app_fields("last_workspace_name", "last_profile_name")

    def _save_app_fields(self, *names: str) -> None:
        """Write these fields of ``self.settings.app`` to config.yaml, over
        what the file holds now (``update_app_config``), so this window's
        bookkeeping never overwrites what another AIDA window saved. A
        failed write is logged: it is bookkeeping, not the user's work."""
        changes = {name: getattr(self.settings.app, name) for name in names}
        try:
            self.config_store.update_app(changes)
        except (ConfigFileError, ConfigLockTimeoutError, OSError) as exc:
            self._logger.warning("could not save %s to config.yaml: %s", ", ".join(names), exc)

    def _on_dialog_size_recorded(self, key: str, size: list[int]) -> None:
        self._pending_dialog_sizes[key] = list(size)
        self._dialog_size_timer.start()

    def _flush_dialog_sizes(self) -> None:
        """Write the dialog sizes recorded since the last flush, as entries
        merged into the file's ``dialog_sizes``."""
        if not self._pending_dialog_sizes:
            return
        pending, self._pending_dialog_sizes = self._pending_dialog_sizes, {}
        try:
            self.config_store.update_app(dict_entries={"dialog_sizes": pending})
        except (ConfigFileError, ConfigLockTimeoutError, OSError) as exc:
            self._logger.warning("could not save dialog sizes to config.yaml: %s", exc)

    def _load_resumed_history(self, conversation_id: str) -> None:
        """Acceptance criterion "resume yesterday's conversation... images
        still display": ``ChatPanel.load_history`` only knows about
        ``Message``s (the provider-facing wire type), not artifacts, so
        this queries the DB directly for both — the messages paired with
        their ``seq`` and the conversation's ``ArtifactRecord``s grouped by
        the ``seq`` they were recorded at (U6(b)) — and hands both to
        ``ChatPanel.load_history`` to interleave. Artifacts with no seq
        (recorded before U6(b) added the column, or any future caller that
        doesn't know it) are appended after the whole transcript instead,
        same as v1's behavior."""
        with ConversationStore() as store:
            rows = store.load_messages_with_seq(conversation_id)
            records: list[ArtifactRecord] = store.load_artifacts(conversation_id)

        artifacts_by_seq: dict[int, list[ArtifactRecord]] = {}
        undated_records: list[ArtifactRecord] = []
        for record in records:
            if record.seq is None:
                undated_records.append(record)
            else:
                artifacts_by_seq.setdefault(record.seq, []).append(record)

        non_system = [(seq, message) for seq, message in rows if message.role != "system"]
        if non_system:
            seqs = [seq for seq, _ in non_system]
            messages = [message for _, message in non_system]
            self.chat_panel.load_history(messages, seqs=seqs, artifacts_by_seq=artifacts_by_seq)

        for record in undated_records:
            widget = self.chat_panel.artifact_widget_for(record)
            if widget is not None:
                self.chat_panel.add_artifact_widget(widget)

    def _on_startup_failed(self, message: str) -> None:
        self._end_startup_wait()
        self._refresh_mcp_panel()
        self._refresh_folder_display()  # no chat: empty panels, enabled again
        self.statusBar().showMessage("Startup failed", 5000)
        # U4: the single most common startup failure — a genuine first run,
        # nothing configured yet — used to land on a bare "No profile
        # given" critical dialog with no path forward short of a text
        # editor. Any *other* startup failure (unknown workspace, a typo'd
        # --mcp name, a broken resume) still gets the plain critical dialog
        # — those aren't "you haven't set anything up yet", they're "you
        # configured something and it's wrong", which the onboarding panel
        # doesn't help with.
        if not self.settings.providers.profiles:
            self._show_onboarding()
            return
        QMessageBox.critical(self, "Could Not Start Session", plain_text_html(message))

    def _show_onboarding(self) -> None:
        dialog = OnboardingDialog(self.settings, self.bridge, skills_dir(), self)
        dialog.exec()
        self._refresh_profile_selector()
        self._refresh_workspace_selector()
        if self.settings.providers.profiles:
            # At least one profile now exists (added during onboarding) —
            # retry starting a session instead of leaving the user staring
            # at a window with no active chat and no obvious next step.
            last_profile = self.settings.app.last_profile_name
            profile_name = (
                last_profile
                if last_profile in self.settings.providers.profiles
                else sorted(self.settings.providers.profiles, key=str.casefold)[0]
            )
            last_workspace = self.settings.app.last_workspace_name
            workspace_name = (
                last_workspace if last_workspace in self.settings.workspaces.workspaces else None
            )
            self._restart_session(
                workspace_name=workspace_name,
                profile_name=profile_name,
                resume_conversation_id=None,
            )

    def _on_turn_failed(self, message: str) -> None:
        QMessageBox.warning(self, "Turn Failed", plain_text_html(message))

    def _ask_confirmation(self, request) -> ConfirmAnswer:
        """Builds and runs the actual confirmation dialog — split out from
        ``_on_confirmation_requested`` so tests can patch this one method.

        The remember button only appears when the request can be remembered
        (``request.remember_scope`` set and ``request.action`` in
        ``REMEMBERABLE_ACTIONS`` — never for ``fetch_url``, which must always
        ask). A shell command shows the command in fixed-width text with
        its folder and the reason it asks on lines of their own; in a
        workspace chat it also gets "Always Allow…", which adds an editable
        pattern for it to the workspace's allowed commands (cancelling that
        shows the confirmation again). Not for a command run outside the
        workspace's folders, or one naming a path outside them: no pattern
        stops those from asking. An MCP
        tool call with its arguments gets ``ToolCallConfirmDialog``."""
        if request.action == "tool_call" and request.arguments is not None:
            # A tool marked "confirm before run": its arguments, one per row.
            return ToolCallConfirmDialog(
                request,
                rememberable=request.remember_scope is not None
                and request.action in REMEMBERABLE_ACTIONS,
                parent=self,
            ).ask()
        is_command = request.action == "execute"
        while True:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            if is_command:
                box.setWindowTitle("Run Command?")
                box.setTextFormat(Qt.TextFormat.RichText)
                box.setText(_command_confirmation_html(request))
            else:
                box.setWindowTitle("Confirm Action")
                # The detail holds the model's tool arguments and file names:
                # rendered as HTML, a tag in them could hide what is approved.
                box.setTextFormat(Qt.TextFormat.PlainText)
                box.setText(request.detail)
            deny_button = box.addButton("Deny", QMessageBox.ButtonRole.RejectRole)
            allow_button = box.addButton("Allow", QMessageBox.ButtonRole.YesRole)
            remember_button = None
            if request.remember_scope is not None and request.action in REMEMBERABLE_ACTIONS:
                # A command approval is remembered for its working folder, not
                # for the command text (SafetyGuard.authorize_execute), so the
                # button says what it covers.
                if is_command:
                    remember_button = box.addButton(
                        "Allow in This Folder", QMessageBox.ButtonRole.YesRole
                    )
                    remember_button.setToolTip(
                        "Run this and any other command in this folder without asking, "
                        "until this chat ends."
                    )
                else:
                    remember_button = box.addButton(
                        "Allow for This Chat", QMessageBox.ButtonRole.YesRole
                    )
            always_button = None
            if (
                is_command
                and self._current_workspace_config is not None
                and request.reason not in ("outside_folders", "path_outside")
            ):
                always_button = box.addButton("Always Allow…", QMessageBox.ButtonRole.YesRole)
                always_button.setToolTip(
                    "Add this command to the workspace's allowed commands, so it never asks again."
                )
            box.setDefaultButton(deny_button)
            box.exec()
            clicked = box.clickedButton()
            if always_button is not None and clicked is always_button:
                pattern = self._ask_always_allow_pattern(request.path)
                if pattern is None:
                    continue  # cancelled: ask the original question again
                self._always_allow_command(pattern)
                return ConfirmAnswer.ALLOW_ONCE
            if remember_button is not None and clicked is remember_button:
                return ConfirmAnswer.ALLOW_FOR_CHAT
            if clicked is allow_button:
                return ConfirmAnswer.ALLOW_ONCE
            return ConfirmAnswer.DENY

    def _ask_always_allow_pattern(self, command: str) -> str | None:
        """The pattern to add for ``command``, edited by the user, or None
        when they cancel."""
        name = self._current_workspace_config.name if self._current_workspace_config else ""
        pattern = suggest_pattern(command)
        while True:
            pattern, ok = QInputDialog.getText(
                self,
                "Always Allow Command",
                f"Add this pattern to the allowed commands of workspace {name}.\n"
                "A trailing * accepts any further arguments. Commands run outside the "
                "workspace folders still ask.",
                text=pattern,
            )
            pattern = pattern.strip()
            if not ok or not pattern:
                return None
            warning = wildcard_pattern_warning(pattern)
            if warning is None:
                return pattern
            answer = QMessageBox.warning(
                self,
                "Broad Command Pattern",
                plain_text_html(f"{warning}\n\nAllow it anyway?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                return pattern
            # No: back to the pattern box, to narrow it.

    def _on_confirmation_requested(self, request, future) -> None:
        """Handles ``ChatBridge.confirmation_requested`` (Phase 6; tri-state
        in Phase 11): shows a real modal dialog for a ``SafetyGuard``
        confirmation and resolves the paired ``concurrent.futures.Future``
        with a ``ConfirmAnswer``, unblocking the background asyncio
        thread's ``await`` in ``ChatBridge._confirm_interactive``. A plain
        ``concurrent.futures.Future`` is safe to resolve from this (the Qt)
        thread — see that method's docstring."""
        future.set_result(self._ask_confirmation(request))

    def _on_send_requested(self, text: str) -> None:
        if self.bridge.is_busy:
            self._queue_message_for_running_turn(text)
            return
        attachments = self.input_box.attached_paths()
        self.input_box.clear_attachments()
        self.chat_panel.add_user_message(text)
        try:
            outgoing, failures, images, texts = self._augment_with_attachments(text, attachments)
        except Exception as exc:  # noqa: BLE001 - belt-and-suspenders: see _read_attachment_for_model's
            # docstring for the real bug this whole two-layer defense is
            # guarding against — a send must never silently vanish.
            self._logger.error(
                "unexpected error augmenting message with attachments %r: %s", attachments, exc
            )
            QMessageBox.warning(
                self,
                "Attachment Not Sent",
                plain_text_html(f"Could not prepare the message to send:\n\n{exc}"),
            )
            return
        if failures:
            names = ", ".join(Path(p).name for p in failures)
            self.statusBar().showMessage(
                f"Could not read attachment(s): {names} — see chat for details", 8000
            )
        # `attachments` are the paths the person actually picked, which is
        # exactly the set that should be kept — a file the *agent* opens
        # with read_file is not copied anywhere (aida.documents.attachments
        # explains why). Failed reads are excluded: there is nothing worth
        # keeping a copy of, and the message already says so.
        kept = [path for path in attachments if path not in failures]
        self.bridge.send(
            outgoing,
            images=images,
            attachment_paths=kept,
            attachment_texts={path: texts[path] for path in kept if path in texts},
        )
        if kept:
            names = ", ".join(Path(path).name for path in kept)
            message = f"Attached {names} — copied into this conversation's folder"
            scanned = [
                Path(path).name for path in kept if SCANNED_ATTACHMENT_MARKER in texts.get(path, "")
            ]
            if scanned:
                message += self._scanned_attachment_hint(scanned)
            # Bug report: attaching an image to a profile with vision
            # disabled silently sent only the text placeholder — the model
            # then answered "I can't see images" with nothing in the GUI
            # explaining why. `images` is only non-empty when at least one
            # attachment actually was an image (see
            # `_augment_with_attachments`), so this fires exactly when a
            # human would otherwise be left guessing.
            if images and not self._active_profile_supports_vision():
                message += (
                    " — this profile has vision disabled: the image will be described, not "
                    "seen; enable 'Supports vision' in Providers… to let the model see it"
                )
            self.statusBar().showMessage(message, 8000)

    def _queue_message_for_running_turn(self, text: str) -> None:
        """Send pressed while a turn is running: hand the text to that turn
        instead of starting a new one.

        User request: "when agent is working, user has no chance for input
        to the process ... so I can tell agent what I forgot." The agent
        loop delivers it at its next round trip and emits
        ``SteeringMessageDelivered``, which is what puts it in the
        transcript — so nothing is rendered here beyond a status-bar
        acknowledgement. Showing it as sent immediately would be a lie: the
        model has not seen it yet, and a turn that ends first never will
        (``_on_turn_finished`` hands anything undelivered back to the input
        box).

        Attachments are deliberately not part of an interjection: reading
        files and attaching image pixels belongs to ``_augment_with_
        attachments`` on a real send, and half-attaching them here would be
        worse than saying so plainly.
        """
        if not self.bridge.queue_user_message(text):
            # Lost the race with turn_finished — send it as a normal turn.
            self.input_box.set_text(text)
            self._on_send_requested(text)
            return
        if self.input_box.attached_paths():
            self.statusBar().showMessage(
                "Queued for the running turn — attachments stay pending until the turn ends", 8000
            )
        else:
            self.statusBar().showMessage("Queued — the agent sees this at its next step", 5000)

    def _active_profile_supports_vision(self) -> bool:
        """Whether the currently running session's profile has
        ``supports_vision`` on — ``True`` (assume vision is fine) when no
        session/profile is resolvable yet, since there is nothing concrete
        to warn about in that case."""
        session = self.bridge.session
        if session is None or session.profile is None:
            return True
        return bool(session.profile.supports_vision)

    def _augment_with_attachments(
        self, text: str, attachments: list[str]
    ) -> tuple[str, list[str], list[ImageRef], dict[str, str]]:
        """Drag & drop onto the chat -- "included in the next sent message"
        (PLAN.md Phase 6): each attached path's content is read directly via
        ``aida.documents.readers`` (dispatched by extension, same as the
        agent's own ``read_file``/document tools) and appended to the
        outgoing message text, so the model sees it without needing to call
        a tool itself. Deliberately *not* run through ``SafetyGuard`` — these
        are files the human explicitly picked via a native file dialog or
        drag-and-drop from their own machine, not a path the agent is
        choosing to access on its own; the safety model gates the agent's
        own filesystem actions (PLAN.md's "always-confirm-outside-allowed"
        rule), not a human manually attaching a file they already have
        access to.

        An attached image (B1) gets both: the same text placeholder every
        artifact type gets (so it's referenced in the message even when
        vision isn't active for the current profile), *and* an ``ImageRef``
        in the returned list so ``ChatSession.send`` can attach its actual
        pixels — whether that happens at all still depends on the active
        profile's ``supports_vision``, decided at translation time
        (``aida.providers.vision``), not here.

        Returns ``(message_text, failed_paths, images)`` — a failed read
        still gets an inline "could not read" note in the message (so both
        the human and the model see it plainly) rather than being silently
        dropped or aborting the whole send; ``failed_paths`` is just so the
        caller can also flag it in the status bar without re-parsing the
        text."""
        if not attachments:
            return text, [], [], {}
        from aida.documents.readers import is_image_path

        sections = [text] if text else []
        failures: list[str] = []
        images: list[ImageRef] = []
        # Kept per file so the conversation's attachments folder can hold
        # the extracted text beside the document — the folder then shows
        # what the model actually received, not only the file it came from.
        texts: dict[str, str] = {}
        for path in attachments:
            rendered, ok = self._read_attachment_for_model(path)
            sections.append(rendered)
            if not ok:
                failures.append(path)
                continue
            texts[path] = rendered
            if is_image_path(path):
                images.append(ImageRef(path=path))
        return "\n\n".join(sections), failures, images, texts

    def _read_attachment_for_model(self, path: str) -> tuple[str, bool]:
        """Returns ``(rendered_text, ok)`` — never raises. **Real bug this
        guards against**: this used to catch only
        ``(UnsupportedDocumentFormatError, OSError)``; an attached PDF on a
        machine missing the optional ``docs`` extra (``pymupdf`` et al, only
        imported lazily inside each reader) raised a bare
        ``ModuleNotFoundError`` instead, which propagated all the way up
        through the Qt slot handling Send, uncaught — the augmented message
        never reached ``ChatBridge.send`` at all, so *nothing* was sent to
        the model, yet the user's own text still appeared in the chat panel
        (added before this ran) looking exactly like a normal sent message.
        The user's next plain-text message then reached the model with zero
        file context, and the model tried to *find* "the paper" itself via
        read_file/find_files/search_text calls against guessed paths (home
        directory, "/", ...) — each one gated by ``SafetyGuard``'s
        outside-allowed-folders confirmation, which is what looked like a
        confusing string of repeated confirmation prompts with no clear
        file reference. Catching broadly here — and telling the model (and
        the user, via the status bar) plainly that the read failed instead
        of just not happening — is the fix."""
        from aida.documents.readers import (
            INTERACTIVE_MAX_CHARS,
            INTERACTIVE_MAX_PDF_PAGES,
            read_document,
        )

        name = Path(path).name
        try:
            from aida.artifacts.policy import describe_for_model

            artifacts = read_document(
                path, max_chars=INTERACTIVE_MAX_CHARS, max_pdf_pages=INTERACTIVE_MAX_PDF_PAGES
            )
            body = "\n\n".join(
                describe_for_model(a, max_chars=INTERACTIVE_MAX_CHARS) for a in artifacts
            )
        except Exception as exc:  # noqa: BLE001 - see docstring: must never propagate past this method
            self._logger.warning("could not read attachment %s: %s", path, exc, exc_info=True)
            detail = str(exc)
            if isinstance(exc, ImportError):
                detail += (
                    " — the optional 'docs' extra may not be installed; run "
                    'pip install -e ".[docs]" (or ".[dev,gui,docs]") in your AIDA environment'
                )
            return (
                f"--- Attached file: {name} ---\n[could not read: {detail}]\n--- End of {name} ---",
                False,
            )
        if name.lower().endswith(".pdf") and _pdf_has_scanned_pages(path):
            # Converting needs the model, which the GUI thread does not
            # have; read_file does it. The session appends the path of the
            # conversation's copy to the message (append_attachment_locations).
            body += (
                f"\n\n{SCANNED_ATTACHMENT_MARKER} To read them, call read_file on "
                "the saved copy listed at the end of this message: AIDA converts those pages "
                "with a vision model when one is set up, and otherwise says why it cannot.]"
            )
        return f"--- Attached file: {name} ---\n{body}\n--- End of {name} ---", True

    def _scanned_attachment_hint(self, names: list[str]) -> str:
        """Status-bar text for attached PDFs with scanned pages: who will
        convert them, or why nobody can."""
        session = getattr(self.bridge, "session", None)
        route = session.ocr_route_description() if session is not None else ""
        which = ", ".join(names)
        if route.startswith(("unavailable", "off")):
            return f". {which} has scanned pages that cannot be read: conversion is {route}"
        return f". {which} has scanned pages; the agent converts them with {route} when it reads it"

    def _on_folder_dropped(self, folder: str) -> None:
        """A folder (rather than a file) dropped onto the chat: offer to add
        it as a source folder, per PLAN.md's "folder drop -> confirmation
        dialog offering 'add as allowed/source folder'". The running
        session starts honoring it immediately, like any other folder edit
        in the panel (``_apply_folders_to_session``); keeping it for future
        chats still takes the "Save to Workspace" click."""
        if self._current_workspace_config is None:
            self.statusBar().showMessage(
                "No active workspace — create or switch to one to add source folders", 5000
            )
            return
        answer = QMessageBox.question(
            self,
            "Add Source Folder",
            # Windows CI regression: `{folder!r}` calls repr() on a path, which
            # *escapes* backslashes — a Windows path like "C:\Users\...\extra"
            # rendered as "'C:\\Users\\...\\extra'", doubled backslashes shown
            # right in the dialog text. A path never needs Python's repr()
            # quoting; a plain manual single-quote wrap shows the real path.
            plain_text_html(
                f"Add '{folder}' as a source folder for workspace "
                f"{self._current_workspace_config.name!r}?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if folder not in self._current_workspace_config.source_folders:
            self._current_workspace_config.source_folders.append(folder)
        self.folder_display.set_folders(
            source_folders=self._current_workspace_config.source_folders,
            target_folder=self._current_workspace_config.target_folder,
        )
        self._apply_folders_to_session()

    # --- workspace / profile switching ------------------------------------

    def _on_user_changed(self, name: str) -> None:
        """Start a new chat under the selected organization label.

        The open conversation keeps its original owner; changing the
        selector must never quietly move someone else's existing work.
        """
        if name == (self.settings.app.active_user or ""):
            return
        self.settings.app.active_user = name
        self._remember_user(name)
        self._save_app_fields("active_user", "known_users")
        workspace_name = self.workspace_selector.current_workspace() or None
        # A workspace supplies its configured profile during startup. With
        # no workspace there is no such fallback, so preserve the active
        # profile explicitly instead of restarting into "No profile given".
        profile_name = None if workspace_name else self.profile_selector.current_profile() or None
        self._restart_session(
            workspace_name=workspace_name,
            profile_name=profile_name,
            resume_conversation_id=None,
        )

    def _on_workspace_changed(self, name: str) -> None:
        answer = QMessageBox.question(
            self,
            "Switch Workspace",
            plain_text_html(
                f"Switch to workspace {name or '(no workspace)'}? This starts a new conversation."
                + self._unsaved_workspace_note()
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self._refresh_workspace_selector()  # revert the dropdown to the current workspace
            return
        self._restart_session(
            workspace_name=name or None, profile_name=None, resume_conversation_id=None
        )

    def _on_new_chat_requested(self) -> None:
        """Bug report: "How do I create a new chat within same Workspace?
        Do not see 'New Chat' button, something which will not contain the
        history from prior chat." Reuses _restart_session exactly as
        workspace-switching already does — the only difference is pinning
        workspace/profile to whatever is already active, instead of
        switching to a different one."""
        session = self.bridge.session
        workspace_name = (
            self._current_workspace_config.name if self._current_workspace_config else None
        )
        profile_name = session.profile_name if session is not None else None
        answer = QMessageBox.question(
            self,
            "New Chat",
            plain_text_html(
                "Start a new conversation? Current chat history stays saved and reachable from the "
                "sidebar." + self._unsaved_workspace_note()
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._restart_session(
            workspace_name=workspace_name, profile_name=profile_name, resume_conversation_id=None
        )

    def _on_profile_changed(self, name: str) -> None:
        # aida.ui.qt.bridge.ChatBridge.switch_profile already does the
        # actual work (connected directly in _wire_bridge_signals); nothing
        # else to do here — kept as its own handler for symmetry/future use
        # (e.g. updating a "current profile" status label).
        pass

    def _on_profile_switched(self, _name: str) -> None:
        self._save_last_session_selection()

    def _on_profile_switch_failed(self, message: str) -> None:
        """Bug report class: "I selected local AI but it used Argo" — a
        mid-session ``/profile``-equivalent switch that fails left the
        toolbar dropdown showing a profile that was never actually put into
        use, with no indication anything went wrong
        (``ChatBridge.profile_switch_failed`` was emitted but nothing ever
        connected to it). Tell the user the switch didn't happen, and reset
        the dropdown back to the profile that's actually active.

        Reading ``bridge.session.profile_name`` is correct here because
        ``ChatSession.switch_profile`` is atomic: it builds the new profile,
        provider, settings and loop into locals and only then assigns any of
        them, so a failure really does leave the session on its previous
        profile. That was not true when this handler was written — the old
        order assigned ``profile``/``profile_name`` *before* calling
        ``build_provider``, so a provider that failed to construct left the
        session advertising a profile it had not adopted, and this reset put
        the dropdown back to a name that was itself wrong. See
        ``ChatSession.switch_profile``'s docstring."""
        QMessageBox.warning(self, "Profile Switch Failed", plain_text_html(message))
        self._refresh_profile_selector()

    def _restart_session(
        self,
        *,
        workspace_name: str | None,
        profile_name: str | None,
        resume_conversation_id: str | None,
    ) -> None:
        old_bridge = self.bridge
        # Waits for an in-flight start *and* cancels/awaits an in-flight
        # turn before closing — see ChatBridge.shutdown. Without the latter,
        # hitting "New Chat" while a tool call was running left the old
        # turn streaming into the freshly-created panel.
        #
        # U7: this can block the Qt thread up to 5s, with nothing to show
        # for it — the window just froze. A busy cursor + an explicit
        # status message make that pause read as intentional instead of a
        # hang.
        self.statusBar().showMessage("Closing previous session…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            old_bridge.shutdown()
        finally:
            QApplication.restoreOverrideCursor()
        # Bug report: "Let's not add ... conversations which have no
        # messages in them ... or remove automatically when new
        # conversation is created." ChatSession's recorder creates its
        # conversation row up front, at session-start time, before any
        # message exists — every workspace switch / New Chat / Resume left
        # the *previous* one behind as a permanent "(untitled)" row if the
        # user never actually sent anything in it. Captured before
        # deleteLater() below, straight off the now-closed session — its
        # recorder/store aren't touched again, just read from.
        self._delete_conversation_if_empty(self._active_conversation_id(old_bridge))
        # Retire the old bridge completely before the new one exists: its
        # signals are still connected to these same handlers, and every
        # handler resolves state through `self.bridge`. A superseded bridge
        # that emitted afterwards would therefore drive the window from the
        # *wrong* session's data. deleteLater() (rather than just leaving it
        # parented to the window) also stops one ChatBridge accumulating per
        # workspace switch for the life of the app.
        self._unwire_bridge_signals(old_bridge)
        old_bridge.setParent(None)
        if self._kb_panel_ingest is not None and self._kb_build_bridge is None:
            # A knowledge base build started from the panel does not use the
            # session and keeps running on the loop. The retired bridge is
            # what reports its end, so it is kept, and still heard, until then.
            # (With one kept already, the build runs on that one.)
            old_bridge.kb_ingest_finished.connect(self._on_kb_ingest_finished)
            old_bridge.kb_ingest_failed.connect(self._on_kb_ingest_failed)
            old_bridge.kb_ingest_progress.connect(self._on_kb_ingest_progress)
            old_bridge.kb_ingest_cancelled.connect(self._on_kb_ingest_cancelled)
            self._kb_build_bridge = old_bridge
        else:
            old_bridge.deleteLater()
        # A bridge retired mid-turn suppresses its own final
        # `turn_finished` (ChatBridge._drain gates every emit on
        # `_closing`), so `_on_turn_finished` never runs and the scheduler
        # would keep believing a turn is live — deferring every job
        # forever. Cleared explicitly here, the one place a turn can end
        # without that signal.
        self.scheduler_bridge.activity.turn_in_flight = False

        # The MCP panel's "starting…" states belonged to the old session.
        self._mcp_starting.clear()
        self._end_startup_wait()

        self.chat_panel.clear()
        self.statusBar().showMessage("Starting session…")
        # Until the new chat is ready (_refresh_folder_display): an edit
        # made meanwhile would be replaced by the workspace's saved values.
        self.folder_display.setEnabled(False)
        self.security_panel.setEnabled(False)
        self.bridge = ChatBridge(self._loop_thread, self)
        self._wire_bridge_signals()
        kwargs: dict = {}
        if workspace_name:
            kwargs["workspace_name"] = workspace_name
        if profile_name:
            kwargs["profile_name"] = profile_name
        if resume_conversation_id:
            kwargs["resume_conversation_id"] = resume_conversation_id
        self.bridge.start(self.settings, **kwargs)
        self._refresh_mcp_panel()

    # --- scheduler (Phase 10) ---------------------------------------------

    def open_schedule_management_dialog(self) -> None:
        dialog = ScheduleManagementDialog(self.settings, self.scheduler_bridge, self)
        dialog.exec()

    def _on_schedule_deferred_changed(self, deferred: dict) -> None:
        """One authoritative snapshot per tick — just replace what's shown
        rather than tracking add/remove, so a schedule deleted or disabled
        while waiting leaves nothing stale behind."""
        if not deferred:
            self._schedule_pending_button.hide()
            return
        count = len(deferred)
        self._schedule_pending_button.setText(f"⏳ {count} job{'s' if count != 1 else ''} waiting")
        reasons = "\n".join(f"{name}: {reason}" for name, reason in sorted(deferred.items()))
        self._schedule_pending_button.setToolTip(
            plain_text_html(
                f"{reasons}\n\nClick to open Schedules — use Run Now to let one through immediately."
            )
        )
        self._schedule_pending_button.show()

    def _on_scheduler_health_changed(self, error: str) -> None:
        if not error:
            self._scheduler_health_button.hide()
            return
        self._scheduler_health_button.setText("⚠ Scheduler problem")
        self._scheduler_health_button.setToolTip(
            plain_text_html(
                f"{error}\n\nScheduled jobs are not running while this lasts. Click to open Schedules."
            )
        )
        self._scheduler_health_button.show()

    def _on_schedule_run_started(self, name: str) -> None:
        """Previously unconnected: a scheduled run gave no sign at all that
        it was underway, so a burst of MCP/provider activity had no visible
        cause. It clears itself via the status bar's own timeout, and the
        pending badge is refreshed by the next tick's snapshot."""
        self.statusBar().showMessage(f"Running scheduled job {name!r}…", 15000)

    def _on_schedule_run_finished(
        self, name: str, ok: bool, conversation_id: str, error: str
    ) -> None:
        """A scheduled (or "Run Now"-forced) workflow just finished — from
        the scheduler's own ``ChatSession``, never ``self.bridge``'s.

        Always refreshes the sidebar: the run created a new conversation
        row (tagged ``origin="schedule"`` — see ``aida.core.workflows.
        run_workflow``) via the normal recorder path, so it already exists
        in the DB and just needs the sidebar told to re-read it — no new
        persistence plumbing, per the design doc's §6 reasoning. A failure
        also lights up the status-bar indicator so it stays visible past
        whatever transient message is showing when it happens, until the
        user actually opens the Schedules dialog."""
        self._refresh_conversations_sidebar()
        if ok:
            self.statusBar().showMessage(f"Schedule {name!r} finished", 8000)
            return
        self._schedule_failure_count += 1
        self._schedule_failures_button.setText(
            f"⚠ {self._schedule_failure_count} schedule failure"
            f"{'s' if self._schedule_failure_count != 1 else ''}"
        )
        self._schedule_failures_button.show()
        self.statusBar().showMessage(f"Schedule {name!r} failed: {error}", 8000)

    def _on_schedule_failures_clicked(self) -> None:
        """Opening the Schedules dialog is treated as "acknowledged" —
        same "the badge clears when you look at it" convention as any
        other notification count, rather than requiring a separate
        "dismiss" action nobody would reliably use."""
        self._schedule_failure_count = 0
        self._schedule_failures_button.hide()
        self.open_schedule_management_dialog()

    # --- conversations sidebar ---------------------------------------------

    def _refresh_conversations_sidebar(self) -> None:
        """Re-read the conversations and re-offer the names.

        One store open for both reads, and both the toolbar box and the
        sidebar's "Move to User" menu get the *same* merged list — names
        the conversations carry, plus names declared but not yet used. They
        used to disagree: the toolbar went through the union while this
        refresh handed it the raw database names, so a freshly declared
        name reappeared and then vanished again on the next refresh.
        """
        with ConversationStore() as store:
            summaries = store.list_conversations()
            from_db = store.known_users()

        merged = {name.casefold(): name for name in self.settings.app.known_users}
        merged.update({name.casefold(): name for name in from_db})
        names = sorted(merged.values(), key=str.casefold)

        self.sidebar.set_known_users(names)
        self.sidebar.set_conversations(summaries, active_user=self.settings.app.active_user or "")
        self.user_selector.set_users(names, current=self.settings.app.active_user)

    @staticmethod
    def _active_conversation_id(bridge: ChatBridge) -> str | None:
        """``bridge.session``/``session.recorder`` are both optional (no
        session yet, or a recorder-less session — see ``ChatSession.
        __init__``'s default) — this is the one guarded read shared by
        every ``_delete_conversation_if_empty`` call site."""
        session = bridge.session
        if session is None or session.recorder is None:
            return None
        return session.recorder.conversation_id

    def _delete_conversation_if_empty(self, conversation_id: str | None) -> None:
        """See the call site in ``_restart_session``/``closeEvent`` — a
        conversation row with zero messages was never actually used, so it
        is deleted outright rather than left behind. A fresh
        ``ConversationStore`` (the old session's own is already closed by
        this point) mirrors every other sidebar action's own open/use/close
        pattern (``_on_delete_requested`` etc.)."""
        if conversation_id is None:
            return
        with ConversationStore() as store:
            summary = store.get_conversation(conversation_id)
            if summary is not None and summary.message_count == 0:
                records_dir = ensure_records_dir(self.settings.app.records_dir)
                delete_conversation(store, conversation_id, records_dir=records_dir)

    def _on_resume_requested(self, conversation_id: str) -> None:
        # Bug report: "I restored prior session and have selected local AI
        # ... I suspect it must be using cloud (Argo) because no local AI
        # server started." Resuming with profile_name=None used to fall
        # all the way through to start_session's own fallback (the
        # conversation's *originally recorded* profile,
        # chat.py's effective_profile_name) — silently overriding whatever
        # the user currently has picked in the toolbar dropdown, with
        # nothing but the dropdown's own (easy to miss) redraw to notice
        # by. Reading the dropdown here makes Resume respect it, the same
        # way workspace-switching/New Chat already treat their own
        # selectors as authoritative for what they do.
        current_profile = self.profile_selector.current_profile()
        self._restart_session(
            workspace_name=None,
            profile_name=current_profile or None,
            resume_conversation_id=conversation_id,
        )

    def _on_delete_requested(self, conversation_id: str) -> None:
        with ConversationStore() as store:
            records_dir = ensure_records_dir(self.settings.app.records_dir)
            delete_conversation(store, conversation_id, records_dir=records_dir)
        self._refresh_conversations_sidebar()

    def _on_delete_many_requested(self, conversation_ids: list[str]) -> None:
        """Bulk counterpart of ``_on_delete_requested`` — the sidebar's own
        multi-select Delete already confirmed once for the whole batch, so
        this just deletes each and refreshes once at the end, same
        "loop then refresh once" shape as ``_on_cleanup_requested`` below."""
        with ConversationStore() as store:
            records_dir = ensure_records_dir(self.settings.app.records_dir)
            for conversation_id in conversation_ids:
                delete_conversation(store, conversation_id, records_dir=records_dir)
        self._refresh_conversations_sidebar()

    def _on_pin_conversations_requested(self, conversation_ids: list[str], pinned: bool) -> None:
        """Sidebar Pin to Top / Unpin. Not activity: ``updated_at`` stays."""
        from datetime import UTC, datetime

        with ConversationStore() as store:
            store.set_pinned(conversation_ids, pinned, timestamp=datetime.now(UTC).isoformat())
        self._refresh_conversations_sidebar()

    def _on_archive_conversations_requested(
        self, conversation_ids: list[str], archived: bool
    ) -> None:
        """Sidebar Archive / Unarchive. Archiving the conversation open in
        this window is allowed; it stays open and keeps working, it is only
        no longer listed unless archived chats are shown."""
        from datetime import UTC, datetime

        with ConversationStore() as store:
            store.set_archived(conversation_ids, archived, timestamp=datetime.now(UTC).isoformat())
        self._refresh_conversations_sidebar()

    def _update_conversation_header(self) -> None:
        """Refresh the strip above the transcript (``ConversationHeader``).

        Reads the live recorder rather than the database: the recorder is
        the thing that *writes* the title (both the first-message
        placeholder and the model-generated replacement, see
        ``aida.core.titling``), so it is never stale, and this is called
        often enough — after every turn — that a DB round trip per call
        would be the wrong trade. Also marks the open conversation's row
        in the sidebar.
        """
        session = self.bridge.session
        self.sidebar.set_current_conversation(self._active_conversation_id(self.bridge))
        if session is None or session.recorder is None:
            self.conversation_header.set_conversation(None, "")
            return
        recorder = session.recorder
        subtitle_parts = [
            recorder.workspace_name or "",
            session.profile_name or "",
            recorder.user or "",
        ]
        self.conversation_header.set_conversation(
            recorder.title, " · ".join(part for part in subtitle_parts if part)
        )

    def _on_header_rename_requested(self) -> None:
        """The ✎ (or a double-click) on the chat header. Ends at the same
        ``_on_rename_requested`` the sidebar's own Rename… does — the
        header just has to supply the id, which it has no idea about."""
        conversation_id = self._active_conversation_id(self.bridge)
        if conversation_id is None:
            return
        new_title, ok = QInputDialog.getText(
            self,
            "Rename Conversation",
            "Title:",
            text=self.conversation_header.title_text(),
        )
        new_title = new_title.strip()
        if ok and new_title:
            self._on_rename_requested(conversation_id, new_title)

    def _on_rename_requested(self, conversation_id: str, title: str) -> None:
        """Bug report: "Can we have the chat list in the history column
        have some kind of names? ... these date/times are not very
        convenient to use." set_title already exists (ConversationRecorder
        auto-titles from the first message via it) — this is just the
        missing "change it again later" entry point.

        Shared by the sidebar's Rename… and the chat header's ✎
        (``_on_header_rename_requested``). ``TITLE_MANUAL`` locks the
        title against automatic re-titling for good — see
        ``ConversationStore.set_title`` and ``aida.core.titling``."""
        from datetime import UTC, datetime

        with ConversationStore() as store:
            store.set_title(
                conversation_id,
                title,
                timestamp=datetime.now(UTC).isoformat(),
                source=TITLE_MANUAL,
            )
        # The row that was just renamed may be the conversation currently
        # open, whose live recorder caches both the title and the lock.
        # Without this the header would keep showing the old name (it
        # reads the recorder, not the DB) and the session would go on
        # believing it is still free to re-title it.
        session = self.bridge.session
        if (
            session is not None
            and session.recorder is not None
            and session.recorder.conversation_id == conversation_id
        ):
            session.recorder.title = title
            session.recorder.title_source = TITLE_MANUAL
        self._update_conversation_header()
        self._refresh_conversations_sidebar()

    def _on_cleanup_requested(self, days: int) -> None:
        from datetime import UTC, datetime, timedelta

        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        with ConversationStore() as store:
            records_dir = ensure_records_dir(self.settings.app.records_dir)
            stale = list_conversations_older_than(store, cutoff)
            for summary in stale:
                delete_conversation(store, summary.id, records_dir=records_dir)
        self._refresh_conversations_sidebar()

    #: Below this length a substring search is too broad to be worth a full
    #: table scan of every message ever recorded — matches the sidebar's
    #: own docstring on ``search_query_changed``.
    _MIN_CONTENT_SEARCH_CHARS = 3

    #: Typing pause before the content search runs. The query is a full
    #: scan on the GUI thread, so running it on every keystroke stuttered
    #: on a large database.
    _CONTENT_SEARCH_DEBOUNCE_MS = 250

    def _on_conversations_search_query_changed(self, query: str) -> None:
        """Debounce: clear stale matches at once, but run the message-content
        query only once typing pauses (``_run_conversation_content_search``)."""
        query = query.strip()
        self._pending_content_search = query
        if len(query) < self._MIN_CONTENT_SEARCH_CHARS:
            self._content_search_timer.stop()
            self.sidebar.set_content_matches(None)
            return
        self._content_search_timer.start(self._CONTENT_SEARCH_DEBOUNCE_MS)

    def _run_conversation_content_search(self) -> None:
        """U5 follow-up: the sidebar's own filter only ever matched title/
        workspace/user (``aida.ui.qt.conversations_sidebar._matches``) —
        "which chat did I analyze sample X in?" had no answer short of
        opening every conversation by hand. The sidebar stays "dumb about
        persistence" (its own docstring), so the actual
        ``messages.content`` query happens here, and the matching ids are
        handed back via ``set_content_matches``."""
        query = self._pending_content_search
        if len(query) < self._MIN_CONTENT_SEARCH_CHARS:
            return
        with ConversationStore() as store:
            matches = store.search_conversations(query)
        self.sidebar.set_content_matches(matches)

    # --- selectors / panels ------------------------------------------------

    def _refresh_workspace_selector(self) -> None:
        current = self.bridge.session.recorder.workspace_name if self.bridge.session else None
        self.workspace_selector.set_workspaces(list_workspace_names(self.settings), current=current)

    def _refresh_profile_selector(self) -> None:
        current = self.bridge.session.profile_name if self.bridge.session else None
        # U7: capability_notes was stored but shown nowhere — surfaced here
        # as each combo entry's tooltip so the "small local model — prefer
        # lean MCP groups" hints the config format was designed for are
        # actually visible (also shown in the Settings dialog's read-only
        # profile list — see settings_dialog._profile_rows).
        capability_notes = {
            name: p.capability_notes for name, p in self.settings.providers.profiles.items()
        }
        self.profile_selector.set_profiles(
            sorted(self.settings.providers.profiles, key=str.casefold),
            current=current,
            capability_notes=capability_notes,
        )

    def _refresh_mcp_panel(self) -> None:
        """``enabled`` (McpQuickPanel's checked-state input) is now which
        servers are *actually running* (``McpManager.running_server_names``)
        — the checkboxes became live start/stop controls, so their checked
        state has to mean "running", not "would this workspace's mcp_group
        start it" (the old, config-only meaning). ``group_name`` is still
        shown as a label purely for context: it's what the active
        workspace would auto-start on its own next session, independent of
        whatever the user has manually toggled on top of that this
        session."""
        session = self.bridge.session
        workspace_name = session.recorder.workspace_name if session and session.recorder else None
        group_name = None
        if workspace_name:
            workspace = get_workspace(self.settings, workspace_name)
            if workspace is not None:
                group_name = workspace.mcp_group
        all_server_names = sorted(self.settings.mcp.servers, key=str.casefold)
        manager = self.bridge.mcp_manager
        running = list(manager.running_server_names) if manager is not None else []
        failed = dict(manager.start_errors) if manager is not None else {}
        self.mcp_panel.set_servers(
            all_server_names,
            enabled=running,
            group_name=group_name,
            starting=sorted(self._mcp_starting | set(self._mcp_startup_waiting)),
            failed=failed,
        )
        self._refresh_section_summaries()

    def _on_mcp_server_start_requested(self, name: str) -> None:
        # The quick panel lists every server in settings.mcp.servers, but
        # bridge.mcp_manager only actually knows about the ones the
        # session's active workspace/mcp_group started at launch (or None
        # at all, if none did — see ChatBridge._ensure_mcp_manager). Ticking
        # a box for a server outside that set used to fail with "not
        # configured" even though it's a perfectly real, configured server —
        # register it with the manager first (a no-op if it's already
        # known) so "Start" from the quick panel works for any configured
        # server, not just ones the session happened to start with.
        config = self.settings.mcp.servers.get(name)
        # Shown as starting at once: while a chat is still starting, the
        # registration and the start wait for it (ChatBridge._session_manager).
        self._mcp_starting.add(name)
        self._refresh_mcp_panel()
        if config is not None:
            self.bridge.register_mcp_server(config)
        self.bridge.start_mcp_server(name)

    def _on_mcp_server_starting(self, name: str) -> None:
        self._mcp_starting.add(name)
        self._refresh_mcp_panel()

    def _on_mcp_server_start_finished(self, name: str) -> None:
        # No refresh: the status-changed or action-failed signal that always
        # follows does it.
        self._mcp_starting.discard(name)

    def _on_mcp_server_stop_requested(self, name: str) -> None:
        self.bridge.stop_mcp_server(name)

    def _on_mcp_server_restart_requested(self, name: str) -> None:
        self._mcp_starting.add(name)
        self._refresh_mcp_panel()
        config = self.settings.mcp.servers.get(name)
        if config is not None:
            self.bridge.register_mcp_server(config)
        self.bridge.restart_mcp_server(name)

    def _on_mcp_server_status_changed(self, _name: str) -> None:
        self._refresh_mcp_panel()

    def _on_mcp_server_action_failed(self, name: str, message: str) -> None:
        """A start/stop/restart from the quick panel (or the full
        McpManagementDialog, still running the same ChatBridge) failed —
        refreshing re-reads the real running state, so a checkbox the user
        just ticked snaps back to unchecked instead of lying about a
        server that never actually started."""
        self._refresh_mcp_panel()
        self.statusBar().showMessage(f"MCP server {name} did not start", 8000)
        QMessageBox.warning(self, "MCP Server", plain_text_html(f"{name}: {message}"))

    def _refresh_folder_display(self) -> None:
        """Load the active workspace into the Folders and Security panels.

        ``_current_workspace_config`` is this window's own copy of the
        workspace: the saved one plus whatever the user has changed in the
        panels since. ``self.settings`` keeps the saved one, so a new chat,
        another panel's save or the workspace editor never picks up an edit
        the user did not save. Each edit applies to the running chat; Save
        to Workspace writes the panels' fields out. With no workspace active
        both show empty placeholders and Security is disabled."""
        session = self.bridge.session
        workspace_name = session.recorder.workspace_name if session and session.recorder else None
        saved = get_workspace(self.settings, workspace_name) if workspace_name else None
        self._current_workspace_config = copy.deepcopy(saved)
        self._workspace_baseline = copy.deepcopy(saved)
        self._show_workspace_in_panels()
        # Freshly loaded from the workspace on disk: nothing unsaved yet.
        self._set_workspace_unsaved(False)

    def _show_workspace_in_panels(self) -> None:
        """Show ``_current_workspace_config`` in the Folders and Security
        panels; changes no unsaved marker."""
        config = self._current_workspace_config
        self.folder_display.set_folders(
            source_folders=config.source_folders if config else [],
            target_folder=config.target_folder if config else None,
        )
        self.folder_display.set_suggested_folders(self._folders_used_elsewhere())
        self.security_panel.set_settings(
            safety_mode=config.safety if config else self.settings.app.default_safety_mode,
            scripting_enabled=config.scripting_enabled if config else False,
            command_allowlist=config.command_allowlist if config else [],
            python_interpreter=config.python_interpreter if config else None,
            global_allowlist=list(self.settings.app.command_allowlist),
        )
        self.folder_display.setEnabled(True)
        self.security_panel.setEnabled(config is not None)
        self._update_relaxed_badge()

    def _update_relaxed_badge(self) -> None:
        """Show the status-bar badge while the active workspace's chat runs
        in relaxed mode (as the Security section shows it)."""
        config = self._current_workspace_config
        self._relaxed_badge.setVisible(config is not None and config.safety == "relaxed")

    def _show_security_section(self) -> None:
        section = self._sections["Security"]
        if section.is_collapsed:
            section.set_collapsed(False, notify=True)
        if self._splitter.sizes()[SESSION_COLUMN] < COLLAPSED_COLUMN_WIDTH:
            self._toggle_column(SESSION_COLUMN)
        self._session_scroll.ensureWidgetVisible(section)

    @property
    def _has_unsaved_workspace_edits(self) -> bool:
        return self.folder_display.has_unsaved_changes or self.security_panel.has_unsaved_changes

    def _save_workspace_fields(
        self,
        changes: dict,
        *,
        mutate=None,
        create_if_missing: bool = True,
        also_takes: tuple[str, ...] = (),
    ) -> bool:
        """Save these fields of the active workspace to workspaces.yaml, over
        what the file holds now (``ConfigStore.update_workspace``), and
        update this window's copy to match.

        Only the given fields are written: unsaved edits in other panels
        stay unsaved, and what the workspace editor or another window saved
        is kept. ``mutate`` edits the workspace as saved now (a merge);
        ``also_takes`` names the fields it writes, so this window's copy
        takes the saved value of those too. ``create_if_missing`` saves a
        workspace not yet in the file from its saved copy in
        ``self.settings``. Returns False, with a status-bar message, when
        nothing was written.
        """
        draft = self._current_workspace_config
        if draft is None:
            return False
        name = draft.name
        saved = self.settings.workspaces.workspaces.get(name)
        if saved is None:
            self.statusBar().showMessage(
                f"Workspace {name} no longer exists — nothing was saved", 8000
            )
            return False
        try:
            written = self.config_store.update_workspace(
                name,
                changes,
                if_missing=saved if create_if_missing else None,
                mutate=mutate,
            )
        except KeyError:
            return False
        except (ConfigFileError, ConfigLockTimeoutError, OSError) as exc:
            self._logger.warning("could not save workspace %s: %s", name, exc)
            self.statusBar().showMessage(f"Could not save workspace {name}: {exc}", 10000)
            return False
        for field_name in dict.fromkeys([*changes, *also_takes]):
            setattr(draft, field_name, copy.deepcopy(getattr(written, field_name)))
            if field_name in PANEL_WORKSPACE_FIELDS and self._workspace_baseline is not None:
                setattr(
                    self._workspace_baseline,
                    field_name,
                    copy.deepcopy(getattr(written, field_name)),
                )
        return True

    def _unsaved_workspace_note(self) -> str:
        """A sentence for a question that would discard the panels' unsaved
        edits, or an empty string when there are none."""
        if self._current_workspace_config is None or not self._has_unsaved_workspace_edits:
            return ""
        return (
            f"\n\nFolders and Security changes not saved to workspace "
            f"{self._current_workspace_config.name} will be discarded."
        )

    def _reload_workspace_after_editor(self) -> None:
        """Take in what the workspace editor saved for the active workspace.

        The Folders and Security panels then show it and the running chat
        gets it. Each panel field the user edited keeps the edit when the
        editor left that field alone; a list both changed keeps both sides'
        additions and removals; only a field both set to different values
        is asked about."""
        draft = self._current_workspace_config
        if draft is None:
            return
        saved = self.settings.workspaces.workspaces.get(draft.name)
        if saved is None:
            return  # removed in the editor; the chat keeps running as it is
        baseline = self._workspace_baseline or draft
        merged, conflicts = merge_workspace_fields(baseline, draft, saved, PANEL_WORKSPACE_FIELDS)
        if conflicts:
            box = QMessageBox(self)
            box.setWindowTitle("Unsaved Workspace Changes")
            box.setIcon(QMessageBox.Icon.Question)
            box.setTextFormat(Qt.TextFormat.PlainText)  # holds a workspace name
            box.setText(
                f"Workspace {draft.name} was changed in the editor, and the Folders and "
                f"Security panels have unsaved changes to the same settings "
                f"({_panel_field_labels(conflicts)}). Which do you want to keep?"
            )
            keep_button = box.addButton("Keep My Changes", QMessageBox.ButtonRole.RejectRole)
            box.addButton("Use the Editor's", QMessageBox.ButtonRole.AcceptRole)
            box.setDefaultButton(keep_button)
            box.exec()
            if box.clickedButton() is keep_button:
                for field_name in conflicts:
                    merged[field_name] = copy.deepcopy(getattr(draft, field_name))
        new_draft = copy.deepcopy(saved)
        for field_name, value in merged.items():
            setattr(new_draft, field_name, value)
        previous = draft
        self._current_workspace_config = new_draft
        self._workspace_baseline = copy.deepcopy(saved)
        self._show_workspace_in_panels()
        self._set_workspace_unsaved(_panel_fields_differ(new_draft, saved))
        self._refresh_quick_tasks_panel()
        self._refresh_notes_panel()
        self._refresh_knowledge_panel()
        self._push_workspace_changes_to_session(previous, new_draft)
        self._refresh_section_summaries()

    def _push_workspace_changes_to_session(
        self, previous: WorkspaceConfig, current: WorkspaceConfig
    ) -> None:
        """Apply the panel fields that differ between two copies of the
        active workspace to the running chat."""
        if previous.source_folders != current.source_folders or (
            previous.target_folder != current.target_folder
        ):
            resolved = resolve_workspace_for_user(
                current, resolve_active_user(app_config=self.settings.app)
            )
            if resolved is not None:
                self.bridge.update_workspace_folders(
                    resolved.source_folders, resolved.target_folder
                )
        if (
            previous.command_allowlist != current.command_allowlist
            or previous.python_interpreter != current.python_interpreter
            or previous.scripting_enabled != current.scripting_enabled
        ):
            resolved = resolve_workspace_for_user(
                current, resolve_active_user(app_config=self.settings.app)
            )
            if resolved is not None:
                self.bridge.update_coding_settings(
                    resolved.command_allowlist,
                    resolved.python_interpreter,
                    resolved.scripting_enabled,
                )
        if previous.safety != current.safety:
            self.bridge.update_safety_mode(current.safety)

    def _folders_used_elsewhere(self) -> list[str]:
        """Source and target folders of the other workspaces, offered by the
        Folders panel's Add menu. Paths with a ``{user}`` placeholder are
        left out: they name a different folder for each user."""
        current = self._current_workspace_config.name if self._current_workspace_config else None
        folders: dict[str, None] = {}
        for name, workspace in self.settings.workspaces.workspaces.items():
            if name == current:
                continue
            for folder in [*workspace.source_folders, workspace.target_folder]:
                if folder and "{user}" not in folder:
                    folders[folder] = None
        return sorted(folders, key=str.casefold)

    def _set_workspace_unsaved(self, unsaved: bool) -> None:
        """Folders and Security edit the same workspace and save together."""
        self.folder_display.set_unsaved(unsaved)
        self.security_panel.set_unsaved(unsaved)

    def _on_source_folders_changed(self, folders: list[str]) -> None:
        if self._current_workspace_config is not None:
            self._current_workspace_config.source_folders = list(folders)
            self._apply_folders_to_session()

    def _on_target_folder_changed(self, folder: str) -> None:
        if self._current_workspace_config is not None:
            self._current_workspace_config.target_folder = folder
            self._apply_folders_to_session()

    def _apply_folders_to_session(self) -> None:
        """Push the panel's current source/target folders into the *running*
        chat, and mark them as not yet saved to the workspace.

        Bug report (2026-09): "I assumed I can tell agent that the files to
        investigate are in source folder... Agent seemed really confused —
        I had to give agent exact paths." Adding a folder here used to do
        nothing at all until the user saved it *and* started or resumed a
        chat: the running session kept the allowed roots and the
        ``# Workspace folders`` block it was built with, so the agent could
        neither read the new folder nor name it. Applying on every edit
        makes the panel mean what users read it to mean; the separate
        "Save to Workspace" click is now only about *future* chats, which
        is what the unsaved marker says.

        ``{user}`` is expanded first, exactly as ``start_session`` does
        before building the guard — an unexpanded placeholder would put a
        literal ``{user}`` root in the allowed set and match nothing real.
        """
        if self._current_workspace_config is None:
            return
        self._set_workspace_unsaved(True)
        resolved = resolve_workspace_for_user(
            self._current_workspace_config,
            resolve_active_user(app_config=self.settings.app),
        )
        if resolved is None:  # unreachable with a non-None config; keeps mypy honest
            return
        self.bridge.update_workspace_folders(resolved.source_folders, resolved.target_folder)

    def _on_workspace_folders_applied(self, summary: str) -> None:
        """Also reports safety and coding settings applied to the chat; the
        Save hint only while the panels hold unsaved edits (a change taken
        in from a save or the workspace editor is saved already)."""
        hint = (
            " Click 'Save to Workspace' to keep it for future chats."
            if self._has_unsaved_workspace_edits
            else ""
        )
        self.statusBar().showMessage(f"{summary}.{hint}", 8000)

    def _on_workspace_folders_apply_failed(self, message: str) -> None:
        # Not a dialog: the edit itself is still in the panel (and still
        # saveable to the workspace), only this chat didn't take it.
        self.statusBar().showMessage(f"Folders not applied to this chat: {message}", 8000)

    def _on_security_settings_apply_failed(self, message: str) -> None:
        # Not a dialog, as for folders: the edit is still saveable.
        self.statusBar().showMessage(f"Not applied to this chat: {message}", 8000)

    def _on_global_folders_applied(self, summary: str) -> None:
        self.statusBar().showMessage(summary, 8000)

    def _on_global_folders_apply_failed(self, message: str) -> None:
        # Not a dialog: the setting is saved and new chats get it; only this
        # chat didn't take it.
        self.statusBar().showMessage(
            f"Allowed folders not applied to this chat (new chats will use them): {message}",
            8000,
        )

    def _on_command_allowlist_changed(self, patterns: list[str]) -> None:
        if self._current_workspace_config is not None:
            self._current_workspace_config.command_allowlist = list(patterns)
            self._apply_coding_settings_to_session()

    def _on_python_interpreter_changed(self, interpreter: str) -> None:
        if self._current_workspace_config is not None:
            self._current_workspace_config.python_interpreter = interpreter or None
            self._apply_coding_settings_to_session()

    def _on_scripting_enabled_changed(self, enabled: bool) -> None:
        if self._current_workspace_config is not None:
            self._current_workspace_config.scripting_enabled = enabled
            self._apply_coding_settings_to_session()

    def _on_safety_mode_changed(self, mode: str) -> None:
        """Switch the running chat's safety mode, after the one-time relaxed
        warning (the same one the workspace editor shows); cancelling it
        puts the panel back."""
        config = self._current_workspace_config
        if config is None:
            return
        warning = relaxed_mode_warning_if_newly_enabled(config.safety, mode)
        if warning:
            answer = QMessageBox.warning(
                self,
                "Relaxed Mode",
                plain_text_html(warning),
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Ok:
                self.security_panel.set_safety_mode(config.safety)
                return
        config.safety = mode
        self._set_workspace_unsaved(True)
        self._update_relaxed_badge()
        self.bridge.update_safety_mode(mode)

    def _apply_coding_settings_to_session(self) -> None:
        """Push the panel's scripting settings into the running chat and
        mark them unsaved: the same contract as ``_apply_folders_to_session``,
        so every edit in the panel means "this chat now, future chats after
        Save to Workspace"."""
        if self._current_workspace_config is None:
            return
        self._set_workspace_unsaved(True)
        resolved = resolve_workspace_for_user(
            self._current_workspace_config,
            resolve_active_user(app_config=self.settings.app),
        )
        if resolved is None:  # unreachable with a non-None config; keeps mypy honest
            return
        self.bridge.update_coding_settings(
            resolved.command_allowlist,
            resolved.python_interpreter,
            resolved.scripting_enabled,
        )

    def _always_allow_command(self, pattern: str) -> None:
        """Add ``pattern`` to the active workspace's allowed commands, apply
        it to the running chat and add it to the saved list in
        workspaces.yaml at once ("always" means future chats too). Other
        unsaved edits in the panels, including to this list, stay unsaved.
        A workspace not yet on disk is only marked unsaved."""
        config = self._current_workspace_config
        if config is None or not pattern:
            return
        if pattern not in config.command_allowlist:
            config.command_allowlist = [*config.command_allowlist, pattern]
        self.security_panel.set_settings(
            safety_mode=config.safety,
            scripting_enabled=config.scripting_enabled,
            command_allowlist=config.command_allowlist,
            python_interpreter=config.python_interpreter,
            global_allowlist=list(self.settings.app.command_allowlist),
        )

        def add_pattern(saved: WorkspaceConfig) -> None:
            if pattern not in saved.command_allowlist:
                saved.command_allowlist = [*saved.command_allowlist, pattern]

        if self._save_workspace_fields({}, mutate=add_pattern, create_if_missing=False):
            note = "saved"
            # Saved now, so no longer an unsaved edit of this window.
            baseline = self._workspace_baseline
            if baseline is not None and pattern not in baseline.command_allowlist:
                baseline.command_allowlist = [*baseline.command_allowlist, pattern]
        else:
            self._set_workspace_unsaved(True)
            note = "Save to Workspace to keep it"
        resolved = resolve_workspace_for_user(
            config, resolve_active_user(app_config=self.settings.app)
        )
        if resolved is not None:
            self.bridge.update_coding_settings(
                resolved.command_allowlist,
                resolved.python_interpreter,
                resolved.scripting_enabled,
            )
        self.statusBar().showMessage(
            f"'{pattern}' added to the allowed commands of workspace {config.name} ({note})",
            8000,
        )
        self._refresh_section_summaries()

    def _on_save_folders_to_workspace(self) -> None:
        if self._current_workspace_config is None:
            self.statusBar().showMessage("No active workspace to save folders to", 5000)
            return
        # A field still being typed in has not reported its edit yet (on
        # macOS a click does not move focus off it).
        self.security_panel.commit_pending_edits()
        draft = self._current_workspace_config
        baseline = self._workspace_baseline or copy.deepcopy(draft)
        # Only the fields edited here are written; what another window or
        # the workspace editor saved since is kept (merge_workspace_fields).
        asked: set[str] = set()
        keep_mine: set[str] = set()
        on_disk = self._saved_workspace_on_disk(draft.name)
        if on_disk is not None:
            _, conflicts = merge_workspace_fields(baseline, draft, on_disk, PANEL_WORKSPACE_FIELDS)
            if conflicts:
                choice = self._ask_save_conflict(draft.name, conflicts)
                if choice is None:
                    return
                asked = set(conflicts)
                if choice:
                    keep_mine = set(conflicts)

        def apply_edits(saved: WorkspaceConfig) -> None:
            # Runs under the config lock on the workspace as saved now.
            merged, late_conflicts = merge_workspace_fields(
                baseline, draft, saved, PANEL_WORKSPACE_FIELDS
            )
            # A conflict that appeared after the question: Save wins.
            for field_name in keep_mine | (set(late_conflicts) - asked):
                merged[field_name] = copy.deepcopy(getattr(draft, field_name))
            for field_name, value in merged.items():
                setattr(saved, field_name, value)

        if not self._save_workspace_fields({}, mutate=apply_edits):
            return
        written = self.settings.workspaces.workspaces[draft.name]
        previous = copy.deepcopy(draft)
        taken_in = [
            field_name
            for field_name in PANEL_WORKSPACE_FIELDS
            if getattr(written, field_name) != getattr(draft, field_name)
        ]
        for field_name in PANEL_WORKSPACE_FIELDS:
            setattr(draft, field_name, copy.deepcopy(getattr(written, field_name)))
        self._workspace_baseline = copy.deepcopy(written)
        if taken_in:
            self._show_workspace_in_panels()
            self._push_workspace_changes_to_session(previous, draft)
            self._refresh_section_summaries()
        self._set_workspace_unsaved(False)
        message = f"Saved to workspace {draft.name} — future chats in it start this way too"
        if taken_in:
            message += f"; also took in changes saved elsewhere ({_panel_field_labels(taken_in)})"
        self.statusBar().showMessage(message, 8000 if taken_in else 5000)

    def _saved_workspace_on_disk(self, name: str) -> WorkspaceConfig | None:
        """Workspace ``name`` as workspaces.yaml holds it now, or None when
        it is not there or the file cannot be read (the save that follows
        reports that)."""
        try:
            return load_workspaces_config().workspaces.get(name)
        except (ConfigFileError, OSError):
            return None

    def _ask_save_conflict(self, name: str, conflicts: list[str]) -> bool | None:
        """Ask which value to save for fields changed both here and, since
        this window loaded them, elsewhere. True keeps this window's, False
        the saved ones, None cancels the save."""
        box = QMessageBox(self)
        box.setWindowTitle("Workspace Changed Elsewhere")
        box.setIcon(QMessageBox.Icon.Question)
        box.setTextFormat(Qt.TextFormat.PlainText)  # holds a workspace name
        box.setText(
            f"Workspace {name} was saved from another window or the workspace editor "
            f"after this window loaded it, with different settings for "
            f"{_panel_field_labels(conflicts)}. Which do you want to keep?"
        )
        mine = box.addButton("Save Mine", QMessageBox.ButtonRole.AcceptRole)
        theirs = box.addButton("Keep the Saved", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(mine)
        box.exec()
        clicked = box.clickedButton()
        if clicked is mine:
            return True
        if clicked is theirs:
            return False
        return None

    # --- skills ---------------------------------------------------------------

    def _refresh_skills_panel(self) -> None:
        """List the skills folder, ticking what the running chat has loaded
        (workspace skills, ``--skills`` and MCP-attached ones alike). Runs
        after ``_refresh_folder_display``, which sets
        ``_current_workspace_config``."""
        session = self.bridge.session
        self.skills_panel.set_skills(
            [_skill_data(info) for info in list_skills(skills_dir())],
            session.skill_names if session is not None else [],
        )
        self.skills_panel.set_unsaved(False)
        self.skills_panel.set_save_enabled(self._current_workspace_config is not None)
        self.skills_panel.setEnabled(session is not None)

    def _on_skills_changed(self, names: list[str]) -> None:
        self.skills_panel.set_unsaved(self._current_workspace_config is not None)
        self.bridge.update_skills(names)

    def _on_skills_reload_requested(self) -> None:
        """Re-scan the folder (new skill files show up) and re-apply the
        ticked set, which re-reads each file — so editing a skill doesn't
        need a new chat."""
        checked = self.skills_panel.checked_skills()
        self.skills_panel.set_skills(
            [_skill_data(info) for info in list_skills(skills_dir())], checked
        )
        self.bridge.update_skills(self.skills_panel.checked_skills())

    def _on_skills_applied(self, summary: str) -> None:
        self.statusBar().showMessage(summary, 8000)

    def _on_skills_apply_failed(self, message: str) -> None:
        self.statusBar().showMessage(f"Skills not applied to this chat: {message}", 8000)

    def _on_save_skills_to_workspace(self) -> None:
        if self._current_workspace_config is None:
            self.statusBar().showMessage("No active workspace to save skills to", 5000)
            return
        base = list(self._current_workspace_config.skills)
        mine = self.skills_panel.checked_skills()

        def merge_skills(saved) -> None:
            saved.skills = merge_list_edits(base, mine, saved.skills)

        if not self._save_workspace_fields({}, mutate=merge_skills, also_takes=("skills",)):
            return
        self.skills_panel.set_unsaved(False)
        kept = [name for name in self._current_workspace_config.skills if name not in mine]
        message = (
            f"Saved skills to workspace {self._current_workspace_config.name} — "
            "future chats in it start with them too"
        )
        if kept:
            message += f"; kept {', '.join(kept)}, added in another window"
        self.statusBar().showMessage(message, 8000)

    # --- quick tasks (B14) ---------------------------------------------------

    def _refresh_quick_tasks_panel(self) -> None:
        """Loads the active workspace's saved quick tasks — same "populate
        from ``_current_workspace_config``, empty/disabled with no active
        workspace" shape as ``_refresh_folder_display``. Quick tasks are
        workspace-scoped data (a routine-task list only makes sense tied to
        the source/target folders and skills that go with it), so there's
        nowhere to save a new one without an active workspace."""
        if self._current_workspace_config is not None:
            self.quick_tasks_panel.set_tasks(
                [
                    QuickTaskData(name=t.name, text=t.text)
                    for t in self._current_workspace_config.quick_tasks
                ]
            )
        else:
            self.quick_tasks_panel.set_tasks([])
        self.quick_tasks_panel.setEnabled(self._current_workspace_config is not None)

    def _on_quick_task_selected(self, text: str) -> None:
        """Double-click in the Quick Tasks panel — drops the template into
        the input box for the user to review/fill in details (a sample
        name, a scan number) before sending; never sent automatically. If
        the input box already has unsent text, confirm before discarding it
        rather than silently clobbering something the user was mid-typing."""
        if self.input_box.text().strip():
            answer = QMessageBox.question(
                self,
                "Replace Draft Message?",
                "The input box already has unsent text. Replace it with this quick task?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.input_box.set_text(text)

    def _on_quick_tasks_changed(self, tasks: list[QuickTaskData]) -> None:
        """Add/Edit/Delete in the panel already asked the user to confirm
        (or filled out the dialog) — this just persists the resulting full
        list straight back to the active workspace's own config, same
        "auto-save on every structured-record edit" shape as
        ``ConversationsSidebar``'s rename/delete (unlike the folder fields,
        which require an explicit "Save to Workspace" click since those are
        free-typed, easy to fat-finger)."""
        if self._current_workspace_config is None:
            # Reachable if the panel is somehow live without a workspace
            # (no session yet, or a session with no workspace): say so
            # rather than dropping the user's edit in silence.
            self.statusBar().showMessage(
                "Quick tasks are saved per workspace — start a session with a workspace first", 8000
            )
            self._logger.warning("quick task edit discarded: no active workspace")
            return
        # Merged with the list as saved now: tasks another window added or
        # removed since this one loaded them stay added or removed.
        base = list(self._current_workspace_config.quick_tasks)
        mine = [QuickTask(name=t.name, text=t.text) for t in tasks]

        def merge_tasks(saved) -> None:
            saved.quick_tasks = merge_list_edits(base, mine, saved.quick_tasks)

        if not self._save_workspace_fields({}, mutate=merge_tasks, also_takes=("quick_tasks",)):
            return
        if self._current_workspace_config.quick_tasks != mine:
            self._refresh_quick_tasks_panel()
        self._logger.info(
            "saved %d quick task(s) to workspace %s",
            len(self._current_workspace_config.quick_tasks),
            self._current_workspace_config.name,
        )

    # --- workspace notes -----------------------------------------------------

    def _refresh_notes_panel(self) -> None:
        """Load the active workspace's notes — same "populate from
        ``_current_workspace_config``, empty and disabled without one"
        shape as ``_refresh_quick_tasks_panel``. ``NotesPanel.set_notes``
        flushes any pending save for the *outgoing* workspace first, so
        switching workspaces mid-sentence can't write one workspace's notes
        into another."""
        text = self._current_workspace_config.notes if self._current_workspace_config else ""
        # Only when it differs: resetting identical text would move the
        # cursor of someone typing whenever another field was taken in.
        if self.notes_panel.notes() != text:
            self.notes_panel.set_notes(text)
        self.notes_panel.setEnabled(self._current_workspace_config is not None)

    def _on_notes_changed(self, text: str) -> None:
        """Persist the notepad. Debounced by ``NotesPanel`` (this fires a
        beat after typing stops, not per keystroke), then saved the same
        auto-save way quick tasks are."""
        if self._current_workspace_config is None:
            self.statusBar().showMessage(
                "Notes are saved per workspace — start a session with a workspace first", 8000
            )
            self._logger.warning("workspace notes edit discarded: no active workspace")
            return
        base = self._current_workspace_config.notes
        elsewhere: list[str] = []

        def merge_notes(saved) -> None:
            # Notes are free text, so a change made here and one made in
            # another window since this one loaded the notes cannot both be
            # kept automatically; the saved text is left for the question.
            if saved.notes in (base, text):
                saved.notes = text
            else:
                elsewhere.append(saved.notes)

        if not self._save_workspace_fields({}, mutate=merge_notes):
            return
        if elsewhere and not self._resolve_notes_conflict(text, elsewhere[0]):
            return
        self._current_workspace_config.notes = text
        self._logger.info(
            "saved %d chars of notes to workspace %s",
            len(text),
            self._current_workspace_config.name,
        )

    def _resolve_notes_conflict(self, mine: str, theirs: str) -> bool:
        """The notes were changed here and in another window. Ask which to
        keep; True when this window's text was saved."""
        name = self._current_workspace_config.name
        box = QMessageBox(self)
        box.setWindowTitle("Notes Changed in Another Window")
        box.setIcon(QMessageBox.Icon.Question)
        box.setTextFormat(Qt.TextFormat.PlainText)  # holds a workspace name
        box.setText(
            f"The notes of workspace {name} were also changed in another AIDA window. "
            "Which do you want to keep?"
        )
        box.setDetailedText(f"Notes saved in the other window:\n\n{theirs}")
        keep_mine = box.addButton("Keep Mine", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Use the Other Window's", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep_mine)
        box.exec()
        if box.clickedButton() is keep_mine:
            return self._save_workspace_fields({"notes": mine})
        self._current_workspace_config.notes = theirs
        self.notes_panel.set_notes(theirs)
        return False

    # --- column widths --------------------------------------------------------

    def _restore_splitter_sizes(self) -> None:
        """Apply the saved column widths, or the default proportions.

        A saved layout is only honored if it still describes this window:
        the right number of columns, no negative widths, and not
        everything collapsed to zero (which would open the app to a blank
        window with no obvious way back)."""
        saved = list(self.settings.app.splitter_sizes)
        count = self._splitter.count()
        if len(saved) == count and all(size >= 0 for size in saved) and any(saved):
            self._splitter.setSizes(saved)
            self._sync_view_menu()
            return
        if saved:
            self._logger.info("ignoring unusable saved splitter_sizes %r", saved)
        total = max(self.width(), DEFAULT_WINDOW_SIZE.width())
        weights = DEFAULT_COLUMN_WEIGHTS
        self._splitter.setSizes([total * weight // sum(weights) for weight in weights])
        self._sync_view_menu()

    def _sync_view_menu(self) -> None:
        """Tick the View menu's column entries to match the live layout —
        the width can change by drag as easily as by menu."""
        sizes = self._splitter.sizes()
        for index, action in self._column_actions.items():
            is_open = sizes[index] > COLLAPSED_COLUMN_WIDTH
            action.setChecked(is_open)
            self._splitter.set_column_open(index, is_open)

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        """Debounced save: ``splitterMoved`` fires continuously while the
        handle is dragged, and each save rewrites config.yaml. Saved a beat
        after the drag stops rather than only on close, for the same reason
        ``_on_section_toggled`` saves immediately — a layout the user
        arranged by hand should survive a crash, not only a clean exit."""
        self._splitter_save_timer.start()
        self._sync_view_menu()

    def _save_splitter_sizes(self) -> None:
        sizes = self._splitter.sizes()
        if sizes == list(self.settings.app.splitter_sizes):
            return
        self.settings.app.splitter_sizes = sizes
        if self._is_new_window:
            # Like its geometry (closeEvent): the saved layout belongs to the
            # primary window, which a New Window must not rearrange.
            return
        self._save_app_fields("splitter_sizes")

    def _on_toggle_conversations_column(self) -> None:
        self._toggle_column(CONVERSATIONS_COLUMN)

    def _on_toggle_session_column(self) -> None:
        self._toggle_column(SESSION_COLUMN)

    def _toggle_column(self, index: int) -> None:
        """Show or hide one side column from the View menu.

        The counterpart to dragging a column shut: a pane dragged to zero
        width has no handle left worth finding, so the menu is how it comes
        back. Reopening restores the column's last non-zero width when
        there is one, so hide/show is not a way to lose a chosen width."""
        sizes = self._splitter.sizes()
        if sizes[index] > COLLAPSED_COLUMN_WIDTH:
            self._remembered_column_widths[index] = sizes[index]
            sizes[index] = 0
        else:
            total = sum(sizes) or self.width()
            restored = self._remembered_column_widths.get(
                index, total * DEFAULT_COLUMN_WEIGHTS[index] // sum(DEFAULT_COLUMN_WEIGHTS)
            )
            # The space comes from the chat column, the one that stretches.
            # No exact arithmetic needed: setSizes normalizes the list to
            # the splitter's real width, and each column's own minimum
            # width still applies on top.
            sizes[CHAT_COLUMN] = max(sizes[CHAT_COLUMN] - restored, MIN_CHAT_WIDTH)
            sizes[index] = restored
        self._splitter.setSizes(sizes)
        self._sync_view_menu()
        self._save_splitter_sizes()

    def _reset_column_widths(self) -> None:
        """Back to the default proportions — the escape hatch for a layout
        dragged into a state the user cannot undo by hand (both side
        columns shut, or one dragged so wide the handles bunch up)."""
        self.settings.app.splitter_sizes = []
        self._remembered_column_widths.clear()
        self._restore_splitter_sizes()
        self._save_splitter_sizes()

    # --- tool-call display ---------------------------------------------------

    def _apply_tool_display_mode(self) -> None:
        """Push the saved mode into the transcript and tick the menu.

        Called once at startup and after every change. An unrecognized
        value — a hand-edited config.yaml, or a setting written by a newer
        AIDA — falls back to the default here rather than reaching the
        widget, so config can never leave the user with a transcript whose
        state no menu item claims.
        """
        mode = self.settings.app.tool_call_display
        if mode not in TOOL_CALL_DISPLAY_MODES:
            self._logger.info(
                "ignoring unrecognized tool_call_display %r; using %r",
                mode,
                DEFAULT_TOOL_CALL_DISPLAY,
            )
            mode = DEFAULT_TOOL_CALL_DISPLAY
            self.settings.app.tool_call_display = mode
        self.chat_panel.set_tool_display_mode(mode)
        self._tool_display_actions[mode].setChecked(True)

    def _on_tool_display_mode_chosen(self, action: QAction) -> None:
        mode = action.data()
        if mode == self.settings.app.tool_call_display:
            return
        self.settings.app.tool_call_display = mode
        self.chat_panel.set_tool_display_mode(mode)
        # Saved immediately rather than on close, same reason
        # _on_section_toggled is: a setting the user changed by hand should
        # survive a crash, not only a clean exit.
        self._save_app_fields("tool_call_display")

    # --- collapsible session panels ------------------------------------------

    def _on_section_toggled(self, title: str, collapsed: bool) -> None:
        """Remember which right-hand panels the user keeps collapsed.

        Saved immediately rather than on close, for the same reason
        ``_save_last_session_selection`` is: a setting the user changed by
        hand should survive a crash or a force-quit, not only a clean exit.
        """
        collapsed_panels = [t for t in self.settings.app.collapsed_panels if t != title]
        if collapsed:
            collapsed_panels.append(title)
        self.settings.app.collapsed_panels = collapsed_panels
        self._save_app_fields("collapsed_panels")
        self._refresh_section_summaries()

    def _refresh_section_summaries(self) -> None:
        """Recompute the one-line summaries collapsed sections show. Called
        on collapse and wherever a panel changes without the user touching
        it (session start, MCP status, a knowledge base build)."""
        for section in self._sections.values():
            section.refresh_summary()

    # --- MCP management (Phase 7) -------------------------------------------

    def open_mcp_management_dialog(self, server: str | None = None, tab: str = "Details") -> None:
        """Opens with ``self.bridge`` even if it's still mid-startup or has
        zero MCP servers configured yet — the dialog handles a ``None``
        ``bridge.mcp_manager`` gracefully (every server shows "stopped",
        every live action is a no-op until a manager exists), and
        ``ChatBridge._ensure_mcp_manager`` creates one lazily the moment
        "Add Server" + "Start" is actually used. ``server`` and ``tab``
        open it on one server's tab (the MCP section's right-click menu)."""
        dialog = McpManagementDialog(self.settings, self.bridge, skills_dir(), self)
        if server:
            dialog.select_server(server, tab=tab)
        dialog.exec()
        if dialog.workspaces_changed:
            # A workspace's MCP group was set from the Groups dialog; take it
            # in the way an edit in the workspace editor is taken in.
            self._refresh_workspace_selector()
            self._reload_workspace_after_editor()
        self._refresh_mcp_panel()

    # --- Knowledge base management (Phase 8) --------------------------------

    def open_knowledge_management_dialog(self) -> None:
        dialog = KnowledgeManagementDialog(self.settings, self.bridge, self)
        dialog.exec()
        self._refresh_knowledge_panel()

    def _refresh_knowledge_panel(self) -> None:
        """The active workspace's knowledge bases with their chunk counts.
        A name the workspace lists but knowledge.yaml no longer has is left
        out (startup already warned about it)."""
        config = self._current_workspace_config
        names = [
            name
            for name in (config.knowledge_bases if config else [])
            if name in self.settings.knowledge.knowledge_bases
        ]
        rows = []
        for name in names:
            try:
                count = chunk_count_for(name)
            except Exception:  # noqa: BLE001 - an unreadable index must not break the panel
                self._logger.exception("could not count chunks of knowledge base %r", name)
                count = 0
            rows.append((name, count))
        self.knowledge_panel.set_knowledge_bases(rows)
        self.knowledge_panel.setEnabled(config is not None)
        self._refresh_section_summaries()

    def _on_kb_ingest_requested(self, name: str, *, rebuild: bool) -> None:
        kb = self.settings.knowledge.knowledge_bases.get(name)
        if kb is None or self.knowledge_panel.is_busy:
            return
        profile, problem = ingest_embedding_profile(self.settings, kb)
        if problem is not None:
            QMessageBox.warning(self, *problem)
            return
        if rebuild:
            answer = QMessageBox.question(
                self,
                "Rebuild Knowledge Base",
                plain_text_html(
                    f"Re-index every file in {name} from scratch? With a remote embedding "
                    "profile this sends every file again and can take a while. Update only "
                    "indexes new and changed files."
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        start = self.bridge.rebuild_knowledge_base if rebuild else self.bridge.update_knowledge_base
        # The bridge refuses a second build of one knowledge base (one may
        # have been started from Configure → Knowledge Bases…).
        if start(kb, profile) is False:
            self.statusBar().showMessage(
                f"Knowledge base {name} is already being built — wait for it to finish", 8000
            )
            return
        verb = "Rebuilding" if rebuild else "Updating"
        self._kb_panel_ingest = name
        self.knowledge_panel.set_busy(True, f"{verb} {name}…")
        self.statusBar().showMessage(f"{verb} knowledge base {name}…")
        self._refresh_section_summaries()

    def _on_kb_ingest_finished(self, name: str, result: object) -> None:
        """Every build refreshes the chunk counts; only one started from the
        panel reports here (the dialog reports its own)."""
        if name == self._kb_panel_ingest:
            self._kb_panel_ingest = None
            self._release_kb_build_bridge()
            summary = ingest_summary(name, result)
            self.knowledge_panel.set_busy(False, summary)
            self.statusBar().showMessage(summary, 8000)
            for title, message in ingest_warnings(name, result):
                QMessageBox.warning(self, title, plain_text_html(message))
        self._refresh_knowledge_panel()

    def _on_kb_ingest_failed(self, name: str, error: str) -> None:
        if name != self._kb_panel_ingest:
            return
        self._kb_panel_ingest = None
        self._release_kb_build_bridge()
        self.knowledge_panel.set_busy(False, f"{name}: failed — {error}")
        self._refresh_section_summaries()
        QMessageBox.warning(
            self, "Knowledge Base Build Failed", plain_text_html(f"{name}: {error}")
        )

    def _on_kb_ingest_progress(self, name: str, done: int, total: int) -> None:
        if name == self._kb_panel_ingest:
            self.knowledge_panel.set_progress(done, total)

    def _on_kb_cancel_requested(self) -> None:
        name = self._kb_panel_ingest
        if name is None:
            return
        # A build started before New Chat runs on the retired bridge.
        bridge = self._kb_build_bridge or self.bridge
        bridge.cancel_knowledge_build(name)

    def _on_kb_ingest_cancelled(self, name: str, done: int, total: int) -> None:
        if name != self._kb_panel_ingest:
            self._refresh_knowledge_panel()
            return
        self._kb_panel_ingest = None
        self._release_kb_build_bridge()
        noun = "file" if total == 1 else "files"
        summary = (
            f"{name}: cancelled after {done:,} of {total:,} {noun}. "
            "Those stay indexed; Update carries on from there."
        )
        self.knowledge_panel.set_busy(False, summary)
        self.statusBar().showMessage(summary, 8000)
        self._refresh_knowledge_panel()

    def _release_kb_build_bridge(self) -> None:
        """Let go of a retired bridge kept only to report a knowledge base
        build (see ``_restart_session``)."""
        bridge, self._kb_build_bridge = self._kb_build_bridge, None
        if bridge is not None:
            bridge.disconnect(self)
            bridge.deleteLater()

    # --- provider/embedding profiles (U2) -------------------------------------

    def open_profiles_dialog(self) -> None:
        """Opens with ``self.bridge`` even mid-startup, same reasoning as
        ``open_mcp_management_dialog`` — "Test" is a no-op until a bridge
        exists, but Add/Edit/Remove never depended on one."""
        dialog = ProfilesDialog(self.settings, self.bridge, self)
        dialog.exec()
        # A profile may have been added/removed/renamed — every selector
        # and dependent dialog that lists profile names needs to see it.
        self._refresh_profile_selector()

    # --- workspaces (U1) ------------------------------------------------------

    def open_workspace_management_dialog(self) -> None:
        # The editor keeps a workspace's notes as saved; a note still
        # waiting for its debounced save is saved first.
        self.notes_panel.flush()
        dialog = WorkspaceManagementDialog(self.settings, skills_dir(), self)
        dialog.exec()
        self._refresh_workspace_selector()
        self._reload_workspace_after_editor()

    # --- workflows (Phase 10) --------------------------------------------------

    def open_workflow_management_dialog(self) -> None:
        dialog = WorkflowManagementDialog(self.settings, self)
        dialog.exec()

    def _on_save_conversation_as_workflow(self) -> None:
        """Derives one step per user message already in the live
        conversation and opens the same Add-workflow form the Workflows…
        dialog uses, pre-filled — a plain read of ``session.messages``, so
        (unlike Compact Conversation) this needs no busy-guard: it cannot
        corrupt anything a running turn depends on, at worst it just
        snapshots a conversation that is still mid-turn."""
        session = self.bridge.session
        if session is None:
            QMessageBox.information(self, "No Active Session", "Start a conversation first.")
            return
        prompts = [m.content for m in session.messages if m.role == "user" and m.content.strip()]
        if not prompts:
            QMessageBox.information(
                self, "Nothing to Save", "This conversation has no user messages yet."
            )
            return
        workspace_name = session.recorder.workspace_name if session.recorder else None
        draft = WorkflowConfig(
            name="",
            workspace=workspace_name or "",
            steps=[WorkflowStep(prompt=text) for text in prompts],
        )
        dialog = WorkflowFormDialog(
            settings=self.settings, workflow=draft, is_edit=False, parent=self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        config = dialog.result_config()
        if config.name in list_workflow_names():
            QMessageBox.warning(
                self,
                "Already Exists",
                plain_text_html(f"A workflow named {config.name!r} already exists."),
            )
            return
        save_workflow(config)
        self.statusBar().showMessage(f"Saved workflow {config.name!r}", 8000)

    # --- code editor (Phase 9) -------------------------------------------------

    def open_code_editor_dialog(
        self, *, initial_text: str = "", initial_path: str | None = None
    ) -> None:
        """Opens blank from the toolbar button, pre-filled with a message's
        first code block via ``_on_code_editor_requested`` (a copy of its
        text, no file behind it), or — bug report: "code editor has no way
        in" — opened *at* a real file via ``initial_path`` (a chat file
        artifact's own "Open in Code Editor" button, see
        ``_on_open_in_code_editor_requested``), so Save/Run act on that
        file directly rather than a disconnected copy. Saved-scripts
        location and interpreter come from the active workspace, if any —
        both are optional (``CodeEditorDialog`` falls back to the user's
        home folder / ``sys.executable``)."""
        workspace = self._current_workspace_config
        dialog = CodeEditorDialog(
            initial_text=initial_text,
            initial_path=initial_path,
            saved_scripts_dir=workspace.resolved_saved_scripts_dir() if workspace else None,
            python_interpreter=workspace.python_interpreter if workspace else None,
            script_timeout_seconds=workspace.script_timeout_seconds
            if workspace
            else DEFAULT_RUN_TIMEOUT_SECONDS,
            bridge=self.bridge,
            parent=self,
        )
        dialog.exec()

    def _on_code_editor_requested(self, code: str) -> None:
        self.open_code_editor_dialog(initial_text=code)

    def _on_open_in_code_editor_requested(self, path: str) -> None:
        self.open_code_editor_dialog(initial_path=path)

    def _on_continue_requested(self) -> None:
        """The "Continue" button on a ``TruncationNotice``/iteration-cap
        ``ErrorBanner`` — sends exactly what a user would type by hand to
        resume a turn that ended before it meant to."""
        self._on_send_requested("Please continue where you left off.")

    # --- settings ------------------------------------------------------------

    def open_users_dialog(self) -> None:
        """File ▸ Manage Users…

        Two outcomes to tell apart. Choosing a *new* name is a switch, and
        goes through the same handler the toolbar box uses so both start a
        new chat identically. *Renaming* the name you are working under is
        not a switch — the open conversation was relabelled in place by the
        UPDATE — so it only carries the new name into the config and the
        toolbar; restarting there would cost the user their chat for a
        spelling fix.
        """
        with ConversationStore() as store:
            dialog = UsersDialog(store, self, active_user=self.settings.app.active_user or "")
            dialog.exec()
            switch_to = dialog.new_active_user
            renamed_from = getattr(dialog, "renamed_from", None)
            renamed_active = renamed_from is not None and renamed_from == (
                self.settings.app.active_user or ""
            )
            if switch_to is None and not dialog.changed:
                return

        if switch_to is not None:
            # Picking a name here and typing one in the toolbar must end in
            # exactly the same place, so this goes through the same handler
            # — including starting the new chat that a switch implies.
            # Remembered first, so the combo is repopulated *with* the new
            # name rather than having it appear only after the next refresh.
            self._remember_user(switch_to)
            self.user_selector.set_users(self._known_users(), current=switch_to)
            self._on_user_changed(switch_to)
            return

        if renamed_from is not None:
            remembered = [n for n in self.settings.app.known_users if n != renamed_from]
            renamed_to = getattr(dialog, "renamed_to", "")
            if renamed_to and renamed_to.casefold() not in {n.casefold() for n in remembered}:
                remembered.append(renamed_to)
            self.settings.app.known_users = remembered
            self._save_app_fields("known_users")

        if renamed_active:
            # A rename is *not* a switch: the open conversation was
            # relabelled in place by the UPDATE, so restarting the session
            # would cost the user their chat for what was a spelling fix.
            # Just carry the new name in the config and the toolbar.
            self.settings.app.active_user = dialog.renamed_to
            self._save_app_fields("active_user")
        self._refresh_conversations_sidebar()

    def _on_move_conversations_to_user(self, conversation_ids: list[str], user: str) -> None:
        """Sidebar ▸ right-click ▸ Move to User.

        The repair for having the wrong name selected when a chat was
        started — the mistake a free-text label makes easy, and the one
        thing ``rename_user`` cannot fix, since that moves everything a
        name owns.
        """
        from datetime import UTC, datetime

        with ConversationStore() as store:
            moved = store.set_conversation_user(
                conversation_ids, user, timestamp=datetime.now(UTC).isoformat()
            )
        if user:
            self._remember_user(user)
        where = f"user {user!r}" if user else "no user"
        self.statusBar().showMessage(f"Moved {moved} conversation(s) to {where}", 6000)
        self._refresh_conversations_sidebar()

    def _known_users(self) -> list[str]:
        """Names the conversations carry, plus names declared but not yet
        used, case-insensitively sorted.

        The union is the point. A conversation row is created empty and
        deleted again if nothing is ever sent, so a name that only had an
        unused conversation behind it would vanish the moment the user
        switched away — which is exactly what happened. The remembered list
        can only add, never subtract, so it cannot contradict the database.
        """
        with ConversationStore() as store:
            from_db = store.known_users()
        merged = {name.casefold(): name for name in self.settings.app.known_users}
        merged.update({name.casefold(): name for name in from_db})
        return sorted(merged.values(), key=str.casefold)

    def _remember_user(self, name: str) -> None:
        """Keep a declared name across the restart that follows choosing
        it. Case-insensitive so picking "jan" after "Jan" does not leave
        both in the toolbar."""
        name = (name or "").strip()
        if not name:
            return
        existing = {n.casefold() for n in self.settings.app.known_users}
        if name.casefold() in existing:
            return
        self.settings.app.known_users = [*self.settings.app.known_users, name]
        self._save_app_fields("known_users")

    def open_settings_dialog(self) -> None:
        """Run Settings and save the fields the user changed in it.

        Only those fields are written, over config.yaml as saved now, so
        what another AIDA window saved, and this window's own bookkeeping
        saved while the dialog was open, is kept. A list the user edited
        (allowed folders, allowed commands) keeps what the other window
        added to it."""
        # A copy: this window's bookkeeping may change self.settings.app
        # while the dialog is open, and that is not an edit made in it.
        opened_with = copy.deepcopy(self.settings.app)
        dialog = SettingsDialog(
            opened_with,
            self.settings.providers.profiles,
            self,
            chat_profile_name=self.bridge.session.profile_name
            if self.bridge.session is not None
            else None,
        )
        if not dialog.exec():
            return
        previous_safety_mode = self.settings.app.default_safety_mode
        edited = dialog.updated_app_config()
        changed = [
            f.name
            for f in dataclasses.fields(AppConfig)
            if getattr(edited, f.name) != getattr(opened_with, f.name)
        ]
        saved = self._save_settings_dialog_fields(opened_with, edited, changed)
        for name in changed:
            setattr(self.settings.app, name, copy.deepcopy(getattr(saved, name)))
        # U3: the global default gets the same one-time relaxed-mode
        # warning a workspace's own safety field already shows on the
        # CLI/GUI workspace editor (relaxed_mode_warning_if_newly_enabled)
        # — flipping the *default* every new workspace inherits deserves
        # the same heads-up as flipping one workspace's own setting.
        relaxed_warning = relaxed_mode_warning_if_newly_enabled(
            previous_safety_mode, self.settings.app.default_safety_mode
        )
        apply_font_size(
            QApplication.instance(), self.settings.app
        )  # takes effect immediately, no restart
        # Bug report: the chat transcript's font stayed fixed while every
        # other panel picked up the new size immediately — see
        # ChatPanel.refresh_fonts' docstring for why the transcript needs
        # an explicit nudge that the rest of the UI does not.
        self.chat_panel.refresh_fonts()
        # "Change the debug level so I can help with console report" (bug
        # report): configure_logging is safe to call again — it only
        # adjusts the "aida" logger tree's level, doesn't duplicate
        # handlers (see its docstring) — so a log-level change here takes
        # effect immediately, same as the font size above, instead of only
        # applying on the next launch.
        configure_logging(self.settings.app.log_level)
        self._apply_app_settings_to_session()
        if relaxed_warning:
            QMessageBox.warning(self, "Relaxed Mode", plain_text_html(relaxed_warning))

    def _apply_app_settings_to_session(self) -> None:
        """Make the running chat and the panels follow ``self.settings.app``:
        after Settings → OK, and when another window saved config.yaml. All
        of these take effect at once rather than at the next launch."""
        app = self.settings.app
        if self.bridge.session is not None:
            self.bridge.session.loop.max_iterations = app.max_agent_iterations
            self.bridge.session.loop.auto_continue_on_stall = app.auto_continue_on_stall
            self.bridge.session.loop.loop_nudge_threshold = app.loop_nudge_threshold
        # The guard's roots and allowed commands were fixed at session start
        # (bug report, 2026-11); the session ignores an unchanged list.
        self.bridge.update_global_allowed_folders(app.allowed_folders)
        self.bridge.update_global_command_allowlist(app.command_allowlist)
        self.security_panel.set_global_allowlist(list(app.command_allowlist))
        # The scheduler reads its quiet period from this live object each tick.
        self.scheduler_bridge.activity.quiet_period_seconds = app.scheduler_quiet_period_seconds

    # --- config files changed by another window ------------------------------

    def _on_config_changed_elsewhere(self, keys: set[str]) -> None:
        """``ConfigStore`` took in changes another AIDA window saved (a
        reload, or a save of ours that merged them). Redrawn on the next
        turn of the event loop, and never under an open dialog."""
        self._pending_config_changes |= keys
        QTimer.singleShot(0, self, self._apply_config_changes)

    def _poll_config_files(self) -> None:
        """Take in config files another window saved. Paused while a dialog
        is open: it reads the files itself when it opens, and its list must
        not change under the user's hands."""
        if self._closing or QApplication.activeModalWidget() is not None:
            return
        self.config_store.reload_changed()
        self._apply_config_changes()

    def _apply_config_changes(self) -> None:
        if (
            self._closing
            or not self._pending_config_changes
            or QApplication.activeModalWidget() is not None
        ):
            return
        keys, self._pending_config_changes = self._pending_config_changes, set()
        if "workspaces" in keys:
            # A notes edit still waiting to be saved is saved first, against
            # the notes this window loaded, so a change from the other window
            # is asked about rather than overwritten.
            self.notes_panel.flush()
            self._refresh_workspace_selector()
            self._reload_workspace_after_editor()
        if "providers" in keys:
            self._refresh_profile_selector()
        if "mcp" in keys:
            self._refresh_mcp_panel()
        if "knowledge" in keys:
            self._refresh_knowledge_panel()
        if "app" in keys:
            self._apply_app_settings_to_session()
            self._refresh_conversations_sidebar()
        names = ", ".join(_CONFIG_FILE_LABELS[key] for key in sorted(keys))
        self.statusBar().showMessage(f"Took in changes saved in another AIDA window: {names}", 6000)

    def _save_settings_dialog_fields(
        self, opened_with: AppConfig, edited: AppConfig, changed: list[str]
    ) -> AppConfig:
        """Write the ``changed`` fields of ``edited`` to config.yaml and
        return the config as saved. A list field gets the user's additions
        and removals (``edited`` against ``opened_with``) applied to the
        file's list; any other field takes the user's value. When the write
        fails, ``edited`` is returned: the change still applies to this
        window, and a message says it was not saved."""
        if not changed:
            return edited

        def apply_edits(cfg: AppConfig) -> None:
            for name in changed:
                mine, theirs = getattr(edited, name), getattr(cfg, name)
                if isinstance(mine, list) and isinstance(theirs, list):
                    base = getattr(opened_with, name)
                    value = merge_list_edits(base if isinstance(base, list) else [], mine, theirs)
                else:
                    value = mine
                setattr(cfg, name, copy.deepcopy(value))

        try:
            return self.config_store.update_app(mutate=apply_edits)
        except (ConfigFileError, ConfigLockTimeoutError, OSError) as exc:
            QMessageBox.warning(
                self,
                "Settings Not Saved",
                plain_text_html(
                    f"The settings apply to this window but could not be saved:\n\n{exc}"
                ),
            )
            return edited

    # --- shutdown ----------------------------------------------------------

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._closing = True
        self._config_poll_timer.stop()
        # Notes are saved a beat after typing stops (NotesPanel debounces),
        # so quitting immediately after the last keystroke would otherwise
        # drop that keystroke on the floor.
        self.notes_panel.flush()
        if not self._is_new_window:
            # A --new-window window never owned the saved geometry: writing
            # its (deliberately smaller) state back would move the
            # *primary* window's remembered position every time it was closed.
            capture_window_state(self, self.settings.app)
            # The debounce timer may still be pending from a drag the user
            # made a moment before quitting.
            self.settings.app.splitter_sizes = self._splitter.sizes()
            self._save_app_fields(
                "window_width", "window_height", "window_x", "window_y", "splitter_sizes"
            )
        self._flush_dialog_sizes()
        conversation_id = self._active_conversation_id(self.bridge)
        # Phase 10: stopped *before* the chat bridge, not after. The
        # scheduler outlives every bridge replacement (nothing else ever
        # tears it down), and stopping it first means no tick can start a
        # new run against a session that is in the middle of being closed.
        self.scheduler_bridge.stop()
        self.bridge.shutdown()
        # Same cleanup as _restart_session — quitting on a conversation
        # nothing was ever typed into shouldn't leave it behind either.
        self._delete_conversation_if_empty(conversation_id)
        dialog_sizes.detach()
        super().closeEvent(event)


__all__ = ["MainWindow"]
