"""The main window's menu bar: File, View and Help, each action wired to a
``MainWindow`` slot. Split out of ``main_window`` because it is a long,
flat list of actions with no state of its own; the actions the window
needs later (Stop, Compact, the column toggles, the tool-call display
modes) are stored on the window as before."""

from __future__ import annotations

from typing import TYPE_CHECKING

from aida.ui.qt._qt import QAction, QActionGroup, QKeySequence, QMenu

if TYPE_CHECKING:
    from aida.ui.qt.main_window import MainWindow


def build_menu_bar(window: MainWindow) -> None:
    """U7 paper cut: "A menu bar (File/Help) with 'Open config folder',
    'Open records folder', 'Documentation', 'About' — cheap
    discoverability for exactly the folders users otherwise have to
    find by hand." The app previously had no menu bar at all — every
    action lived on the toolbar."""
    # Imported here: main_window imports this module.
    from aida.ui.qt.main_window import CONVERSATIONS_COLUMN, SESSION_COLUMN

    # ``menuBar().addMenu("&Title")`` instead of constructing the QMenu
    # with an explicit parent looks equivalent — Qt's own addMenu()
    # overload parents the new menu to the bar — but PySide6 6.9.x
    # hands the returned QMenu to Python's garbage collector anyway,
    # so the C++ menu is destroyed the moment the local name goes out
    # of scope and every later use raises "Internal C++ object
    # (QMenu) already deleted". Constructing with a parent first keeps
    # ownership on the C++ side on every supported PySide6.
    file_menu = QMenu("&File", window.menuBar())
    window.menuBar().addMenu(file_menu)
    # A second, independent AIDA GUI process (see the new_window
    # module). Ctrl+Shift+N, not Ctrl+N: Ctrl+N is New Chat, and two
    # window actions on one key make Qt fire neither.
    new_window_action = QAction("New Window", window)
    new_window_action.setShortcut(QKeySequence("Ctrl+Shift+N"))
    new_window_action.triggered.connect(window._on_new_window)
    file_menu.addAction(new_window_action)

    file_menu.addSeparator()

    open_config_action = QAction("Open Config Folder", window)
    open_config_action.triggered.connect(window._on_open_config_folder)
    file_menu.addAction(open_config_action)

    open_records_action = QAction("Open Records Folder", window)
    open_records_action.triggered.connect(window._on_open_records_folder)
    file_menu.addAction(open_records_action)

    # The user box on the toolbar is free text and nothing validates a
    # typed name, so "Jan"/"jan"/"Jam" split one person's history with
    # no way to repair it from inside the app. That is what this is
    # for — renaming (and merging) an existing label, or clearing one.
    manage_users_action = QAction("Manage Users…", window)
    manage_users_action.triggered.connect(window.open_users_dialog)
    file_menu.addAction(manage_users_action)

    open_attachments_action = QAction("Open Conversation Folder", window)
    open_attachments_action.triggered.connect(window._on_open_conversation_folder)
    file_menu.addAction(open_attachments_action)

    # Bug report: "Agents seem to be saving temporary files ... in
    # random places" — this is the one well-known scratch folder every
    # MCP server subprocess now gets launched in (aida.core.session,
    # aida.mcp.server), surfaced the same "cheap discoverability" way as
    # the config/records folders above so the user can find and clean
    # it out without hunting for it.
    open_scratch_action = QAction("Open Scratch Folder", window)
    open_scratch_action.triggered.connect(window._on_open_scratch_folder)
    file_menu.addAction(open_scratch_action)

    # Bug report: "the skills folder ... is hidden quite well in a
    # normally invisible folder". Skills are plain Markdown the user is
    # expected to write and edit by hand, but ~/.aida is not visible in
    # Finder/Explorer by default — the same discoverability gap the
    # three entries above already close for the other hidden folders.
    # The Skills dialog (MCP Servers… ▸ Skills) has its own Open Folder
    # button next to the path, for whoever is already in there.
    open_skills_action = QAction("Open Skills Folder", window)
    open_skills_action.triggered.connect(window._on_open_skills_folder)
    file_menu.addAction(open_skills_action)

    # Bug report: users doing a long instrument-run analysis wanted a
    # clean, window-contained snapshot of the current conversation (not
    # the always-on background transcript this session already keeps
    # in the configured Records folder) to drop into e.g. an Obsidian
    # vault — see aida.persistence.recorder.export_transcript_to.
    export_conversation_action = QAction("Export Conversation As…", window)
    export_conversation_action.triggered.connect(window._on_export_current_conversation)
    file_menu.addAction(export_conversation_action)

    file_menu.addSeparator()

    # Moving a setup between machines (planning/completed/portability.md) used to
    # be file-by-file copying out of ~/.aida, with no way to tell which
    # of it was safe to hand to someone else — a real mcp.json here had
    # an API key sitting in plain text in a server's env block. These
    # two write and read a bundle that carries the configuration,
    # tokenizes the machine-specific paths, and never carries a secret.
    export_setup_action = QAction("Export Setup…", window)
    export_setup_action.triggered.connect(window._on_export_setup)
    file_menu.addAction(export_setup_action)

    import_setup_action = QAction("Import Setup…", window)
    import_setup_action.triggered.connect(window._on_import_setup)
    file_menu.addAction(import_setup_action)

    file_menu.addSeparator()

    # PLAN.md §1.3 / planning/completed/context_management.md §3.4: GUI parity
    # with the CLI's /compact — summarize older turns at a natural task
    # boundary rather than only ever compacting automatically mid-turn.
    # Retained on window (it used to be a bare local) so _on_turn_started/
    # _on_turn_finished can disable it: compaction replaces the whole
    # message list after awaiting a summarization round trip, which run
    # against a live turn discards whatever that turn appended in the
    # meantime. ChatSession refuses it outright now, but a menu item
    # that is simply greyed out is a better answer than one that can be
    # clicked only to report an error.
    window.compact_action = QAction("Compact Conversation", window)
    window.compact_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
    window.compact_action.triggered.connect(window._on_compact_requested)
    file_menu.addAction(window.compact_action)

    # Phase 10: the other way a WorkflowConfig gets built, alongside
    # the Workflows… toolbar dialog's from-scratch Add — derives one
    # step per user message already in this conversation rather than
    # asking the user to retype prompts they already sent once.
    save_as_workflow_action = QAction("Save Conversation as Workflow…", window)
    save_as_workflow_action.triggered.connect(window._on_save_conversation_as_workflow)
    file_menu.addAction(save_as_workflow_action)

    # Bug report: "Left one is fixed width or hidden ... I cannot fit
    # this on smaller screens." Both side columns are now freely
    # resizable *and* collapsible by dragging their splitter handle —
    # which leaves one gap: a column dragged all the way shut has no
    # handle left that is easy to find. These are the way back, and the
    # way out of any layout that ended up unusable.
    view_menu = QMenu("&View", window.menuBar())
    window.menuBar().addMenu(view_menu)
    # Checkable rather than two "Show…"/"Hide…" pairs, so the menu also
    # *reports* the current layout; _sync_view_menu keeps the ticks
    # honest when the change came from a drag instead of from here.
    # Bound methods, not lambdas capturing ``window``: PySide connects a
    # bound method weakly, so the window stays collectable — a lambda
    # here kept a closed-over MainWindow alive past its test/teardown,
    # long enough for a queued startup_failed to reopen a modal on a
    # window nobody could see.
    window._column_actions: dict[int, QAction] = {}
    conversations_action = QAction("Conversations Column", window)
    conversations_action.setCheckable(True)
    conversations_action.setChecked(True)
    conversations_action.triggered.connect(window._on_toggle_conversations_column)
    view_menu.addAction(conversations_action)
    window._column_actions[CONVERSATIONS_COLUMN] = conversations_action

    session_action = QAction("Session Column", window)
    session_action.setCheckable(True)
    session_action.setChecked(True)
    session_action.triggered.connect(window._on_toggle_session_column)
    view_menu.addAction(session_action)
    window._column_actions[SESSION_COLUMN] = session_action

    view_menu.addSeparator()
    reset_widths_action = QAction("Reset Column Widths", window)
    reset_widths_action.triggered.connect(window._reset_column_widths)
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
    window._tool_display_group = QActionGroup(window)
    window._tool_display_group.setExclusive(True)
    window._tool_display_actions: dict[str, QAction] = {}
    for mode, label in (
        ("hidden", "Hidden"),
        ("grouped", "Grouped"),
        ("expanded", "Expanded"),
    ):
        action = QAction(label, window)
        action.setCheckable(True)
        action.setData(mode)
        window._tool_display_group.addAction(action)
        tool_calls_menu.addAction(action)
        window._tool_display_actions[mode] = action
    # Bound method, not a lambda capturing window — see the column
    # toggles' comment above for why that matters here.
    window._tool_display_group.triggered.connect(window._on_tool_display_mode_chosen)

    # Bug report: "the order of items in the top bar is not intuitive
    # ... should all the others actually be moved to the menu bar at
    # the top where we have File and View menus? It would be much
    # cleaner for beamline operations and normal users." All seven
    # configuration dialogs that used to sit on the toolbar live here
    # now, grouped by what they configure: first the four objects a
    # session is built out of (a workspace picks a provider, an MCP
    # group and knowledge bases), then the two that run work without
    # anyone watching, then the app itself.
    configure_menu = QMenu("&Configure", window.menuBar())
    window.menuBar().addMenu(configure_menu)

    workspaces_action = QAction("Workspaces…", window)
    workspaces_action.triggered.connect(window.open_workspace_management_dialog)
    configure_menu.addAction(workspaces_action)

    # U2/U1: provider/embedding profiles and workspaces were previously
    # only editable by hand-editing providers.yaml/workspaces.yaml — the
    # two config objects everything else (a session, a workspace, a
    # knowledge base) ultimately depends on.
    providers_action = QAction("Providers…", window)
    providers_action.triggered.connect(window.open_profiles_dialog)
    configure_menu.addAction(providers_action)

    mcp_action = QAction("MCP Servers…", window)
    mcp_action.triggered.connect(window.open_mcp_management_dialog)
    configure_menu.addAction(mcp_action)

    knowledge_action = QAction("Knowledge Bases…", window)
    knowledge_action.triggered.connect(window.open_knowledge_management_dialog)
    configure_menu.addAction(knowledge_action)

    configure_menu.addSeparator()

    # Phase 10: same "nothing to start/stop in the active session"
    # reasoning WorkspaceManagementDialog's own docstring gives for why
    # it needs no bridge — a workflow is a stored document, not
    # something running in this session either.
    workflows_action = QAction("Workflows…", window)
    workflows_action.triggered.connect(window.open_workflow_management_dialog)
    configure_menu.addAction(workflows_action)

    # Schedules run against whichever workspace their workflow names,
    # independent of the interactive session too.
    schedules_action = QAction("Schedules…", window)
    schedules_action.triggered.connect(window.open_schedule_management_dialog)
    configure_menu.addAction(schedules_action)

    # Last, and deliberately without a separator above it. Qt's default
    # TextHeuristicRole moves any action whose text starts with
    # "Settings" into the application menu on macOS (AIDA ▸ Settings…,
    # ⌘, — exactly where a Mac user looks for it), so on that platform
    # this item is not in the Configure menu at all and a separator
    # here would be left dangling at the bottom of it. On Windows and
    # Linux the role resolves to nothing and the item stays put.
    settings_action = QAction("Settings…", window)
    settings_action.setShortcut(QKeySequence("Ctrl+,"))
    settings_action.triggered.connect(window.open_settings_dialog)
    configure_menu.addAction(settings_action)

    help_menu = QMenu("&Help", window.menuBar())
    window.menuBar().addMenu(help_menu)
    docs_action = QAction("Documentation", window)
    docs_action.triggered.connect(window._on_open_documentation)
    help_menu.addAction(docs_action)

    about_action = QAction("About AIDA", window)
    about_action.triggered.connect(window._on_show_about)
    help_menu.addAction(about_action)

    # Two shortcut-only actions (Claude/ChatGPT-desktop-familiar), not
    # menu items — registered directly on the window (`window.addAction`)
    # rather than a QMenu, since there is nothing sensible to click.
    # Both are wired to a small wrapper method rather than the object
    # they act on directly: `window.bridge`/`window.input_box` don't exist
    # yet at this point in construction (`_build_menu_bar` runs first,
    # before either is built — see `__init__`/`_build_ui`), but a bound
    # method on `window` resolves its own attributes lazily, only when
    # actually triggered, by which point both exist.
    window.stop_action = QAction("Stop", window)
    window.stop_action.setShortcut(QKeySequence("Esc"))
    window.stop_action.setEnabled(False)  # enabled only while a turn is running
    window.stop_action.triggered.connect(window._on_stop_shortcut)
    window.addAction(window.stop_action)

    focus_input_action = QAction("Focus Input", window)
    focus_input_action.setShortcut(QKeySequence("Ctrl+L"))
    focus_input_action.triggered.connect(window._on_focus_input_shortcut)
    window.addAction(focus_input_action)


__all__ = ["build_menu_bar"]
