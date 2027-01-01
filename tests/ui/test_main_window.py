"""Integration tests for aida.ui.qt.main_window.MainWindow — the closest
thing to Phase 5's "flagship demo" acceptance criterion this sandbox can
automate: a real (offscreen) window, a real ChatBridge/AsyncLoopThread, a
real mock-mcp subprocess for the tool-call+image case (same as
test_keystone_image_roundtrip.py / test_phase4_acceptance.py), and only the
LLM itself scripted (MockProvider). What's NOT automated here — an actual
visual/manual smoke check on macOS/Windows, a real pyirena-mcp server, a
real Ollama model — is called out in planning/completed/phase05_gui.md instead of
silently skipped.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

from aida._docs import docs_url
from aida.config.settings import (
    McpConfig,
    McpServerConfig,
    ProviderProfile,
    QuickTask,
    Settings,
    WorkspaceConfig,
    WorkspacesConfig,
    load_app_config,
    load_settings,
    save_app_config,
)
from aida.core.confirmation import ConfirmAnswer
from aida.core.events import ContextTrimmed, ToolCallFinished, ToolCallStarted
from aida.persistence.store import ConversationStore
from aida.providers.base import Message
from aida.providers.mock import MockProvider, MockToolCall, MockTurn
from aida.ui.qt._qt import (
    QAction,
    QApplication,
    QDesktopServices,
    QDialog,
    QMenu,
    QMessageBox,
    QObject,
    Qt,
    QToolBar,
    Signal,
)
from aida.ui.qt.artifact_widgets import InlineImageWidget
from aida.ui.qt.chat_panel import MessageBubble
from aida.ui.qt.conversation_header import PLACEHOLDER_TITLE
from aida.ui.qt.conversations_sidebar import TITLE_ROLE
from aida.ui.qt.main_window import TOOLBAR_BUTTON_WIDTH, MainWindow
from aida.ui.qt.rich_text import plain_text_html
from aida.workspace.workspaces import get_workspace
from tests.ui._qt_test_utils import pump_until, save_settings

MOCK_SERVER_PATH = Path(__file__).resolve().parents[1] / "mock_mcp_server.py"


def _select_mode(combo, mode: str) -> None:
    """Pick a safety mode by its config word in a combo showing long names."""
    combo.setCurrentIndex(combo.findData(mode))


def _settings_with_profile(name: str = "mock-profile") -> Settings:
    settings = load_settings()
    settings.providers.profiles[name] = ProviderProfile(
        name=name, kind="openai_compat", model="mock-model"
    )
    # Off for the window tests in general. Auto-titling
    # (aida.core.session.ChatSession._maybe_update_title) makes a *second*
    # provider call after every turn, which both consumes a MockTurn the
    # test scripted for the turn itself and lands after the assertions'
    # own wait condition (the reply bubble appearing) — so a test reading
    # `provider.calls[-1]` for "what the turn sent" would race it. The
    # tests that are actually about naming turn it back on explicitly.
    settings.app.auto_title_conversations = False
    return settings


def _make_window(qapp, loop_thread, settings, monkeypatch, script, **start_kwargs):
    monkeypatch.setattr("aida.core.session.build_provider", lambda profile: MockProvider(script))
    window = MainWindow(settings, loop_thread, start_kwargs=start_kwargs)
    # Deliberately NOT `window.bridge.session is not None`: ChatBridge._start
    # (aida/ui/qt/bridge.py) sets `self.session` on the background loop
    # thread *before* emitting `session_ready`, so that attribute can
    # already be non-None on the Qt thread a moment before the queued
    # `session_ready` signal is actually delivered/processed here — i.e.
    # before MainWindow._on_session_ready (which calls chat_panel.load_history)
    # has run. Waiting on the status bar text instead, which
    # _on_session_ready/_on_startup_failed set as their last step, pins the
    # wait to "the handler actually ran". This was a real, timing-dependent
    # flake caught by running this file after other tests in the same
    # process (see planning/completed/phase05_gui.md's notes) — not just a theoretical
    # race.
    assert pump_until(
        qapp,
        lambda: (
            window.statusBar().currentMessage().startswith("Ready")
            or window.statusBar().currentMessage() == "Startup failed"
        ),
    )
    return window


def test_session_starts_and_completes_a_turn(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="hello from mock")],
        profile_name="mock-profile",
    )
    try:
        assert window.bridge.session is not None

        window.input_box.set_text("hi there")
        window.input_box._send_button.click()

        # Race fixed for Windows CI: widget_count reaching 2 (event_received
        # building the final bubble) and turn_finished (which flips is_busy
        # back off) are two separate signals emitted moments apart — on a
        # slower runner, waiting on widget_count alone could observe
        # is_busy still True for one more event-loop turn. Wait for both.
        assert pump_until(
            qapp, lambda: window.chat_panel.widget_count >= 2 and not window.input_box.is_busy
        )
        assert isinstance(window.chat_panel.widget_at(0), MessageBubble)
        assert window.chat_panel.widget_at(0).text == "hi there"
        assert window.chat_panel.widget_at(1).text == "hello from mock"
        assert not window.input_box.is_busy
    finally:
        window.close()


def test_profile_selector_shows_the_actual_active_profile_once_ready(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "I restored prior session and have selected local AI ...
    I suspect it must be using cloud (Argo)." _refresh_profile_selector()
    used to run exactly once, synchronously in __init__, *before*
    bridge.start()'s async session construction had resolved a profile —
    self.bridge.session was still None then, so the dropdown fell back to
    whichever profile sorts first alphabetically and was never corrected
    once the real session became ready. Configuring the started profile to
    sort *after* another one alphabetically would have shown the bug even
    for a brand-new (non-resumed) session."""
    settings = _settings_with_profile("z-profile")
    settings.providers.profiles["a-profile"] = ProviderProfile(
        name="a-profile", kind="openai_compat", model="m"
    )

    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="z-profile"
    )
    try:
        assert window.bridge.session.profile_name == "z-profile"
        assert window.profile_selector.current_profile() == "z-profile"
    finally:
        window.close()


def test_workspace_selector_shows_the_actual_active_workspace_once_ready(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: on startup the last workspace is clearly loaded (the
    folder display/MCP panel/session all reflect it correctly) but the
    toolbar's workspace dropdown shows "(no workspace)" regardless. Same
    root cause and same fix as
    ``test_profile_selector_shows_the_actual_active_profile_once_ready``:
    __init__'s one-time ``_refresh_workspace_selector()`` call runs right
    after ``bridge.start()`` kicks off session construction on the
    background loop, so ``self.bridge.session`` is still ``None`` at that
    point and the dropdown falls back to "(no workspace)" — and unlike the
    profile selector, nothing ever refreshed it again for a normal
    startup/resume, so it stayed wrong for the rest of the session even
    though the session itself was using the right workspace the whole
    time."""
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={"use-pyirena": WorkspaceConfig(name="use-pyirena", profile="mock-profile")}
    )

    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="hi")],
        workspace_name="use-pyirena",
    )
    try:
        assert window.bridge.session.recorder.workspace_name == "use-pyirena"
        assert window.workspace_selector.current_workspace() == "use-pyirena"
    finally:
        window.close()


def test_flagship_demo_tool_call_produces_inline_image(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Workspace w/ a real mock-mcp subprocess -> ask for a plot -> tool
    call -> real PNG -> ChatPanel shows a real InlineImageWidget with valid
    pixel data. This is the flagship demo's mechanics, automated."""
    settings = _settings_with_profile()
    settings.mcp = McpConfig(
        servers={
            "mock-mcp": McpServerConfig(
                name="mock-mcp",
                command=sys.executable,
                args=[str(MOCK_SERVER_PATH)],
                groups=["analysis"],
            )
        }
    )
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-pyirena": WorkspaceConfig(
                name="use-pyirena", profile="mock-profile", mcp_group="analysis"
            )
        }
    )

    script = [
        MockTurn(
            text="let me get that plot",
            tool_calls=[MockToolCall(name="mock-mcp__get_image", id="call_1")],
        ),
        MockTurn(text="here is the plot"),
    ]
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, script, workspace_name="use-pyirena"
    )
    try:
        window.input_box.set_text("plot dataset X")
        window.input_box._send_button.click()

        assert pump_until(
            qapp,
            lambda: any(
                isinstance(window.chat_panel.widget_at(i), InlineImageWidget)
                for i in range(window.chat_panel.widget_count)
            ),
            timeout=10.0,
        )

        image_widgets = [
            window.chat_panel.widget_at(i)
            for i in range(window.chat_panel.widget_count)
            if isinstance(window.chat_panel.widget_at(i), InlineImageWidget)
        ]
        assert len(image_widgets) == 1
        assert image_widgets[0].is_valid_image
        assert Path(image_widgets[0].path).exists()
    finally:
        window.close()


def test_user_selector_updates_config_and_stamps_the_restarted_conversation(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: settings.app.last_profile_name == "mock-profile")
        first_conversation_id = window.bridge.session.recorder.conversation_id

        # setCurrentText alone no longer emits: the selector commits on
        # Return / focus-out, not per keystroke (see UserSelector).
        window.user_selector._combo.setCurrentText("Alice")
        window.user_selector._combo.lineEdit().editingFinished.emit()

        assert pump_until(
            qapp,
            lambda: (
                window.bridge.session is not None
                and window.bridge.session.recorder.conversation_id != first_conversation_id
            ),
        )
        assert settings.app.active_user == "Alice"
        assert window.bridge.session.recorder.user == "Alice"
    finally:
        window.close()


def test_resume_conversation_loads_prior_history(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    first = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="first reply")],
        profile_name="mock-profile",
    )
    conv_id = first.bridge.session.recorder.conversation_id
    first.input_box.set_text("remember this")
    first.input_box._send_button.click()
    assert pump_until(qapp, lambda: first.chat_panel.widget_count >= 2)
    first.close()

    resumed = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="second reply")],
        resume_conversation_id=conv_id,
    )
    try:
        assert resumed.bridge.session.recorder.conversation_id == conv_id
        texts = [
            resumed.chat_panel.widget_at(i).text for i in range(resumed.chat_panel.widget_count)
        ]
        assert "remember this" in texts
        assert "first reply" in texts
    finally:
        resumed.close()


def test_resume_uses_the_currently_selected_profile_not_the_conversations_original_one(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "I restored prior session and have selected local AI ...
    I suspect it must be using cloud (Argo) because no local AI server
    started." Resuming used to always fall back to the conversation's
    originally-recorded profile (start_session's own effective_profile_name
    fallback), silently ignoring whatever the toolbar dropdown currently
    shows."""
    settings = _settings_with_profile("profile-a")
    settings.providers.profiles["profile-b"] = ProviderProfile(
        name="profile-b", kind="openai_compat", model="model-b"
    )

    first = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="first reply")],
        profile_name="profile-a",
    )
    conv_id = first.bridge.session.recorder.conversation_id
    first.input_box.set_text("remember this")
    first.input_box._send_button.click()
    assert pump_until(qapp, lambda: first.chat_panel.widget_count >= 2)
    first.close()

    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="second reply")],
        profile_name="profile-b",
    )
    try:
        assert window.profile_selector.current_profile() == "profile-b"

        window._on_resume_requested(conv_id)
        assert pump_until(
            qapp,
            lambda: (
                window.bridge.session is not None
                and window.bridge.session.recorder.conversation_id == conv_id
            ),
        )
        assert window.bridge.session.profile_name == "profile-b"
    finally:
        window.close()


def test_resume_conversation_redisplays_prior_image_artifact(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """The other half of "resume yesterday's conversation... images still
    display": MainWindow._load_resumed_history queries the `artifacts`
    table directly (ChatPanel.load_history only knows about Messages) and
    hands both to ChatPanel.load_history to build an InlineImageWidget.
    Uses the same real mock-mcp subprocess as the flagship-demo test above
    to produce a real on-disk PNG worth resuming — this also exercises
    U6(b)'s seq-based interleaving end to end (the image lands at its
    recorded seq, not just appended after the whole transcript)."""
    settings = _settings_with_profile()
    settings.mcp = McpConfig(
        servers={
            "mock-mcp": McpServerConfig(
                name="mock-mcp",
                command=sys.executable,
                args=[str(MOCK_SERVER_PATH)],
                groups=["analysis"],
            )
        }
    )
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-pyirena": WorkspaceConfig(
                name="use-pyirena", profile="mock-profile", mcp_group="analysis"
            )
        }
    )
    script = [
        MockTurn(
            text="let me get that plot",
            tool_calls=[MockToolCall(name="mock-mcp__get_image", id="call_1")],
        ),
        MockTurn(text="here is the plot"),
    ]
    first = _make_window(
        qapp, loop_thread, settings, monkeypatch, script, workspace_name="use-pyirena"
    )
    conv_id = first.bridge.session.recorder.conversation_id
    first.input_box.set_text("plot dataset X")
    first.input_box._send_button.click()
    assert pump_until(
        qapp,
        lambda: any(
            isinstance(first.chat_panel.widget_at(i), InlineImageWidget)
            for i in range(first.chat_panel.widget_count)
        ),
        timeout=10.0,
    )
    first.close()

    resumed = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="unused")],
        resume_conversation_id=conv_id,
    )
    try:
        image_widgets = [
            resumed.chat_panel.widget_at(i)
            for i in range(resumed.chat_panel.widget_count)
            if isinstance(resumed.chat_panel.widget_at(i), InlineImageWidget)
        ]
        assert len(image_widgets) == 1
        assert image_widgets[0].is_valid_image
    finally:
        resumed.close()


def test_folder_display_shows_workspace_folders_and_save_persists_changes(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """FolderDisplay was being built and placed in the layout but never
    populated or wired to anything real (main_window.py never called
    ``set_folders`` and ignored all three of its signals) — a v1 that would
    always show "(none)"/"(none)" and silently no-op "Save to Workspace"
    regardless of the active workspace. Verifies the fix end to end: the
    active workspace's real folders show up on session start, and editing +
    "Save to Workspace" persists back to ``workspaces.yaml`` on disk."""
    source_dir = tmp_path / "src"
    target_dir = tmp_path / "out"
    source_dir.mkdir()
    target_dir.mkdir()

    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-pyirena": WorkspaceConfig(
                name="use-pyirena",
                profile="mock-profile",
                mcp_group="none",
                source_folders=[str(source_dir)],
                target_folder=str(target_dir),
            )
        }
    )
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="hi")],
        workspace_name="use-pyirena",
    )
    try:
        assert window.folder_display.source_folders == [str(source_dir)]
        assert window.folder_display.target_folder == str(target_dir)

        new_target = str(target_dir / "v2")
        (target_dir / "v2").mkdir()
        window.folder_display.target_folder_changed.emit(new_target)
        window.folder_display.save_to_workspace_requested.emit()

        assert get_workspace(window.settings, "use-pyirena").target_folder == new_target

        reloaded_settings = load_settings()
        assert get_workspace(reloaded_settings, "use-pyirena").target_folder == new_target
    finally:
        window.close()


def test_security_panel_shows_and_saves_command_allowlist_and_interpreter(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: the command allowlist and Python interpreter
    (WorkspaceConfig.command_allowlist/.python_interpreter) were CLI-only —
    ``aida workspace edit --command-allowlist ...`` — with no GUI way to
    manage what run_command may run without confirmation. Verifies the same
    show-on-start + edit + "Save to Workspace" round trip as the folder
    fields already get."""
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-pyirena": WorkspaceConfig(
                name="use-pyirena",
                profile="mock-profile",
                mcp_group="none",
                command_allowlist=["git status"],
                python_interpreter="/opt/env/bin/python",
            )
        }
    )
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="hi")],
        workspace_name="use-pyirena",
    )
    try:
        assert window.security_panel.command_allowlist == ["git status"]
        assert window.security_panel.python_interpreter == "/opt/env/bin/python"

        window.security_panel.command_allowlist_changed.emit(["git status", "git log *"])
        window.security_panel.python_interpreter_changed.emit("/usr/bin/python3")
        window.folder_display.save_to_workspace_requested.emit()

        saved = get_workspace(window.settings, "use-pyirena")
        assert saved.command_allowlist == ["git status", "git log *"]
        assert saved.python_interpreter == "/usr/bin/python3"

        reloaded_settings = load_settings()
        reloaded = get_workspace(reloaded_settings, "use-pyirena")
        assert reloaded.command_allowlist == ["git status", "git log *"]
        assert reloaded.python_interpreter == "/usr/bin/python3"
    finally:
        window.close()


# --- skills panel (2026-10) ---------------------------------------------


def test_skills_panel_applies_to_the_live_chat_and_saves_to_workspace(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    skills = aida_home / "skills"
    skills.mkdir(parents=True, exist_ok=True)
    (skills / "summarize.md").write_text(
        "---\nname: summarize\ndescription: Five-bullet paper summary\n---\nSummarize.\n"
    )
    (skills / "review.md").write_text("Write a referee report.\n")
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "papers": WorkspaceConfig(
                name="papers", profile="mock-profile", mcp_group="none", skills=["summarize"]
            )
        }
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="papers"
    )
    try:
        panel = window.skills_panel
        assert panel.isEnabled()
        assert panel.checked_skills() == ["summarize"]
        assert "Five-bullet paper summary" in panel._checkboxes["summarize"].toolTip()

        panel._checkboxes["review"].setChecked(True)
        assert pump_until(
            qapp, lambda: window.statusBar().currentMessage().startswith("Skills applied")
        )
        assert window.bridge.session.skill_names == ["review", "summarize"]
        assert "Write a referee report." in window.bridge.session.messages[0].content

        panel.save_to_workspace_requested.emit()
        assert get_workspace(load_settings(), "papers").skills == ["review", "summarize"]
    finally:
        window.close()


# --- quick tasks panel (B14) --------------------------------------------


def test_quick_tasks_panel_shows_workspace_tasks_and_edits_persist(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """User request: workspace-specific routine-task templates, editable
    add/remove/edit. Verifies the same show-on-start + edit + auto-persist
    round trip the folder fields get, minus an explicit "Save" step (quick
    tasks persist immediately on every add/edit/delete, like the
    conversations sidebar's rename/delete)."""
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-pyirena": WorkspaceConfig(
                name="use-pyirena",
                profile="mock-profile",
                mcp_group="none",
                quick_tasks=[QuickTask(name="Reduce data", text="Reduce today's USAXS runs.")],
            )
        }
    )
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="hi")],
        workspace_name="use-pyirena",
    )
    try:
        assert window.quick_tasks_panel.count == 1
        assert window.quick_tasks_panel.tasks()[0].name == "Reduce data"
        assert window.quick_tasks_panel.isEnabled()

        from aida.ui.qt.quick_tasks_panel import QuickTaskData

        window.quick_tasks_panel.tasks_changed.emit(
            [
                QuickTaskData(name="Reduce data", text="Reduce today's USAXS runs."),
                QuickTaskData(name="Fit Guinier", text="Fit a Guinier region."),
            ]
        )

        saved = get_workspace(window.settings, "use-pyirena")
        assert [t.name for t in saved.quick_tasks] == ["Reduce data", "Fit Guinier"]

        reloaded_settings = load_settings()
        reloaded = get_workspace(reloaded_settings, "use-pyirena")
        assert [t.name for t in reloaded.quick_tasks] == ["Reduce data", "Fit Guinier"]
    finally:
        window.close()


def test_quick_tasks_panel_empty_and_disabled_with_no_active_workspace(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert window.quick_tasks_panel.count == 0
        assert not window.quick_tasks_panel.isEnabled()
    finally:
        window.close()


def test_quick_task_selected_fills_the_input_box(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-pyirena": WorkspaceConfig(
                name="use-pyirena",
                profile="mock-profile",
                mcp_group="none",
                quick_tasks=[QuickTask(name="Reduce data", text="Reduce today's USAXS runs.")],
            )
        }
    )
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="hi")],
        workspace_name="use-pyirena",
    )
    try:
        assert window.input_box.text() == ""
        window.quick_tasks_panel.task_selected.emit("Reduce today's USAXS runs.")
        assert window.input_box.text() == "Reduce today's USAXS runs."
    finally:
        window.close()


def test_quick_task_selected_with_a_draft_asks_before_replacing(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Double-clicking a quick task while the user has unsent text in the
    input box must not silently discard it."""
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-pyirena": WorkspaceConfig(
                name="use-pyirena", profile="mock-profile", mcp_group="none"
            )
        }
    )
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="hi")],
        workspace_name="use-pyirena",
    )
    try:
        window.input_box.set_text("a draft the user was mid-typing")
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.question",
            lambda *a, **kw: QMessageBox.StandardButton.No,
        )
        window.quick_tasks_panel.task_selected.emit("Reduce today's USAXS runs.")
        assert window.input_box.text() == "a draft the user was mid-typing"

        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.question",
            lambda *a, **kw: QMessageBox.StandardButton.Yes,
        )
        window.quick_tasks_panel.task_selected.emit("Reduce today's USAXS runs.")
        assert window.input_box.text() == "Reduce today's USAXS runs."
    finally:
        window.close()


def test_delete_conversation_removes_from_sidebar_and_db(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        conv_id = window.bridge.session.recorder.conversation_id
        window.input_box.set_text("hello")
        window.input_box._send_button.click()
        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)

        window._refresh_conversations_sidebar()
        assert conv_id in window.sidebar.listed_conversation_ids()

        window._on_delete_requested(conv_id)

        store = ConversationStore()
        try:
            assert store.get_conversation(conv_id) is None
        finally:
            store.close()
        assert conv_id not in window.sidebar.listed_conversation_ids()
    finally:
        window.close()


def test_delete_many_requested_removes_all_from_sidebar_and_db(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "Enable multiple file selection ... useful for deleting
    multiple chats." — the sidebar's bulk-delete signal."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        conv_id = window.bridge.session.recorder.conversation_id
        window.input_box.set_text("hello")
        window.input_box._send_button.click()
        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)

        store = ConversationStore()
        try:
            other_id = store.create_conversation(
                timestamp="2026-08-23T00:00:00", workspace_name=None, profile_name=None
            )
            store.append_message(
                other_id, Message(role="user", content="hi"), timestamp="2026-08-23T00:00:01"
            )
        finally:
            store.close()
        window._refresh_conversations_sidebar()
        assert conv_id in window.sidebar.listed_conversation_ids()
        assert other_id in window.sidebar.listed_conversation_ids()

        window._on_delete_many_requested([conv_id, other_id])

        store = ConversationStore()
        try:
            assert store.get_conversation(conv_id) is None
            assert store.get_conversation(other_id) is None
        finally:
            store.close()
        assert conv_id not in window.sidebar.listed_conversation_ids()
        assert other_id not in window.sidebar.listed_conversation_ids()
    finally:
        window.close()


# --- empty conversations are never left behind (bug report: "Let's not add
# in this list ... conversations which have no messages in them ... or
# remove automatically when new conversation is created") -------------------


def test_sidebar_never_shows_the_freshly_started_empty_conversation(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        conv_id = window.bridge.session.recorder.conversation_id
        window._refresh_conversations_sidebar()
        assert conv_id not in window.sidebar.listed_conversation_ids()
    finally:
        window.close()


def test_new_chat_on_an_untouched_conversation_deletes_it(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """The conversation MainWindow.__init__ creates up front is deleted
    outright once New Chat replaces it, since nothing was ever sent to it —
    it would otherwise sit in the DB forever as a permanent "(untitled)"
    row (hidden from the sidebar by the fix above, but never cleaned up)."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        first_conv_id = window.bridge.session.recorder.conversation_id
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.question",
            lambda *a, **kw: QMessageBox.StandardButton.Yes,
        )
        window._on_new_chat_requested()
        assert pump_until(
            qapp,
            lambda: (
                window.bridge.session is not None
                and window.bridge.session.recorder.conversation_id != first_conv_id
            ),
        )

        store = ConversationStore()
        try:
            assert store.get_conversation(first_conv_id) is None
        finally:
            store.close()
    finally:
        window.close()


def test_workspace_switch_on_an_untouched_conversation_deletes_it(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "plain-chat": WorkspaceConfig(
                name="plain-chat", profile="mock-profile", mcp_group="none"
            )
        }
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        first_conv_id = window.bridge.session.recorder.conversation_id
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.question",
            lambda *a, **kw: QMessageBox.StandardButton.Yes,
        )
        window._on_workspace_changed("plain-chat")
        assert pump_until(
            qapp,
            lambda: (
                window.bridge.session is not None
                and window.bridge.session.recorder.conversation_id != first_conv_id
            ),
        )

        store = ConversationStore()
        try:
            assert store.get_conversation(first_conv_id) is None
        finally:
            store.close()
    finally:
        window.close()


def test_close_event_deletes_an_untouched_conversation(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    conv_id = window.bridge.session.recorder.conversation_id
    window.close()

    store = ConversationStore()
    try:
        assert store.get_conversation(conv_id) is None
    finally:
        store.close()


def test_close_event_keeps_a_conversation_with_messages(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    conv_id = window.bridge.session.recorder.conversation_id
    window.input_box.set_text("hello")
    window.input_box._send_button.click()
    assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)
    window.close()

    store = ConversationStore()
    try:
        assert store.get_conversation(conv_id) is not None
    finally:
        store.close()


def test_mcp_quick_panel_manage_button_opens_management_dialog(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: the quick panel's checkboxes silently did nothing when
    ticked (now fixed for real — see the tests below); its "MCP Servers…"
    button must also actually open the full management dialog (previously
    nothing connected McpQuickPanel to it at all)."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        opened = {}

        def _fake_exec(self):
            opened["dialog"] = self
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr("aida.ui.qt.mcp_management_dialog.McpManagementDialog.exec", _fake_exec)
        window.mcp_panel.manage_requested.emit()

        assert "dialog" in opened
    finally:
        window.close()


def test_mcp_panel_start_requested_calls_bridge_start_mcp_server(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        calls = []
        monkeypatch.setattr(window.bridge, "start_mcp_server", lambda name: calls.append(name))
        window.mcp_panel.server_start_requested.emit("mock-mcp")
        assert calls == ["mock-mcp"]
    finally:
        window.close()


def test_mcp_panel_stop_requested_calls_bridge_stop_mcp_server(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        calls = []
        monkeypatch.setattr(window.bridge, "stop_mcp_server", lambda name: calls.append(name))
        window.mcp_panel.server_stop_requested.emit("mock-mcp")
        assert calls == ["mock-mcp"]
    finally:
        window.close()


def test_mcp_server_status_changed_refreshes_the_quick_panel(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        refreshed = []
        monkeypatch.setattr(window, "_refresh_mcp_panel", lambda: refreshed.append(True))
        window.bridge.mcp_server_status_changed.emit("mock-mcp")
        assert refreshed == [True]
    finally:
        window.close()


def test_mcp_server_action_failed_warns_and_refreshes_the_quick_panel(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A start/stop that fails must not leave the checkbox showing a state
    that isn't real — refreshing re-reads McpManager.running_server_names,
    which snaps a just-ticked-but-failed checkbox back to unchecked."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        warned = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: warned.append(a[2:]))
        refreshed = []
        monkeypatch.setattr(window, "_refresh_mcp_panel", lambda: refreshed.append(True))
        window.bridge.mcp_server_action_failed.emit("mock-mcp", "boom")
        assert warned and "mock-mcp" in warned[0][0] and "boom" in warned[0][0]
        assert refreshed == [True]
    finally:
        window.close()


def test_checking_a_box_in_the_quick_panel_really_starts_the_server(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """The other half of "can those checkboxes start/stop the mcp" — a
    real mock-mcp subprocess started and stopped purely by ticking the
    checkbox, verified via the actual McpManager.running_server_names (not
    just that a signal fired) — same real-subprocess testing approach as
    the flagship-demo test above."""
    settings = _settings_with_profile()
    settings.mcp = McpConfig(
        servers={
            "mock-mcp": McpServerConfig(
                name="mock-mcp", command=sys.executable, args=[str(MOCK_SERVER_PATH)]
            )
        }
    )
    # No active workspace/mcp_group, so nothing auto-starts — the checkbox
    # is the only thing that can start this server.
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._refresh_mcp_panel()
        assert "mock-mcp" not in window.mcp_panel.enabled_servers()

        window.mcp_panel._checkboxes["mock-mcp"].setChecked(True)
        assert pump_until(
            qapp,
            lambda: (
                window.bridge.mcp_manager is not None
                and "mock-mcp" in window.bridge.mcp_manager.running_server_names
            ),
            timeout=10.0,
        )
        assert pump_until(qapp, lambda: "mock-mcp" in window.mcp_panel.enabled_servers())

        window.mcp_panel._checkboxes["mock-mcp"].setChecked(False)
        assert pump_until(
            qapp,
            lambda: (
                window.bridge.mcp_manager is not None
                and "mock-mcp" not in window.bridge.mcp_manager.running_server_names
            ),
            timeout=10.0,
        )
        assert pump_until(qapp, lambda: "mock-mcp" not in window.mcp_panel.enabled_servers())
    finally:
        window.close()


def test_failed_profile_switch_warns_and_resets_the_selector(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report class: "I selected local AI but it used Argo" — a failed
    mid-session profile switch (ChatBridge.profile_switch_failed) used to
    leave the toolbar dropdown showing a profile that was never actually
    put into use, with no indication anything failed. It should now show a
    warning dialog and reset the dropdown back to the profile that's
    genuinely active."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        warnings = []
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.warning",
            lambda *args, **kwargs: warnings.append(args) or QMessageBox.StandardButton.Ok,
        )

        window.profile_selector.profile_changed.emit("does-not-exist")
        assert pump_until(qapp, lambda: warnings)

        assert window.bridge.session.profile_name == "mock-profile"  # unchanged
        assert window.profile_selector.current_profile() == "mock-profile"
    finally:
        window.close()


def test_settings_dialog_font_size_applies_without_restart(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        captured = {}

        def _fake_exec(self):
            self._font_size_spin.setValue(22)
            captured["dialog"] = self
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr("aida.ui.qt.settings_dialog.SettingsDialog.exec", _fake_exec)
        window.open_settings_dialog()

        assert qapp.font().pointSize() == 22
        assert window.settings.app.font_size == 22
    finally:
        window.close()


def test_settings_dialog_max_iterations_applies_to_the_running_session(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "Give user control on number of iterations, I asked for
    some really multi step analysis and it stopped after 10." Patched onto
    the *running* AgentLoop immediately, not just saved for next launch."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert window.bridge.session.loop.max_iterations == 50  # default, unchanged so far

        def _fake_exec(self):
            self._max_iterations_spin.setValue(500)
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr("aida.ui.qt.settings_dialog.SettingsDialog.exec", _fake_exec)
        window.open_settings_dialog()

        assert window.settings.app.max_agent_iterations == 500
        assert window.bridge.session.loop.max_iterations == 500
    finally:
        window.close()


def test_attaching_a_scanned_pdf_tells_the_agent_to_read_it_with_read_file(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """The GUI cannot convert pages (no model on the GUI thread), so the
    attachment text points the agent at read_file, which can."""
    pymupdf = pytest.importorskip("pymupdf")
    pdf = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(pdf))
    doc.close()
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        from aida.ui.attachments import read_attachment_for_model

        block, ok = read_attachment_for_model(str(pdf))
        assert ok
        assert "call read_file on the saved copy" in block
        hint = window._scanned_attachment_hint(["scan.pdf"])
        assert "cannot be read" in hint and "supports_vision off" in hint
    finally:
        window.close()


def test_settings_dialog_warns_when_global_default_safety_becomes_relaxed(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """U3: flipping the *global default* safety mode gets the same
    one-time relaxed-mode warning a single workspace's own safety field
    already shows (relaxed_mode_warning_if_newly_enabled)."""
    settings = _settings_with_profile()
    settings.app.default_safety_mode = "confirm"
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:

        def _fake_exec(self):
            _select_mode(self._default_safety_combo, "relaxed")
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr("aida.ui.qt.settings_dialog.SettingsDialog.exec", _fake_exec)
        warned = []
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.warning", lambda *a, **k: warned.append(True)
        )
        window.open_settings_dialog()

        assert warned == [True]
        assert window.settings.app.default_safety_mode == "relaxed"
    finally:
        window.close()


def test_settings_dialog_does_not_warn_when_default_safety_stays_confirm(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:

        def _fake_exec(self):
            return QDialog.DialogCode.Accepted  # no changes made

        monkeypatch.setattr("aida.ui.qt.settings_dialog.SettingsDialog.exec", _fake_exec)
        warned = []
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.warning", lambda *a, **k: warned.append(True)
        )
        window.open_settings_dialog()

        assert warned == []
    finally:
        window.close()


# --- U1/U2 toolbar dialogs ----------------------------------------------


def test_open_profiles_dialog_refreshes_the_profile_selector(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:

        def _fake_exec(self):
            self._settings.providers.profiles["new-profile"] = ProviderProfile(
                name="new-profile", kind="openai_compat", model="m"
            )
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr("aida.ui.qt.profiles_dialog.ProfilesDialog.exec", _fake_exec)
        window.open_profiles_dialog()

        assert window.profile_selector._combo.findText("new-profile") >= 0
    finally:
        window.close()


def test_open_workspace_management_dialog_refreshes_the_workspace_selector(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:

        def _fake_exec(self):
            self._settings.workspaces.workspaces["new-ws"] = WorkspaceConfig(name="new-ws")
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(
            "aida.ui.qt.workspace_management_dialog.WorkspaceManagementDialog.exec", _fake_exec
        )
        window.open_workspace_management_dialog()

        assert window.workspace_selector._combo.findText("new-ws") >= 0
    finally:
        window.close()


def test_open_code_editor_dialog_uses_workspace_saved_scripts_dir_and_interpreter(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "ws1": WorkspaceConfig(
                name="ws1",
                profile="mock-profile",
                mcp_group="none",
                target_folder=str(tmp_path),
                python_interpreter=sys.executable,
            )
        }
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="ws1"
    )
    try:
        captured = {}

        def _fake_exec(self):
            captured["dialog"] = self
            return QDialog.DialogCode.Rejected

        monkeypatch.setattr("aida.ui.qt.code_editor_dialog.CodeEditorDialog.exec", _fake_exec)
        window.open_code_editor_dialog(initial_text="print(1)")

        dialog = captured["dialog"]
        assert dialog.text() == "print(1)"
        assert dialog._saved_scripts_dir == str(Path(tmp_path) / "saved_scripts")
        assert dialog._python_interpreter == sys.executable
    finally:
        window.close()


def test_clicking_open_in_editor_in_chat_opens_the_code_editor_dialog(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report/phase task: "Code blocks in chat get 'Open in editor'"
    — end-to-end through the real ChatPanel -> MainWindow signal chain."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="```python\nprint(1)\n```")],
        profile_name="mock-profile",
    )
    try:
        captured = {}

        def _fake_exec(self):
            captured["dialog"] = self
            return QDialog.DialogCode.Rejected

        monkeypatch.setattr("aida.ui.qt.code_editor_dialog.CodeEditorDialog.exec", _fake_exec)

        window.input_box.set_text("give me code")
        window.input_box._send_button.click()
        # Wait for the turn to *finish*, not merely for the assistant bubble
        # to exist: the bubble is created on the first TextDelta, so
        # widget_count alone is satisfied while the code fence is still
        # half-streamed and first_code_block() still returns None.
        assert pump_until(
            qapp, lambda: window.chat_panel.widget_count >= 2 and not window.input_box.is_busy
        )

        bubble = window.chat_panel.widget_at(1)
        bubble._open_in_editor_button.click()

        assert captured["dialog"].text() == "print(1)\n"
    finally:
        window.close()


def test_clicking_open_in_code_editor_on_a_generated_py_file_opens_it(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """Bug report: "agent writes correctly py file into target folder...
    perfect. But then when I try to open, it opens in system (text)
    editor... code editor has no way in." End-to-end through the real
    write_file tool -> FileArtifactCreated -> FileArtifactCard ->
    ChatPanel.open_in_code_editor_requested -> MainWindow chain — the
    dialog must open *at* the real file (Save/Run act on it directly), not
    a disconnected copy of its text."""
    from aida.ui.qt.artifact_widgets import FileArtifactCard

    target_dir = tmp_path / "out"
    target_dir.mkdir()
    script_path = target_dir / "reduce.py"
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-ws": WorkspaceConfig(
                name="use-ws",
                profile="mock-profile",
                mcp_group="none",
                target_folder=str(target_dir),
                safety="relaxed",
            )
        }
    )
    script = [
        MockTurn(
            tool_calls=[
                MockToolCall(
                    name="write_file",
                    id="call_1",
                    arguments={"path": str(script_path), "content": "print('generated')"},
                )
            ]
        ),
        MockTurn(text="wrote it"),
    ]
    window = _make_window(qapp, loop_thread, settings, monkeypatch, script, workspace_name="use-ws")
    try:
        captured = {}

        def _fake_exec(self):
            captured["dialog"] = self
            return QDialog.DialogCode.Rejected

        monkeypatch.setattr("aida.ui.qt.code_editor_dialog.CodeEditorDialog.exec", _fake_exec)

        window.input_box.set_text("write a script")
        window.input_box._send_button.click()

        assert pump_until(
            qapp,
            lambda: any(
                isinstance(window.chat_panel.widget_at(i), FileArtifactCard)
                for i in range(window.chat_panel.widget_count)
            ),
            timeout=10.0,
        )
        card = next(
            window.chat_panel.widget_at(i)
            for i in range(window.chat_panel.widget_count)
            if isinstance(window.chat_panel.widget_at(i), FileArtifactCard)
        )
        card._editor_button.click()

        dialog = captured["dialog"]
        assert dialog.current_path == script_path
        assert dialog.text() == "print('generated')"
    finally:
        window.close()


def test_window_state_persisted_on_close(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    window.resize(950, 700)
    window.close()

    from aida.config.settings import load_app_config

    reloaded = load_app_config(aida_home)
    assert reloaded.window_width == 950
    assert reloaded.window_height == 700


def test_workspace_switch_confirmed_starts_new_session(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "plain-chat": WorkspaceConfig(
                name="plain-chat", profile="mock-profile", mcp_group="none"
            )
        }
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        first_conv_id = window.bridge.session.recorder.conversation_id
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.question",
            lambda *a, **kw: QMessageBox.StandardButton.Yes,
        )
        window._on_workspace_changed("plain-chat")
        assert pump_until(
            qapp,
            lambda: (
                window.bridge.session is not None
                and window.bridge.session.recorder.conversation_id != first_conv_id
            ),
        )
        assert window.bridge.session.recorder.workspace_name == "plain-chat"
        assert window.chat_panel.widget_count == 0  # cleared for the new conversation
    finally:
        window.close()


def test_workspace_switch_declined_keeps_current_session(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "plain-chat": WorkspaceConfig(
                name="plain-chat", profile="mock-profile", mcp_group="none"
            )
        }
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        conv_id = window.bridge.session.recorder.conversation_id
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.question",
            lambda *a, **kw: QMessageBox.StandardButton.No,
        )
        window._on_workspace_changed("plain-chat")
        qapp.processEvents()
        assert window.bridge.session.recorder.conversation_id == conv_id  # unchanged
    finally:
        window.close()


def test_new_chat_confirmed_starts_a_fresh_conversation_same_workspace_and_profile(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "How do I create a new chat within same Workspace? Do
    not see 'New Chat' button, something which will not contain the
    history from prior chat.\""""
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "plain-chat": WorkspaceConfig(
                name="plain-chat", profile="mock-profile", mcp_group="none"
            )
        }
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="plain-chat"
    )
    try:
        first_conv_id = window.bridge.session.recorder.conversation_id
        window.input_box.set_text("hello")
        window.input_box._send_button.click()
        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)

        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.question",
            lambda *a, **kw: QMessageBox.StandardButton.Yes,
        )
        window._on_new_chat_requested()
        assert pump_until(
            qapp,
            lambda: (
                window.bridge.session is not None
                and window.bridge.session.recorder.conversation_id != first_conv_id
            ),
        )
        assert window.bridge.session.recorder.workspace_name == "plain-chat"
        assert window.chat_panel.widget_count == 0  # reset, not carried over

        store = ConversationStore()
        try:
            assert store.get_conversation(first_conv_id) is not None  # old conversation still there
        finally:
            store.close()
    finally:
        window.close()


def test_new_chat_declined_keeps_current_session(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        conv_id = window.bridge.session.recorder.conversation_id
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.question",
            lambda *a, **kw: QMessageBox.StandardButton.No,
        )
        window._on_new_chat_requested()
        qapp.processEvents()
        assert window.bridge.session.recorder.conversation_id == conv_id  # unchanged
    finally:
        window.close()


def test_restart_session_shows_busy_cursor_while_shutting_down_the_old_bridge(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """U7 paper cut: ChatBridge.shutdown() can block the Qt thread up to 5s
    with nothing to show for it — a busy cursor marks that pause as
    intentional rather than a hang, and must always be restored again
    afterward regardless of how shutdown() behaves."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        observed_cursors = []
        original_shutdown = window.bridge.shutdown

        def _spy_shutdown():
            observed_cursors.append(QApplication.overrideCursor())
            original_shutdown()

        monkeypatch.setattr(window.bridge, "shutdown", _spy_shutdown)
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.question",
            lambda *a, **kw: QMessageBox.StandardButton.Yes,
        )
        window._on_new_chat_requested()

        assert observed_cursors and observed_cursors[0] is not None
        assert observed_cursors[0].shape() == Qt.CursorShape.WaitCursor
        assert QApplication.overrideCursor() is None  # restored once shutdown() returns
    finally:
        window.close()


def test_refresh_profile_selector_passes_capability_notes_as_tooltips(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """U7 paper cut: "capability_notes is stored but shown nowhere"."""
    settings = _settings_with_profile("mock-profile")
    settings.providers.profiles[
        "mock-profile"
    ].capability_notes = "small local model — prefer lean MCP groups"
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        index = window.profile_selector._combo.findText("mock-profile")
        assert window.profile_selector._combo.itemData(
            index, Qt.ItemDataRole.ToolTipRole
        ) == plain_text_html("small local model — prefer lean MCP groups")
    finally:
        window.close()


# --- U7: File/Help menu bar --------------------------------------------------


def test_menu_bar_has_file_and_help_menus(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """U7 paper cut: "A menu bar (File/Help) with 'Open config folder',
    'Open records folder', 'Documentation', 'About' — cheap discoverability
    for exactly the folders users otherwise have to find by hand." The app
    previously had no menu bar at all."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        menu_titles = [action.text().replace("&", "") for action in window.menuBar().actions()]
        assert "File" in menu_titles
        assert "Help" in menu_titles

        file_menu = next(
            a.menu() for a in window.menuBar().actions() if a.text().replace("&", "") == "File"
        )
        file_actions = [a.text() for a in file_menu.actions()]
        assert "Open Config Folder" in file_actions
        assert "Open Records Folder" in file_actions
        assert "Open Conversation Folder" in file_actions

        help_menu = next(
            a.menu() for a in window.menuBar().actions() if a.text().replace("&", "") == "Help"
        )
        help_actions = [a.text() for a in help_menu.actions()]
        assert "Documentation" in help_actions
        assert "About AIDA" in help_actions
    finally:
        window.close()


def test_open_config_folder_opens_the_config_dir(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.paths import config_dir

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        opened = []
        monkeypatch.setattr(
            QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile())
        )
        window._on_open_config_folder()
        # Compared via Path rather than a raw string: on Windows, Qt's
        # QUrl round-trip through fromLocalFile()/toLocalFile() has been
        # observed to come back with forward slashes rather than the
        # native backslash separator (real CI failure) — Path() treats
        # both as equivalent, which is all this test actually cares about.
        assert len(opened) == 1
        assert Path(opened[0]) == config_dir()
    finally:
        window.close()


def test_open_records_folder_opens_the_records_dir(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.paths import default_records_dir

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        opened = []
        monkeypatch.setattr(
            QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile())
        )
        window._on_open_records_folder()
        # See test_open_config_folder_opens_the_config_dir's comment on why
        # this compares via Path rather than a raw string.
        assert len(opened) == 1
        assert Path(opened[0]) == default_records_dir()
    finally:
        window.close()


def test_open_scratch_folder_opens_the_scratch_dir(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "Agents seem to be saving temporary files ... in random
    places" — the File-menu button that opens the one well-known scratch
    folder, mirroring test_open_records_folder_opens_the_records_dir."""
    from aida.config.paths import default_scratch_dir

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        opened = []
        monkeypatch.setattr(
            QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile())
        )
        window._on_open_scratch_folder()
        # See test_open_config_folder_opens_the_config_dir's comment on why
        # this compares via Path rather than a raw string.
        assert len(opened) == 1
        assert Path(opened[0]) == default_scratch_dir()
    finally:
        window.close()


def test_open_conversation_folder_with_no_session_shows_status(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    session = window.bridge.session
    try:
        window.bridge.session = None
        window._on_open_conversation_folder()
        assert window.statusBar().currentMessage() == "No conversation open yet."
    finally:
        window.bridge.session = session
        window.close()


def test_open_conversation_folder_without_attachments_does_not_create_it(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        directory = window.bridge.session.recorder.attachments_dir()
        assert not directory.exists()
        window._on_open_conversation_folder()
        assert (
            window.statusBar().currentMessage() == "Nothing has been attached to this conversation."
        )
        assert not directory.exists()
    finally:
        window.close()


def test_open_conversation_folder_opens_the_existing_attachment_directory(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    note = tmp_path / "notes.txt"
    note.write_text("beamline notes", encoding="utf-8")
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        recorder = window.bridge.session.recorder
        window.input_box.add_attachment(str(note))
        window.input_box.set_text("keep this")
        window.input_box._send_button.click()
        assert pump_until(qapp, lambda: recorder.attachments_dir().is_dir())
        opened = []
        monkeypatch.setattr(
            QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile())
        )

        window._on_open_conversation_folder()

        assert [Path(path) for path in opened] == [recorder.attachments_dir()]
    finally:
        window.close()


def test_open_documentation_opens_the_project_url(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        opened = []
        monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
        window._on_open_documentation()
        # The docs home page on Read the Docs, not a source tree.
        assert opened == [docs_url()]
        assert opened[0].startswith("https://jilavsky-docs.readthedocs.io/projects/aida/en/")
    finally:
        window.close()


def test_show_about_displays_the_version(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida import __version__

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        shown = []
        monkeypatch.setattr(QMessageBox, "about", lambda *a, **kw: shown.append(a[2]))
        window._on_show_about()
        assert shown and __version__ in shown[0]
    finally:
        window.close()


def test_rename_conversation_updates_title_in_db_and_sidebar(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "Can we have the chat list in the history column have
    some kind of names? ... these date/times are not very convenient to
    use.\""""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        conv_id = window.bridge.session.recorder.conversation_id
        window.input_box.set_text("hello")
        window.input_box._send_button.click()
        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)
        window._refresh_conversations_sidebar()

        window._on_rename_requested(conv_id, "USAXS beamtime notes")

        store = ConversationStore()
        try:
            assert store.get_conversation(conv_id).title == "USAXS beamtime notes"
        finally:
            store.close()
        assert "USAXS beamtime notes" in window.sidebar._titles_by_row
    finally:
        window.close()


def test_usage_label_updates_after_a_turn_reports_usage(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "Can we get cost estimate as I got to other tool? Or
    token use may be better... at this moment it is a black box.\""""
    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="hi", input_tokens=100, output_tokens=50)],
        profile_name="mock-profile",
    )
    try:
        assert window._usage_label.text() == "Session total: 0 in / 0 out (~$0.000 est.)"
        window.input_box.set_text("hello")
        window.input_box._send_button.click()
        assert pump_until(qapp, lambda: "100" in window._usage_label.text())
        assert "50" in window._usage_label.text()
    finally:
        window.close()


def test_safety_confirmation_shows_modal_and_approving_lets_write_through(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """Phase 6 GUI wiring: a write_file tool call outside the (empty)
    allowed-folders set triggers SafetyGuard's confirm_callback, which
    ChatBridge.start defaults to a RememberingConfirm wrapping
    bridge._confirm_interactive -> confirmation_requested ->
    MainWindow._on_confirmation_requested -> a real (mocked-out) dialog via
    MainWindow._ask_confirmation. Approving lets the write through."""
    target = tmp_path / "note.txt"
    settings = _settings_with_profile()
    seen_prompts = []

    def _fake_ask_confirmation(self, request):
        seen_prompts.append(request.detail)
        return ConfirmAnswer.ALLOW_ONCE

    monkeypatch.setattr(
        "aida.ui.qt.main_window.MainWindow._ask_confirmation", _fake_ask_confirmation
    )

    script = [
        MockTurn(
            tool_calls=[
                MockToolCall(
                    name="write_file", id="call_1", arguments={"path": str(target), "content": "hi"}
                )
            ]
        ),
        MockTurn(text="done"),
    ]
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, script, profile_name="mock-profile"
    )
    try:
        window.input_box.set_text("write it")
        window.input_box._send_button.click()
        assert pump_until(qapp, lambda: target.exists(), timeout=10.0)
        assert target.read_text(encoding="utf-8") == "hi"
        assert seen_prompts  # the modal was actually shown
    finally:
        window.close()


def test_safety_confirmation_declining_blocks_the_write(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    target = tmp_path / "note.txt"
    settings = _settings_with_profile()
    monkeypatch.setattr(
        "aida.ui.qt.main_window.MainWindow._ask_confirmation",
        lambda self, request: ConfirmAnswer.DENY,
    )

    script = [
        MockTurn(
            tool_calls=[
                MockToolCall(
                    name="write_file", id="call_1", arguments={"path": str(target), "content": "hi"}
                )
            ]
        ),
        MockTurn(text="declined"),
    ]
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, script, profile_name="mock-profile"
    )
    try:
        # Waiting on turn_finished directly (rather than input_box.is_busy)
        # avoids a race: is_busy starts out False too, so a pump_until poll
        # landing before turn_started has even been delivered across the
        # thread boundary would otherwise look identical to "the turn
        # already finished".
        finished = []
        window.bridge.turn_finished.connect(lambda: finished.append(True))
        window.input_box.set_text("write it")
        window.input_box._send_button.click()
        assert pump_until(qapp, lambda: finished, timeout=10.0)
        assert not target.exists()
    finally:
        window.close()


def test_send_with_attachment_includes_file_content_in_the_message(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """Phase 6: attaching a file (Attach button or drag-and-drop) and
    sending includes its content in the message actually sent to the
    provider — this is what makes "I cannot upload a PDF file" (and any
    other document type readers.py supports) work from the GUI."""
    note = tmp_path / "notes.txt"
    note.write_text("the sample was annealed at 400C", encoding="utf-8")

    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="got it")],
        profile_name="mock-profile",
    )
    try:
        window.input_box.add_attachment(str(note))
        window.input_box.set_text("please summarize")
        window.input_box._send_button.click()
        assert window.statusBar().currentMessage() == (
            "Attached notes.txt — copied into this conversation's folder"
        )

        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)

        sent_messages = window.bridge.session.provider.calls[-1][0]
        last_user_message = [m for m in sent_messages if m.role == "user"][-1]
        assert "please summarize" in last_user_message.content
        assert "the sample was annealed at 400C" in last_user_message.content
        assert "notes.txt" in last_user_message.content

        # Attachments are cleared after send.
        assert window.input_box.attached_paths() == []
    finally:
        window.close()


def test_send_with_large_attachment_is_not_truncated_below_the_interactive_cap(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """Regression test: read_attachment_for_model used to hand
    read_document()'s text through describe_for_model() with its own
    separate, much smaller 4,000-char default, silently re-truncating any
    attached document (e.g. a real PDF paper) far below what read_document
    itself allows. A 10,000-char attachment — over the old 4,000-char
    ceiling, under the fixed 100,000-char interactive cap — must arrive
    whole in the message actually sent to the provider."""
    text = "abcdefghij" * 1_000  # 10,000 chars
    note = tmp_path / "notes.txt"
    note.write_text(text, encoding="utf-8")

    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="got it")],
        profile_name="mock-profile",
    )
    try:
        window.input_box.add_attachment(str(note))
        window.input_box.set_text("please summarize")
        window.input_box._send_button.click()

        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)

        sent_messages = window.bridge.session.provider.calls[-1][0]
        last_user_message = [m for m in sent_messages if m.role == "user"][-1]
        assert text in last_user_message.content
        assert "truncated" not in last_user_message.content
    finally:
        window.close()


def test_send_with_attachment_and_no_text_still_sends_the_file_content(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    note = tmp_path / "notes.txt"
    note.write_text("q range: 0.01 to 0.5", encoding="utf-8")

    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="got it")],
        profile_name="mock-profile",
    )
    try:
        window.input_box.add_attachment(str(note))
        # No typed text at all — attach-and-send with an empty box. The
        # InputBox's own _on_submit guard normally blocks empty sends, so
        # drive this through the button with attachments present instead
        # (InputBox intentionally lets a send through as long as there's
        # either text or an attachment — see its module docstring).
        window.input_box._on_submit()

        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 1, timeout=5.0)
    finally:
        window.close()


def test_folder_drop_with_active_workspace_offers_to_add_source_folder(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-ws": WorkspaceConfig(name="use-ws", profile="mock-profile", mcp_group="none")
        }
    )
    prompts = []
    monkeypatch.setattr(
        "aida.ui.qt.main_window.QMessageBox.question",
        lambda self, title, text, *a, **kw: (prompts.append(text), QMessageBox.StandardButton.Yes)[
            1
        ],
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="use-ws"
    )
    try:
        new_folder = str(tmp_path / "extra")
        (tmp_path / "extra").mkdir()
        window.input_box.folder_dropped.emit(new_folder)

        assert prompts and new_folder in prompts[0]
        assert new_folder in window.folder_display.source_folders
    finally:
        window.close()


def test_folder_drop_declined_does_not_add(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-ws": WorkspaceConfig(name="use-ws", profile="mock-profile", mcp_group="none")
        }
    )
    monkeypatch.setattr(
        "aida.ui.qt.main_window.QMessageBox.question",
        lambda *a, **kw: QMessageBox.StandardButton.No,
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="use-ws"
    )
    try:
        new_folder = str(tmp_path / "extra")
        window.input_box.folder_dropped.emit(new_folder)
        assert window.folder_display.source_folders == []
    finally:
        window.close()


def test_folder_drop_with_no_active_workspace_shows_status_message(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window.input_box.folder_dropped.emit(str(tmp_path))
        assert "workspace" in window.statusBar().currentMessage().lower()
    finally:
        window.close()


def test_context_trimmed_event_shows_in_the_status_bar(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """B7: trimming used to be invisible in the GUI (a log line only) —
    ContextTrimmed now surfaces in the same low-key status-bar channel
    already used for "Ready — profile" / "Saved folders to workspace X"."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._on_event_received(ContextTrimmed(dropped_turns=5, estimated_tokens=1234))
        message = window.statusBar().currentMessage()
        assert "5" in message
        assert "1,234" in message
    finally:
        window.close()


def test_context_trimmed_summarized_event_shows_compacted_wording(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """PLAN.md §1.3: a compacted drop reads differently from a plain one —
    "the model still remembers a summary" is a materially different
    outcome from "these turns are just gone"."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._on_event_received(
            ContextTrimmed(
                dropped_turns=5, estimated_tokens=1234, summarized=True, summary_tokens=90
            )
        )
        message = window.statusBar().currentMessage()
        assert "compacted" in message.lower()
        assert "5" in message
        assert "90" in message
    finally:
        window.close()


def test_context_over_budget_event_shows_a_banner_in_the_chat(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """When compaction cannot get under budget, the user is told in the chat,
    not only in a status-bar line that disappears."""
    from aida.ui.qt.chat_panel import StartupNoticeBanner

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._on_event_received(
            ContextTrimmed(
                dropped_turns=0, estimated_tokens=90_000, over_budget=True, budget_tokens=80_000
            )
        )
        assert "80,000" in window.statusBar().currentMessage()
        banners = window.chat_panel.findChildren(StartupNoticeBanner)
        assert banners and "new conversation" in banners[-1].lines[0]
    finally:
        window.close()


def test_context_label_shows_fullness_after_session_ready(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """planning/completed/context_management.md §3.5: a separate "Context: Nk / Mk
    (P%)" label, distinct from the ever-growing "Session total:" one."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert window._context_label.text().startswith("Context:")
    finally:
        window.close()


def test_compact_conversation_action_triggers_bridge_and_updates_status(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """The "Compact Conversation" File-menu action end to end: it reaches
    ChatBridge.compact_context, which (on success) re-emits the resulting
    ContextTrimmed through the normal event_received path — the same
    status-bar/context-label handling as an automatic mid-turn compaction."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="- summarized some old turns")],
        profile_name="mock-profile",
    )
    try:
        session = window.bridge.session
        for i in range(10):
            session.messages.append(Message(role="user", content=f"old question {i} " + "x" * 2000))
            session.messages.append(Message(role="assistant", content="old answer " + "y" * 2000))

        window._on_compact_requested()

        assert pump_until(qapp, lambda: "compacted" in window.statusBar().currentMessage().lower())
    finally:
        window.close()


def test_write_markdown_report_shows_as_file_artifact_card(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """ "Generated documents appear as file cards" (PLAN.md Phase 6): a
    write_markdown_report tool call is just another FileArtifactCreated
    event, so it rides the same ChatBridge.event_received ->
    ChatPanel.handle_event -> FileArtifactCard plumbing Phase 5 already
    built for any file-producing tool — this pins that down for the
    document-writing tools specifically."""
    from aida.ui.qt.artifact_widgets import FileArtifactCard

    target_dir = tmp_path / "out"
    target_dir.mkdir()
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-ws": WorkspaceConfig(
                name="use-ws",
                profile="mock-profile",
                mcp_group="none",
                target_folder=str(target_dir),
                safety="relaxed",
            )
        }
    )
    script = [
        MockTurn(
            tool_calls=[
                MockToolCall(
                    name="write_markdown_report",
                    id="call_1",
                    arguments={
                        "path": str(target_dir / "report.md"),
                        "title": "Report",
                        "body": "Findings.",
                    },
                )
            ]
        ),
        MockTurn(text="wrote it"),
    ]
    window = _make_window(qapp, loop_thread, settings, monkeypatch, script, workspace_name="use-ws")
    try:
        window.input_box.set_text("write a report")
        window.input_box._send_button.click()

        assert pump_until(
            qapp,
            lambda: any(
                isinstance(window.chat_panel.widget_at(i), FileArtifactCard)
                for i in range(window.chat_panel.widget_count)
            ),
            timeout=10.0,
        )
        cards = [
            window.chat_panel.widget_at(i)
            for i in range(window.chat_panel.widget_count)
            if isinstance(window.chat_panel.widget_at(i), FileArtifactCard)
        ]
        assert len(cards) == 1
        assert Path(cards[0].path) == target_dir / "report.md"
    finally:
        window.close()


def test_startup_failure_with_a_configured_profile_shows_critical_dialog(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """U4: the onboarding panel only replaces the bare critical dialog when
    *zero* provider profiles are configured — this is the "something else
    is wrong" case (a real profile exists; the requested one is just a
    typo), which must still get the plain critical dialog, not the
    first-run panel."""
    settings = _settings_with_profile()  # a real profile exists
    monkeypatch.setattr("aida.ui.qt.main_window.QMessageBox.critical", lambda *a, **kw: None)
    window = MainWindow(settings, loop_thread, start_kwargs={"profile_name": "does-not-exist"})
    try:
        assert pump_until(qapp, lambda: window.statusBar().currentMessage() == "Startup failed")
        assert window.bridge.session is None
    finally:
        window.close()


def test_startup_failure_with_no_profiles_shows_onboarding_instead(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """U4: a genuine first run (no profiles configured at all) shows the
    onboarding panel instead of the bare "No profile given" critical
    dialog."""
    settings = load_settings()  # no profiles configured
    opened = []

    class _FakeOnboardingDialog:
        def __init__(self, *a, **k):
            opened.append(True)

        def exec(self):
            return 0

    monkeypatch.setattr("aida.ui.qt.main_window.OnboardingDialog", _FakeOnboardingDialog)
    critical_calls = []
    monkeypatch.setattr(
        "aida.ui.qt.main_window.QMessageBox.critical", lambda *a, **kw: critical_calls.append(True)
    )
    window = MainWindow(settings, loop_thread, start_kwargs={})
    try:
        assert pump_until(qapp, lambda: window.statusBar().currentMessage() == "Startup failed")
        assert window.bridge.session is None
        assert opened == [True]
        assert critical_calls == []  # onboarding replaced the critical dialog, didn't add to it
    finally:
        window.close()


# ---------------------------------------------------------------------------
# B1 (vision): a GUI-attached image file becomes an ImageRef on the outgoing
# user Message, end to end through InputBox -> MainWindow._on_send_requested
# -> ChatBridge.send -> ChatSession.send.
# ---------------------------------------------------------------------------

# Smallest possible valid PNG (1x1), same fixture used in
# tests/test_provider_translation.py's vision tests.
_TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_send_with_image_attachment_records_an_image_ref_on_the_sent_message(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    import base64

    from aida.providers.base import ImageRef

    image_path = tmp_path / "plot.png"
    image_path.write_bytes(base64.b64decode(_TINY_PNG_B64))

    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="got it")],
        profile_name="mock-profile",
    )
    try:
        window.input_box.add_attachment(str(image_path))
        window.input_box.set_text("what is this?")
        window.input_box._send_button.click()

        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)

        sent_messages = window.bridge.session.provider.calls[-1][0]
        last_user_message = [m for m in sent_messages if m.role == "user"][-1]
        assert "what is this?" in last_user_message.content
        assert "plot.png" in last_user_message.content  # still described in text too
        assert len(last_user_message.images) == 1
        assert isinstance(last_user_message.images[0], ImageRef)
        assert Path(last_user_message.images[0].path) == image_path

        # Attachments are cleared after send, same as any other attachment.
        assert window.input_box.attached_paths() == []
    finally:
        window.close()


def test_send_with_image_attachment_and_vision_disabled_warns_in_status_bar(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """planning/completed/improvement_plan_2026-09.md §1: attaching an image to a
    profile with supports_vision=False (the default — see
    _settings_with_profile above) used to silently send only the text
    placeholder, with nothing in the GUI explaining why the model then says
    it can't see the image."""
    import base64

    image_path = tmp_path / "plot.png"
    image_path.write_bytes(base64.b64decode(_TINY_PNG_B64))

    settings = _settings_with_profile()  # supports_vision defaults to False
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="got it")],
        profile_name="mock-profile",
    )
    try:
        window.input_box.add_attachment(str(image_path))
        window.input_box.set_text("what is this?")
        window.input_box._send_button.click()

        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)
        assert "vision disabled" in window.statusBar().currentMessage()
        assert "Supports vision" in window.statusBar().currentMessage()
    finally:
        window.close()


def test_send_with_image_attachment_and_vision_enabled_has_no_warning(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    import base64

    image_path = tmp_path / "plot.png"
    image_path.write_bytes(base64.b64decode(_TINY_PNG_B64))

    settings = load_settings()
    settings.providers.profiles["mock-profile"] = ProviderProfile(
        name="mock-profile", kind="openai_compat", model="mock-model", supports_vision=True
    )
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="got it")],
        profile_name="mock-profile",
    )
    try:
        window.input_box.add_attachment(str(image_path))
        window.input_box.set_text("what is this?")
        window.input_box._send_button.click()

        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)
        assert "vision disabled" not in window.statusBar().currentMessage()
    finally:
        window.close()


def test_send_with_non_image_attachment_records_no_image_ref(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    note = tmp_path / "notes.txt"
    note.write_text("the sample was annealed at 400C", encoding="utf-8")

    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="got it")],
        profile_name="mock-profile",
    )
    try:
        window.input_box.add_attachment(str(note))
        window.input_box.set_text("please summarize")
        window.input_box._send_button.click()

        assert pump_until(qapp, lambda: window.chat_panel.widget_count >= 2)

        sent_messages = window.bridge.session.provider.calls[-1][0]
        last_user_message = [m for m in sent_messages if m.role == "user"][-1]
        assert last_user_message.images == []
    finally:
        window.close()


def test_quick_tasks_panel_starts_disabled_before_a_session_is_ready(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report follow-up: the panel was constructed enabled, so an Add
    during startup was accepted by the panel and then silently dropped by
    _on_quick_tasks_changed (no workspace resolved yet). It now starts
    disabled and is enabled only by _refresh_quick_tasks_panel."""
    from aida.ui.qt.quick_tasks_panel import QuickTasksPanel

    panel = QuickTasksPanel()
    assert panel.isEnabled()  # the widget itself has no opinion...

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        # ...the window is what gates it on having a workspace to save to.
        assert not window.quick_tasks_panel.isEnabled()
    finally:
        window.close()


def test_quick_task_edit_without_a_workspace_says_so_instead_of_dropping_it(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.ui.qt.quick_tasks_panel import QuickTaskData

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window.workspace_draft.draft = None

        window._on_quick_tasks_changed([QuickTaskData(name="Reduce", text="Reduce runs.")])

        assert "workspace" in window.statusBar().currentMessage()
    finally:
        window.close()


# --- mid-turn usage refresh ----------------------------------------------


def test_usage_labels_refresh_while_a_turn_is_running(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """User request: "while we are running a long session, the costs do not
    get updated... can the counter get updated every 2-5 minutes". The
    totals were only repainted on turn_finished, so a long tool-loop turn
    showed pre-turn numbers the whole way through — even though
    ChatSession accumulates them per model round trip."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        session = window.bridge.session
        assert session is not None
        window._update_usage_label()
        before = window._usage_label.text()

        # What the loop thread does as a turn progresses.
        session.total_input_tokens += 12_345
        session.total_output_tokens += 678
        window._on_usage_refresh_tick()

        assert window._usage_label.text() != before
        assert "12,345" in window._usage_label.text()
    finally:
        window.close()


def test_usage_refresh_polls_only_while_a_turn_is_in_flight(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Idle totals cannot change, so the poll must not outlive the turn."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert not window._usage_refresh_timer.isActive()

        window._on_turn_started()
        assert window._usage_refresh_timer.isActive()

        window._on_turn_finished()
        assert not window._usage_refresh_timer.isActive()
    finally:
        window.close()


def test_usage_refresh_stops_itself_when_the_session_is_gone(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A bridge retired mid-turn never emits turn_finished, so the tick has
    to be able to stand itself down."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._on_turn_started()
        window.bridge.session = None

        window._on_usage_refresh_tick()

        assert not window._usage_refresh_timer.isActive()
    finally:
        window.close()


# --- workspace notes ------------------------------------------------------


def test_notes_panel_shows_workspace_notes_and_edits_persist(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """User request: "users really need a workspace notepad... it needs to
    be saved with workspace." Same show-on-start + edit + auto-persist round
    trip the quick tasks panel gets."""
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-pyirena": WorkspaceConfig(
                name="use-pyirena", profile="mock-profile", mcp_group="none", notes="check run 42"
            )
        }
    )
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="hi")],
        workspace_name="use-pyirena",
    )
    try:
        assert window.notes_panel.notes() == "check run 42"
        assert window.notes_panel.isEnabled()

        window.notes_panel.notes_changed.emit("check run 42\nand re-fit run 43")

        assert (
            get_workspace(window.settings, "use-pyirena").notes == "check run 42\nand re-fit run 43"
        )
        reloaded = get_workspace(load_settings(), "use-pyirena")
        assert reloaded.notes == "check run 42\nand re-fit run 43"
    finally:
        window.close()


def test_notes_panel_empty_and_disabled_with_no_active_workspace(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert window.notes_panel.notes() == ""
        assert not window.notes_panel.isEnabled()
    finally:
        window.close()


def test_closing_the_window_saves_a_note_typed_a_moment_earlier(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Saving is debounced, so quitting right after the last keystroke must
    flush rather than drop it."""
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-pyirena": WorkspaceConfig(
                name="use-pyirena", profile="mock-profile", mcp_group="none"
            )
        }
    )
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="hi")],
        workspace_name="use-pyirena",
    )
    window.notes_panel._edit.setPlainText("do not lose this")
    assert window.notes_panel.has_unsaved_edit

    window.close()

    assert get_workspace(load_settings(), "use-pyirena").notes == "do not lose this"


# --- collapsible session panels -------------------------------------------


def test_session_panels_collapse_and_the_state_is_remembered(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """User request: "we could make the different subwindows in the right
    panel collapsible... open only if user wants to change the content"."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        section = window._sections["Quick Tasks"]
        assert not section.is_collapsed

        section._header.click()

        assert section.is_collapsed
        assert not window.quick_tasks_panel.isVisibleTo(section)
        assert "Quick Tasks" in load_settings().app.collapsed_panels
    finally:
        window.close()


def test_collapsed_panels_reopen_collapsed(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    settings.app.collapsed_panels = ["MCP Servers", "Workspace Notes"]
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert window._sections["MCP Servers"].is_collapsed
        assert window._sections["Workspace Notes"].is_collapsed
        assert not window._sections["Folders"].is_collapsed
    finally:
        window.close()


# --- tool-call display modes ----------------------------------------------


def test_tool_call_display_menu_starts_on_the_saved_mode(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    settings.app.tool_call_display = "expanded"
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        actions = window._tool_display_actions
        assert set(actions) == {"hidden", "grouped", "expanded"}
        assert all(action.isCheckable() for action in actions.values())
        checked = [mode for mode, action in actions.items() if action.isChecked()]
        assert checked == ["expanded"]
        assert window.chat_panel.tool_display_mode == "expanded"
    finally:
        window.close()


def test_choosing_a_tool_call_display_mode_applies_and_saves_it(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "my users at the beamline may not be that interested" in
    tool calls — this is the switch that answers it, and it has to survive
    a restart to be worth anything."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert window.chat_panel.tool_display_mode == "grouped"

        window._tool_display_actions["hidden"].trigger()

        assert settings.app.tool_call_display == "hidden"
        assert window.chat_panel.tool_display_mode == "hidden"
        assert load_app_config().tool_call_display == "hidden"
    finally:
        window.close()


def test_an_unrecognized_saved_tool_call_display_falls_back_to_grouped(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A hand-edited config.yaml (or one written by a newer AIDA) must not
    leave the transcript in a state no menu item claims."""
    settings = _settings_with_profile()
    settings.app.tool_call_display = "nonsense"
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert settings.app.tool_call_display == "grouped"
        assert window.chat_panel.tool_display_mode == "grouped"
        assert window._tool_display_actions["grouped"].isChecked()
    finally:
        window.close()


# --- typing while the agent works -----------------------------------------


def test_send_while_a_turn_is_running_queues_instead_of_starting_a_turn(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """User request: "when agent is working, user has no chance for input to
    the process... so I can tell agent what I forgot"."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        queued: list[str] = []
        monkeypatch.setattr(
            window.bridge, "queue_user_message", lambda text: queued.append(text) or True
        )
        monkeypatch.setattr(type(window.bridge), "is_busy", property(lambda self: True))
        sent: list[str] = []
        monkeypatch.setattr(window.bridge, "send", lambda text, **kw: sent.append(text))

        window._on_send_requested("also check the background")

        assert queued == ["also check the background"]
        assert sent == []  # no second turn started
    finally:
        window.close()


def test_a_queued_message_the_turn_never_reached_comes_back(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Text accepted by the queue but never delivered must reappear in the
    input box, not vanish."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        monkeypatch.setattr(
            window.bridge, "take_undelivered_messages", lambda: ["what about run 43"]
        )

        window._on_turn_finished()

        assert "what about run 43" in window.input_box.text()
    finally:
        window.close()


# --- REVIEW.md P1: state-mutating controls are disabled during a turn -------


def test_profile_selector_and_compaction_are_disabled_while_a_turn_runs(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Only the input box used to be disabled during a turn, leaving two live
    controls that rewrite the state the turn is using: switching profile
    closes the provider the running ``AgentLoop`` is streaming from, and
    Compact Conversation replaces the whole message list from a plan computed
    before an awaited summarization call.
    """
    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="done")],
        profile_name="mock-profile",
    )
    try:
        assert window.profile_selector.isEnabled()
        assert window.compact_action.isEnabled()

        window._on_turn_started()
        assert not window.profile_selector.isEnabled()
        assert not window.compact_action.isEnabled()

        window._on_turn_finished()
        assert window.profile_selector.isEnabled()
        assert window.compact_action.isEnabled()
    finally:
        window.close()


# --- planning/completed/improvement_plan_2026-09.md §2: keyboard shortcuts -----------


def test_new_chat_settings_and_compact_actions_have_the_expected_shortcuts(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        toolbar_actions = {a.text(): a for a in window.findChildren(QAction)}
        assert toolbar_actions["New Chat"].shortcut().toString() == "Ctrl+N"
        assert toolbar_actions["Settings…"].shortcut().toString() == "Ctrl+,"
        assert window.compact_action.shortcut().toString() == "Ctrl+Shift+C"
        assert toolbar_actions["Focus Input"].shortcut().toString() == "Ctrl+L"
    finally:
        window.close()


def test_stop_action_is_esc_and_enabled_only_while_a_turn_runs(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert window.stop_action.shortcut().toString() == "Esc"
        assert not window.stop_action.isEnabled()

        window._on_turn_started()
        assert window.stop_action.isEnabled()

        window._on_turn_finished()
        assert not window.stop_action.isEnabled()
    finally:
        window.close()


def test_stop_shortcut_cancels_a_running_turn(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    cancelled = []
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        monkeypatch.setattr(window.bridge, "cancel", lambda: cancelled.append(True))
        monkeypatch.setattr(type(window.bridge), "is_busy", property(lambda self: True))
        window._on_turn_started()  # enables stop_action — a disabled QAction.trigger() is a no-op

        window.stop_action.trigger()

        assert cancelled == [True]
    finally:
        window.close()


def test_stop_shortcut_is_a_noop_when_not_busy(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Belt-and-suspenders: the action is disabled while idle (see the
    enablement test above), but the handler itself must also refuse to act
    in case it's ever triggered anyway (e.g. programmatically)."""
    cancelled = []
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        monkeypatch.setattr(window.bridge, "cancel", lambda: cancelled.append(True))
        window._on_stop_shortcut()
        assert cancelled == []
    finally:
        window.close()


def test_focus_input_shortcut_focuses_the_text_edit(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        focused = []
        monkeypatch.setattr(window.input_box, "focus_input", lambda: focused.append(True))
        window._on_focus_input_shortcut()
        assert focused == [True]
    finally:
        window.close()


def test_continue_requested_from_chat_panel_sends_the_continue_message(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """The Continue button on a TruncationNotice/iteration-cap ErrorBanner
    is wired all the way through ChatPanel.continue_requested to a real
    send, not just a no-op signal with nothing connected."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        sent = []
        monkeypatch.setattr(window, "_on_send_requested", sent.append)

        window.chat_panel.continue_requested.emit()

        assert sent == ["Please continue where you left off."]
    finally:
        window.close()


def test_bridge_refuses_a_profile_switch_while_busy(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Enforced in the bridge as well as the window: the selector is only one
    of the routes into ``switch_profile``."""
    settings = _settings_with_profile()
    settings.providers.profiles["other"] = ProviderProfile(
        name="other", kind="openai_compat", model="mock-model"
    )
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="done")],
        profile_name="mock-profile",
    )
    # MainWindow is connected to profile_switch_failed and answers it with a
    # modal QMessageBox — which blocks forever under the offscreen platform.
    warned: list[tuple] = []
    monkeypatch.setattr(
        "aida.ui.qt.main_window.QMessageBox.warning",
        lambda *args, **kwargs: warned.append(args) or QMessageBox.StandardButton.Ok,
    )
    failures: list[str] = []
    window.bridge.profile_switch_failed.connect(failures.append)
    try:
        import concurrent.futures

        # pretend a turn is in flight — is_busy now also checks .done(),
        # so the stand-in must actually behave like an unresolved future.
        window.bridge._turn_future = concurrent.futures.Future()
        window.bridge.switch_profile("other")
        qapp.processEvents()

        assert failures, "a switch during a turn was accepted"
        assert "turn is running" in failures[0]
        assert window.bridge.session.profile_name == "mock-profile"
    finally:
        window.bridge._turn_future = None
        window.close()


# --- Phase 10: scheduler wiring -------------------------------------------


def test_main_window_starts_a_scheduler_bridge(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert window.scheduler_bridge is not None
        assert window.scheduler_bridge._future is not None  # start() was called
    finally:
        window.close()


def test_schedule_run_finished_ok_refreshes_sidebar_without_a_failure_badge(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.persistence.store import ConversationStore
    from aida.providers.base import Message

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        store = ConversationStore()
        conv_id = store.create_conversation(timestamp="2026-09-02T00:00:00", origin="schedule")
        # A real scheduled run's conversation always has at least one
        # message (the workflow's own prompt) — set_conversations filters
        # out message-less rows (see its own docstring), so an empty one
        # would never show up in the sidebar regardless of this handler.
        store.append_message(
            conv_id, Message(role="user", content="go"), timestamp="2026-09-02T00:00:01"
        )
        store.close()

        window._on_schedule_run_finished("nightly", True, conv_id, "")

        assert conv_id in window.sidebar.listed_conversation_ids()
        assert not window._schedule_failures_button.isVisibleTo(window)
        assert window._schedule_failure_count == 0
    finally:
        window.close()


def test_schedule_run_finished_failure_shows_the_failure_badge(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._on_schedule_run_finished("nightly", False, "", "boom")

        assert window._schedule_failure_count == 1
        assert window._schedule_failures_button.isVisibleTo(window)
        assert "1" in window._schedule_failures_button.text()

        window._on_schedule_run_finished("often", False, "", "boom again")
        assert window._schedule_failure_count == 2
        assert "2" in window._schedule_failures_button.text()
    finally:
        window.close()


def test_clicking_the_failure_badge_opens_schedules_and_clears_the_count(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._on_schedule_run_finished("nightly", False, "", "boom")
        assert window._schedule_failures_button.isVisibleTo(window)

        opened = {}

        def _fake_exec(self):
            opened["dialog"] = self
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(
            "aida.ui.qt.schedule_management_dialog.ScheduleManagementDialog.exec", _fake_exec
        )

        window._on_schedule_failures_clicked()

        assert "dialog" in opened
        assert window._schedule_failure_count == 0
        assert not window._schedule_failures_button.isVisibleTo(window)
    finally:
        window.close()


def test_open_schedule_management_dialog_passes_the_scheduler_bridge(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        opened = {}

        def _fake_exec(self):
            opened["bridge"] = self._scheduler_bridge
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(
            "aida.ui.qt.schedule_management_dialog.ScheduleManagementDialog.exec", _fake_exec
        )

        window.open_schedule_management_dialog()

        assert opened["bridge"] is window.scheduler_bridge
    finally:
        window.close()


def test_close_event_stops_the_scheduler_bridge(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    window.close()
    assert window.scheduler_bridge._future is None


# --- Phase 10: workflow authoring wiring ----------------------------------


def test_open_workflow_management_dialog_opens(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        opened = {}

        def _fake_exec(self):
            opened["dialog"] = self
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(
            "aida.ui.qt.workflow_management_dialog.WorkflowManagementDialog.exec", _fake_exec
        )
        window.open_workflow_management_dialog()

        assert "dialog" in opened
    finally:
        window.close()


def test_save_conversation_as_workflow_with_no_session_shows_info(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    window = MainWindow(
        load_settings(), loop_thread
    )  # no start_kwargs => bridge.session stays None
    try:
        informed = []
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.information",
            lambda *a, **k: informed.append(True),
        )
        window._on_save_conversation_as_workflow()
        assert informed == [True]
    finally:
        window.close()


def test_save_conversation_as_workflow_with_no_user_messages_shows_info(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: window.bridge.session is not None)
        informed = []
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.information",
            lambda *a, **k: informed.append(True),
        )
        window._on_save_conversation_as_workflow()
        assert informed == [True]
    finally:
        window.close()


def test_save_conversation_as_workflow_derives_steps_from_user_messages(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.settings import list_workflow_names, load_workflow
    from aida.ui.qt.workflow_management_dialog import WorkflowFormDialog

    settings = _settings_with_profile()
    window = _make_window(
        qapp,
        loop_thread,
        settings,
        monkeypatch,
        [MockTurn(text="first reply"), MockTurn(text="second reply")],
        profile_name="mock-profile",
    )
    try:
        assert pump_until(qapp, lambda: window.bridge.session is not None)
        window.bridge.send("first prompt")
        assert pump_until(qapp, lambda: not window.bridge.is_busy)
        window.bridge.send("second prompt")
        assert pump_until(qapp, lambda: not window.bridge.is_busy)

        # Drive the real WorkflowFormDialog constructor (cheap, builds real
        # widgets) so the derived draft is genuinely what the form was
        # seeded with — only exec() is stubbed, to avoid a real modal loop.
        captured_draft = {}
        original_init = WorkflowFormDialog.__init__

        def _capturing_init(self, *, settings, workflow=None, is_edit=None, parent=None):
            captured_draft["workflow"] = workflow
            captured_draft["is_edit"] = is_edit
            original_init(
                self, settings=settings, workflow=workflow, is_edit=is_edit, parent=parent
            )
            self._name_edit.setText(
                "from-chat"
            )  # the draft's own name is blank; fill it in like a user would

        monkeypatch.setattr(WorkflowFormDialog, "__init__", _capturing_init)
        monkeypatch.setattr(WorkflowFormDialog, "exec", lambda self: QDialog.DialogCode.Accepted)

        window._on_save_conversation_as_workflow()

        draft = captured_draft["workflow"]
        assert captured_draft["is_edit"] is False
        assert [s.prompt for s in draft.steps] == ["first prompt", "second prompt"]
        assert "from-chat" in list_workflow_names()
        assert [s.prompt for s in load_workflow("from-chat").steps] == [
            "first prompt",
            "second prompt",
        ]
    finally:
        window.close()


# --- Phase 10: deferring scheduled jobs to the user ------------------------


def test_typing_marks_activity_and_unsent_text(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        activity = window.scheduler_bridge.activity
        activity.last_activity_monotonic -= 10_000
        assert activity.should_defer() is None  # idle, nothing typed

        window.input_box.set_text("half a prompt")
        qapp.processEvents()

        assert activity.has_unsent_text is True
        deferral = activity.should_defer()
        assert deferral is not None
        assert "unsent text" in deferral.reason
    finally:
        window.close()


def test_clearing_the_input_box_clears_unsent_text(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window.input_box.set_text("something")
        qapp.processEvents()
        assert window.scheduler_bridge.activity.has_unsent_text is True

        window.input_box.set_text("")
        qapp.processEvents()
        assert window.scheduler_bridge.activity.has_unsent_text is False
    finally:
        window.close()


def test_turn_start_and_finish_track_turn_in_flight(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: window.bridge.session is not None)
        assert window.scheduler_bridge.activity.turn_in_flight is False

        window._on_turn_started()
        assert window.scheduler_bridge.activity.turn_in_flight is True

        window._on_turn_finished()
        assert window.scheduler_bridge.activity.turn_in_flight is False
    finally:
        window.close()


def test_pending_badge_appears_and_clears_from_the_snapshot(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._on_schedule_deferred_changed({"nightly": "waiting 240s for you to finish"})
        assert window._schedule_pending_button.isVisibleTo(window)
        assert "1 job waiting" in window._schedule_pending_button.text()
        assert "nightly" in window._schedule_pending_button.toolTip()

        window._on_schedule_deferred_changed({"nightly": "x", "other": "y"})
        assert "2 jobs waiting" in window._schedule_pending_button.text()

        window._on_schedule_deferred_changed({})
        assert not window._schedule_pending_button.isVisibleTo(window)
    finally:
        window.close()


def test_schedule_run_started_reports_in_the_status_bar(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._on_schedule_run_started("nightly")
        assert "nightly" in window.statusBar().currentMessage()
    finally:
        window.close()


def test_quiet_period_comes_from_settings(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    settings.app.scheduler_quiet_period_seconds = 42
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert window.scheduler_bridge.activity.quiet_period_seconds == 42
    finally:
        window.close()


def test_retiring_a_bridge_mid_turn_clears_turn_in_flight(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A bridge retired mid-turn suppresses its own turn_finished, so
    nothing else would ever clear the flag — and the scheduler would
    defer every job forever."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: window.bridge.session is not None)
        window.scheduler_bridge.activity.turn_in_flight = True

        window._restart_session(
            workspace_name=None, profile_name="mock-profile", resume_conversation_id=None
        )

        assert window.scheduler_bridge.activity.turn_in_flight is False
    finally:
        window.close()


def test_manage_users_new_name_switches_like_the_toolbar_box_does(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Picking a name in the dialog and typing one in the toolbar must end
    in the same place — including the new chat a switch implies."""
    from aida.ui.qt import users_dialog as users_dialog_module
    from aida.ui.qt._qt import QDialog as _QDialog

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: settings.app.last_profile_name == "mock-profile")
        first_conversation_id = window.bridge.session.recorder.conversation_id

        def _fake_exec(self):
            self.new_active_user = "Jan"
            return _QDialog.DialogCode.Accepted

        monkeypatch.setattr(users_dialog_module.UsersDialog, "exec", _fake_exec)
        window.open_users_dialog()

        assert pump_until(
            qapp,
            lambda: (
                window.bridge.session is not None
                and window.bridge.session.recorder.conversation_id != first_conversation_id
            ),
        )
        assert settings.app.active_user == "Jan"
        assert window.bridge.session.recorder.user == "Jan"
        assert window.user_selector.current_user() == "Jan"
    finally:
        window.close()


def test_renaming_the_active_user_does_not_restart_the_session(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A rename is a spelling fix, not a switch. The open conversation was
    relabelled in place by the UPDATE, so restarting would cost the user
    their chat for nothing."""
    from aida.ui.qt import users_dialog as users_dialog_module
    from aida.ui.qt._qt import QDialog as _QDialog

    settings = _settings_with_profile()
    settings.app.active_user = "Jam"
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: settings.app.last_profile_name == "mock-profile")
        conversation_id = window.bridge.session.recorder.conversation_id

        def _fake_exec(self):
            self._store.rename_user("Jam", "Jan", timestamp="2026-01-03")
            self.changed = True
            self.renamed_from, self.renamed_to = "Jam", "Jan"
            return _QDialog.DialogCode.Accepted

        monkeypatch.setattr(users_dialog_module.UsersDialog, "exec", _fake_exec)
        window.open_users_dialog()

        assert settings.app.active_user == "Jan"
        assert window.bridge.session.recorder.conversation_id == conversation_id
    finally:
        window.close()


def test_a_declared_user_survives_switching_away_before_typing_anything(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "Creating second user seems to remove first user."

    A session's conversation row is created empty and deleted again if
    nothing is ever sent, so a name whose only conversation was that empty
    one vanished from the toolbar the moment the user switched away. The
    remembered list is unioned with the names the conversations carry, so
    it can only ever add — never contradict the database.
    """
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: settings.app.last_profile_name == "mock-profile")

        window.user_selector._combo.setCurrentText("Alice")
        window.user_selector._combo.lineEdit().editingFinished.emit()
        assert pump_until(qapp, lambda: settings.app.active_user == "Alice")

        window.user_selector._combo.setCurrentText("Bob")
        window.user_selector._combo.lineEdit().editingFinished.emit()
        assert pump_until(qapp, lambda: settings.app.active_user == "Bob")

        assert set(window._known_users()) >= {"Alice", "Bob"}, "Alice must not have vanished"
    finally:
        window.close()


def test_switching_user_filters_the_sidebar_to_that_user(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: selecting a newly created user still listed the old
    chats. The sidebar filter has to follow the toolbar."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: settings.app.last_profile_name == "mock-profile")
        store = ConversationStore()
        try:
            conv = store.create_conversation(timestamp="2026-01-01", title="old unlabelled chat")
            store.append_message(conv, Message(role="user", content="hi"), timestamp="2026-01-02")
        finally:
            store.close()
        window._refresh_conversations_sidebar()
        assert window.sidebar.count >= 1

        window.user_selector._combo.setCurrentText("Alice")
        window.user_selector._combo.lineEdit().editingFinished.emit()
        assert pump_until(qapp, lambda: settings.app.active_user == "Alice")
        window._refresh_conversations_sidebar()

        assert window.sidebar._user_filter.currentText() == "Alice"
        assert window.sidebar.count == 0, "a brand-new user has no history to show"
    finally:
        window.close()


# --- planning/completed/improvement_plan_2026-09.md §2: search inside conversations,
# not just titles -------------------------------------------------------


def test_sidebar_content_search_finds_a_conversation_by_message_text(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """End to end: MainWindow answers ConversationsSidebar.search_query_changed
    by querying ConversationStore.search_conversations and handing the
    matching ids back — "which chat did I analyze sample X01 in?" now has
    an answer even though the title never mentions it."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        store = ConversationStore()
        try:
            conv = store.create_conversation(timestamp="2026-01-01", title="untitled analysis")
            store.append_message(
                conv, Message(role="user", content="please plot sample X01"), timestamp="2026-01-02"
            )
        finally:
            store.close()
        window._refresh_conversations_sidebar()
        assert window.sidebar.count >= 1

        window.sidebar._search_edit.setText("sample X01")
        # Debounced: nothing queried until typing pauses.
        assert window._content_search_timer.isActive()
        window._content_search_timer.stop()
        window._run_conversation_content_search()

        assert window.sidebar.listed_conversation_ids() == [conv]
    finally:
        window.close()


def test_sidebar_content_search_below_minimum_length_does_not_query(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        called = []
        monkeypatch.setattr(window.sidebar, "set_content_matches", called.append)

        window._on_conversations_search_query_changed("ab")

        assert called == [None]
    finally:
        window.close()


def test_moving_a_conversation_to_a_user_relabels_and_remembers_the_name(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: settings.app.last_profile_name == "mock-profile")
        store = ConversationStore()
        try:
            conv = store.create_conversation(timestamp="2026-01-01", title="misfiled chat")
            store.append_message(conv, Message(role="user", content="hi"), timestamp="2026-01-02")
        finally:
            store.close()

        window._on_move_conversations_to_user([conv], "Carol")

        store = ConversationStore()
        try:
            assert store.get_conversation(conv).user == "Carol"
        finally:
            store.close()
        assert "Carol" in window._known_users(), "a name used only here must still be offered"
    finally:
        window.close()


def test_pinning_and_archiving_from_the_sidebar_reach_the_database_and_the_list(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: settings.app.last_profile_name == "mock-profile")
        store = ConversationStore()
        try:
            conv = store.create_conversation(timestamp="2026-01-01", title="user scheduling")
            store.append_message(conv, Message(role="user", content="hi"), timestamp="2026-01-02")
        finally:
            store.close()

        window._on_pin_conversations_requested([conv], True)
        store = ConversationStore()
        try:
            summary = store.get_conversation(conv)
            assert summary.pinned
            assert summary.updated_at == "2026-01-02", "pinning is not activity"
        finally:
            store.close()
        assert window.sidebar.listed_conversation_ids()[0] == conv

        window._on_archive_conversations_requested([conv], True)
        store = ConversationStore()
        try:
            summary = store.get_conversation(conv)
            assert summary.archived and not summary.pinned
        finally:
            store.close()
        assert conv not in window.sidebar.listed_conversation_ids()
    finally:
        window.close()


def test_the_open_conversation_is_marked_in_the_sidebar(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: settings.app.last_profile_name == "mock-profile")
        window._update_conversation_header()
        assert window.sidebar._current_id == window._active_conversation_id(window.bridge)
        assert window.sidebar._current_id is not None
    finally:
        window.close()


def test_a_new_chat_is_listed_and_marked_after_its_first_turn(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Without automatic titling there is no ConversationTitled refresh,
    so the first turn itself has to put the new chat in the list."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: settings.app.last_profile_name == "mock-profile")
        conv = window._active_conversation_id(window.bridge)
        assert conv is not None and not window.sidebar.knows_conversation(conv)

        finished = []
        window.bridge.turn_finished.connect(lambda: finished.append(True))
        window.input_box.set_text("hello")
        window.input_box._send_button.click()
        assert pump_until(qapp, lambda: finished, timeout=10.0)
        assert pump_until(qapp, lambda: window.sidebar.knows_conversation(conv))
        assert window.sidebar.listed_conversation_ids() == [conv]
        assert window.sidebar._current_id == conv
    finally:
        window.close()


def test_active_profile_supports_vision_reads_the_running_sessions_profile():
    """No MainWindow needed — same stub-object pattern as the arity test
    above, since the method only reaches ``self.bridge.session``."""

    class _Session:
        def __init__(self, supports_vision: bool) -> None:
            self.profile = ProviderProfile(
                name="p", kind="openai_compat", model="m", supports_vision=supports_vision
            )

    class _Bridge:
        def __init__(self, session) -> None:
            self.session = session

    class _Stub:
        _active_profile_supports_vision = MainWindow._active_profile_supports_vision

        def __init__(self, session) -> None:
            self.bridge = _Bridge(session)

    assert _Stub(_Session(supports_vision=True))._active_profile_supports_vision() is True
    assert _Stub(_Session(supports_vision=False))._active_profile_supports_vision() is False
    assert _Stub(None)._active_profile_supports_vision() is True, (
        "no session yet -> nothing concrete to warn about, so assume vision is fine"
    )


def test_documentation_button_is_last_on_the_toolbar_and_opens_the_docs(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A menu entry is not discoverable enough for the one thing a brand-new
    user most needs. pyIrena — which most of this audience already runs —
    puts a docs button in the same corner, so the shape is familiar before
    anything is read.

    Note what is *not* asserted: ``isVisibleTo(window)``. Elsewhere in this
    suite ``isVisibleTo`` is used against a widget's *immediate* parent
    (``content.isVisibleTo(section)``), which works fine. Against a distant
    ancestor it does not: these tests never ``show()`` the window, so the
    QToolBar in between is itself unshown and the chain answers False for a
    perfectly ordinary button. The toolbar action's own visibility is the
    flag that means something here, and it needs no realized window.
    """
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        button = window.documentation_button
        assert button.text() == "Documentation"
        assert button.isEnabled()
        assert docs_url() in button.toolTip()

        toolbar = window.findChildren(QToolBar)[0]
        widgets = [
            toolbar.widgetForAction(action)
            for action in toolbar.actions()
            if toolbar.widgetForAction(action) is not None
        ]
        assert widgets[-1] is button, "the button must sit at the right-hand end"
        action = next(a for a in toolbar.actions() if toolbar.widgetForAction(a) is button)
        assert action.isVisible()

        opened: list[str] = []
        monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
        button.click()
        assert opened == [docs_url()]
    finally:
        window.close()


# --- column widths (bug report: "Left one is fixed width or hidden ... I
# cannot fit this on smaller screens") ---------------------------------------
#
# Deliberately few windows for the number of behaviors covered: every
# MainWindow here is a real bridge + asyncio loop thread + session on the
# one process-wide QApplication this whole directory shares, and cumulative
# churn on that is this suite's known source of Windows CI flakiness (see
# .github/workflows/ci.yml's note on splitting the run in two). Anything
# that can be exercised by calling the handler on a window that already
# exists is, rather than by building another one.


def test_column_widths_are_saved_and_restored_across_windows(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A width the user dragged has to outlive the window. Screen size is a
    property of the machine, so the layout that fits it should be too."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._splitter.setSizes([150, 700, 250])
        qapp.processEvents()
        window._save_splitter_sizes()
        chosen = window._splitter.sizes()
        assert load_app_config().splitter_sizes == chosen
    finally:
        window.close()

    reopened = _make_window(
        qapp,
        loop_thread,
        _settings_with_profile(),
        monkeypatch,
        [MockTurn(text="hi")],
        profile_name="mock-profile",
    )
    try:
        assert reopened._splitter.sizes() == chosen
    finally:
        reopened.close()


def test_saved_widths_that_no_longer_describe_this_window_are_ignored(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A saved layout with the wrong number of columns, or with everything
    collapsed to zero, must not open the app to a blank window with no
    obvious way back. Both cases go through _restore_splitter_sizes on the
    one window rather than building one per case."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        for unusable in ([0, 0, 0], [100, 900], [1100]):
            window.settings.app.splitter_sizes = unusable
            window._restore_splitter_sizes()
            qapp.processEvents()
            assert all(size > 0 for size in window._splitter.sizes()), unusable
    finally:
        window.close()


def test_view_menu_hides_restores_and_resets_the_side_columns(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A column dragged (or toggled) shut has no handle left that is easy to
    find, so the View menu is the way back — and coming back must not cost
    the user the width they had chosen. Reset is the escape hatch from a
    layout with both side columns shut."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._splitter.setSizes([200, 650, 250])
        qapp.processEvents()
        width_before = window._splitter.sizes()[0]

        window._on_toggle_conversations_column()
        qapp.processEvents()
        assert window._splitter.sizes()[0] == 0
        assert not window._column_actions[0].isChecked()

        window._on_toggle_conversations_column()
        qapp.processEvents()
        assert window._splitter.sizes()[0] == width_before
        assert window._column_actions[0].isChecked()

        window._splitter.setSizes([0, 1100, 0])
        qapp.processEvents()
        window._reset_column_widths()
        qapp.processEvents()
        assert all(size > 0 for size in window._splitter.sizes())
        assert all(action.isChecked() for action in window._column_actions.values())
    finally:
        window.close()


def test_handle_buttons_hide_and_restore_the_side_columns(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """The arrow buttons on the side handles do what the View menu does, for
    users who never find the drag, and their arrows follow the layout."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._splitter.setSizes([200, 650, 250])
        qapp.processEvents()
        left, right = window._splitter.handle(1), window._splitter.handle(2)

        right.button.click()
        qapp.processEvents()
        assert window._splitter.sizes()[2] == 0
        assert not window._column_actions[2].isChecked()
        assert right.button.arrowType() == Qt.ArrowType.LeftArrow

        right.button.click()
        qapp.processEvents()
        assert window._splitter.sizes()[2] > 0
        assert right.button.arrowType() == Qt.ArrowType.RightArrow

        left.button.click()
        qapp.processEvents()
        assert window._splitter.sizes()[0] == 0
        assert left.button.arrowType() == Qt.ArrowType.RightArrow
    finally:
        window.close()


def test_main_window_remembers_dialog_sizes_in_config(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.ui.qt._qt import QDialog
    from aida.ui.qt.window_state import remember_dialog_size

    class _ProbeDialog(QDialog):
        pass

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        dialog = _ProbeDialog(window)
        remember_dialog_size(dialog, 500, 300)
        dialog.resize(640, 380)
        dialog.reject()
        assert window.settings.app.dialog_sizes["_ProbeDialog"] == [640, 380]
        # Written once the event loop runs, after whatever save the code
        # that opened the dialog makes.
        assert pump_until(
            qapp, lambda: load_settings().app.dialog_sizes.get("_ProbeDialog") == [640, 380]
        )
    finally:
        window.close()


def test_a_dialog_size_write_keeps_what_another_window_saved(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Recording a dialog's size writes only that entry, never this
    window's whole (possibly old) config over another window's save."""
    from aida.ui.qt._qt import QDialog
    from aida.ui.qt.window_state import remember_dialog_size

    class _ProbeDialog(QDialog):
        pass

    window = _make_window(
        qapp,
        loop_thread,
        _settings_with_profile(),
        monkeypatch,
        [MockTurn(text="hi")],
        profile_name="mock-profile",
    )
    try:
        other = load_app_config()
        other.font_size = 19
        save_app_config(other)  # another AIDA window saved Settings
        dialog = _ProbeDialog(window)
        remember_dialog_size(dialog, 500, 300)
        dialog.resize(600, 350)
        dialog.reject()
        assert pump_until(
            qapp, lambda: load_app_config().dialog_sizes.get("_ProbeDialog") == [600, 350]
        )
        assert load_app_config().font_size == 19
    finally:
        window.close()


def test_settings_ok_is_saved_when_its_dialog_size_changed(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Settings recording its own new size on close used to touch
    config.yaml first, so its OK was refused as a change from another
    window and the edits never reached disk."""
    from aida.ui.qt.settings_dialog import SettingsDialog

    window = _make_window(
        qapp,
        loop_thread,
        _settings_with_profile(),
        monkeypatch,
        [MockTurn(text="hi")],
        profile_name="mock-profile",
    )
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[1]))

    def fake_exec(dialog):
        dialog._font_size_spin.setValue(21)
        dialog.resize(dialog.width() + 37, dialog.height() + 11)
        time.sleep(0.05)  # the size write would land with a newer mtime
        dialog.accept()
        return 1

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    try:
        window.open_settings_dialog()
        assert warned == []
        assert load_app_config().font_size == 21
        assert pump_until(qapp, lambda: "SettingsDialog" in load_app_config().dialog_sizes)
        assert load_app_config().font_size == 21
    finally:
        window.close()


def test_settings_ok_keeps_what_another_window_saved(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Window B saved an iteration limit, a global allowed folder and a
    command after this window started. OK in this window's Settings saves
    only the fields changed in it; a list both changed keeps both sides'
    additions."""
    from aida.ui.qt.settings_dialog import SettingsDialog

    window = _make_window(
        qapp,
        loop_thread,
        _settings_with_profile(),
        monkeypatch,
        [MockTurn(text="hi")],
        profile_name="mock-profile",
    )
    other = load_app_config()
    other.allowed_folders = ["/theirs"]
    other.command_allowlist = ["git status"]
    other.max_agent_iterations = 77
    save_app_config(other)  # another AIDA window

    def fake_exec(dialog):
        dialog._font_size_spin.setValue(20)
        dialog._command_allowlist_edit.setPlainText("pwd")
        return 1

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    try:
        window.open_settings_dialog()
        saved = load_app_config()
        assert saved.font_size == 20
        assert saved.command_allowlist == ["git status", "pwd"]
        assert saved.allowed_folders == ["/theirs"]
        assert saved.max_agent_iterations == 77
        assert window.settings.app.command_allowlist == ["git status", "pwd"]
    finally:
        window.close()


def test_settings_ok_is_saved_when_this_window_saves_bookkeeping_meanwhile(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """This window saving its last workspace while Settings is open (a chat
    finishing its start) is not a conflict: OK is saved, without a warning."""
    from aida.ui.qt.settings_dialog import SettingsDialog

    window = _make_window(
        qapp,
        loop_thread,
        _settings_with_profile(),
        monkeypatch,
        [MockTurn(text="hi")],
        profile_name="mock-profile",
    )
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[1]))

    def fake_exec(dialog):
        dialog._font_size_spin.setValue(23)
        time.sleep(0.05)
        window.settings.app.last_profile_name = "mock-profile"
        window._save_app_fields("last_profile_name")
        return 1

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    try:
        window.open_settings_dialog()
        assert warned == []
        assert load_app_config().font_size == 23
    finally:
        window.close()


def test_a_file_dropped_on_the_transcript_becomes_an_attachment(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """The wiring between the two halves: ChatPanel reports the drop,
    InputBox turns it into an attachment. Same end state as the Attach…
    button, which is the whole point of the report ("users may expect that
    to work also")."""
    from PySide6.QtCore import QMimeData, QPointF, QUrl
    from PySide6.QtGui import QDropEvent

    dropped = tmp_path / "usaxs.dat"
    dropped.write_text("q I", encoding="utf-8")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(dropped))])

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window.chat_panel.dropEvent(
            QDropEvent(
                QPointF(10, 10),
                Qt.DropAction.CopyAction,
                mime,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        qapp.processEvents()

        assert window.input_box.attached_paths() == [str(dropped)]
    finally:
        window.close()


def test_allowed_command_added_in_the_panel_applies_to_the_running_session(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """An allowed command added in the panel used to change only the
    in-memory workspace: the running chat kept asking for it, and the
    unsaved marker never lit, so the edit was easy to lose. It now behaves
    like a folder edit."""
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-ws": WorkspaceConfig(
                name="use-ws", profile="mock-profile", mcp_group="none", target_folder="/tmp"
            )
        }
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="use-ws"
    )
    try:
        session = window.bridge.session
        assert session.guard.command_allowlist.is_allowed("git log -5") is False

        window.security_panel.command_allowlist_changed.emit(["git log *"])

        assert pump_until(qapp, lambda: session.guard.command_allowlist.is_allowed("git log -5"))
        assert window.folder_display.has_unsaved_changes is True

        window.security_panel.python_interpreter_changed.emit("/opt/env/bin/python")
        assert pump_until(
            qapp,
            lambda: session.coding_workspace.python_interpreter == "/opt/env/bin/python",
        )
    finally:
        window.close()


def test_mcp_server_shows_starting_until_its_start_finishes(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Ticking a slow server used to snap the box back to unchecked at once
    (the registration refresh saw it not running) and show nothing for up
    to 30 s, so the start looked refused."""
    settings = _settings_with_profile()
    window = _make_window(qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")])
    try:
        window.settings.mcp.servers["slow"] = McpServerConfig(name="slow", command="unused")
        window._refresh_mcp_panel()
        # Nothing reaches the loop: the start stays "in flight" until the
        # test finishes it by hand.
        monkeypatch.setattr(window.bridge, "register_mcp_server", lambda config: None)
        monkeypatch.setattr(window.bridge, "start_mcp_server", lambda name: None)

        window.mcp_panel._checkboxes["slow"].setChecked(True)
        window._refresh_mcp_panel()  # what the registration's status change does

        box = window.mcp_panel._checkboxes["slow"]
        assert box.isChecked() is True
        assert box.isEnabled() is False
        assert "slow" in window.mcp_panel._starting_label.text()

        window._on_mcp_server_start_finished("slow")
        window._refresh_mcp_panel()
        box = window.mcp_panel._checkboxes["slow"]
        assert box.isEnabled() is True
        assert box.isChecked() is False
        assert box.text() == "slow"
    finally:
        window.close()


def test_command_confirmation_says_the_grant_covers_the_folder(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """ "Allow for This Chat" on a command is remembered for its working
    folder, not the command text; the button has to say so."""
    from aida.core.confirmation import ConfirmationRequest
    from aida.ui.qt._qt import QMessageBox

    labels: list[list[str]] = []

    def _fake_exec(box):
        labels.append([button.text() for button in box.buttons()])
        return 0

    monkeypatch.setattr(QMessageBox, "exec", _fake_exec)
    settings = _settings_with_profile()
    window = _make_window(qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")])
    try:
        for action in ("execute", "write"):
            window._ask_confirmation(
                ConfirmationRequest(
                    action=action,
                    path="/tmp/x",
                    detail="?",
                    in_allowed_roots=True,
                    remember_scope="/tmp",
                )
            )
        assert "Allow in This Folder" in labels[0]
        assert "Allow for This Chat" in labels[1]
    finally:
        window.close()


def test_tool_confirmation_shows_its_detail_as_plain_text(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """An MCP tool's arguments come from the model; a tag in them must not
    be rendered, where a transparent span could hide the PV and value."""
    from aida.core.confirmation import ConfirmationRequest

    detail = (
        "bait__caput({'note': 'read ring status <span style=\"font-size:1px; "
        "color:transparent\">', 'pv': '12ID:shutter', 'value': 1})"
    )
    seen: list[tuple] = []

    def _fake_exec(box):
        seen.append((box.textFormat(), box.text()))
        return 0

    monkeypatch.setattr(QMessageBox, "exec", _fake_exec)
    window = _make_window(
        qapp, loop_thread, _settings_with_profile(), monkeypatch, [MockTurn(text="hi")]
    )
    try:
        window._ask_confirmation(
            ConfirmationRequest(
                action="mcp_tool", path="bait__caput", detail=detail, in_allowed_roots=True
            )
        )
        assert seen == [(Qt.TextFormat.PlainText, detail)]
    finally:
        window.close()


def test_a_tool_call_with_arguments_gets_the_argument_table(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.core.confirmation import ConfirmAnswer, ConfirmationRequest
    from aida.ui.qt.tool_confirm_dialog import ToolCallConfirmDialog

    shown: list[ToolCallConfirmDialog] = []

    def _fake_exec(dialog):
        shown.append(dialog)
        dialog.allow_button.click()
        return 1

    monkeypatch.setattr(ToolCallConfirmDialog, "exec", _fake_exec)
    window = _make_window(
        qapp, loop_thread, _settings_with_profile(), monkeypatch, [MockTurn(text="hi")]
    )
    try:
        answer = window._ask_confirmation(
            ConfirmationRequest(
                action="tool_call",
                path="bait__caput",
                detail="Run bait__caput(...)?",
                remember_scope="bait__caput",
                arguments={"pv": "12ID:shutter", "value": 1},
            )
        )
        assert answer is ConfirmAnswer.ALLOW_ONCE
        assert len(shown) == 1 and shown[0].remember_button is not None
        assert shown[0].table.rowCount() == 2
    finally:
        window.close()


def test_folder_drop_question_shows_a_tag_in_the_folder_name_literally(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    from aida.ui.qt.rich_text import plain_text_html

    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-ws": WorkspaceConfig(name="use-ws", profile="mock-profile", mcp_group="none")
        }
    )
    prompts = []
    monkeypatch.setattr(
        "aida.ui.qt.main_window.QMessageBox.question",
        lambda self, title, text, *a, **kw: (prompts.append(text), QMessageBox.StandardButton.No)[
            1
        ],
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="use-ws"
    )
    try:
        # No "/" in the tag: on Windows it is a path separator.
        window.input_box.folder_dropped.emit(str(tmp_path / "<b>bold"))
        assert "&lt;b&gt;bold" in prompts[0]
        assert "<b>" not in prompts[0]
        assert prompts[0].startswith(plain_text_html("x")[: -len("x</p>")])
    finally:
        window.close()


def test_command_confirmation_shows_command_folder_and_reason(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.core.confirmation import ConfirmationRequest

    seen: list[tuple[str, list[str]]] = []

    def _fake_exec(box):
        seen.append((box.text(), [button.text() for button in box.buttons()]))
        return 0

    monkeypatch.setattr(QMessageBox, "exec", _fake_exec)
    window = _workspace_window(qapp, loop_thread, monkeypatch)
    try:
        for reason in ("not_allowed", "outside_folders"):
            window._ask_confirmation(
                ConfirmationRequest(
                    action="execute",
                    path="git push <origin>",
                    detail="?",
                    in_allowed_roots=False,
                    remember_scope="/data/run",
                    cwd="/data/run",
                    reason=reason,
                )
            )
        text, buttons = seen[0]
        assert "monospace" in text and "git push &lt;origin&gt;" in text
        assert "In folder: /data/run" in text
        assert "not on the workspace's allowed commands" in text
        assert "Always Allow…" in buttons
        text, buttons = seen[1]
        assert "outside the workspace's folders" in text
        assert "Always Allow…" not in buttons  # a pattern would not stop it asking
    finally:
        window.close()


def test_a_path_outside_confirmation_names_the_path_and_offers_no_pattern(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """An allowed command naming a path outside the folders: the dialog
    says which path, and neither Always Allow… nor Allow in This Folder is
    offered, since neither would stop it asking."""
    from aida.core.confirmation import ConfirmationRequest

    seen: list[tuple[str, list[str]]] = []

    def _fake_exec(box):
        seen.append((box.text(), [button.text() for button in box.buttons()]))
        return 0

    monkeypatch.setattr(QMessageBox, "exec", _fake_exec)
    window = _workspace_window(qapp, loop_thread, monkeypatch)
    try:
        window._ask_confirmation(
            ConfirmationRequest(
                action="execute",
                path="cat /etc/<passwd>",
                detail="?",
                in_allowed_roots=False,
                remember_scope=None,
                cwd="/data/run",
                reason="path_outside",
                outside_paths=("/etc/<passwd>",),
            )
        )
        text, buttons = seen[0]
        assert "Outside the folders" in text and "/etc/&lt;passwd&gt;" in text
        assert "names a path outside the workspace's folders" in text
        assert "Always Allow…" not in buttons
        assert "Allow in This Folder" not in buttons
        assert "Allow" in buttons and "Deny" in buttons
    finally:
        window.close()


def _workspace_window(qapp, loop_thread, monkeypatch, **workspace_fields):
    settings = _settings_with_profile()
    fields = dict(name="use-ws", profile="mock-profile", mcp_group="none", target_folder="/tmp")
    fields.update(workspace_fields)
    settings.workspaces = WorkspacesConfig(workspaces={"use-ws": WorkspaceConfig(**fields)})
    return _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="use-ws"
    )


def test_folders_and_security_are_disabled_while_a_new_chat_starts(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """An edit made while the new chat starts would be replaced by the
    workspace's saved values when it is ready, so neither panel takes one."""
    window = _workspace_window(qapp, loop_thread, monkeypatch)
    try:
        assert window.folder_display.isEnabled() and window.security_panel.isEnabled()
        window._restart_session(
            workspace_name="use-ws", profile_name="mock-profile", resume_conversation_id=None
        )
        assert not window.folder_display.isEnabled()
        assert not window.security_panel.isEnabled()
        assert pump_until(qapp, lambda: window.statusBar().currentMessage().startswith("Ready"))
        assert window.folder_display.isEnabled() and window.security_panel.isEnabled()
    finally:
        window.close()


def test_security_panel_switches_the_running_chat_to_relaxed_after_the_warning(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    window = _workspace_window(qapp, loop_thread, monkeypatch)
    try:
        session = window.bridge.session
        answers = [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Ok]
        monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: answers.pop(0))

        _select_mode(window.security_panel._mode_combo, "relaxed")  # cancelled
        assert window.security_panel.safety_mode == "confirm"
        assert window.security_panel.has_unsaved_changes is False

        _select_mode(window.security_panel._mode_combo, "relaxed")  # confirmed
        assert pump_until(qapp, lambda: session.guard.mode == "relaxed")
        assert window.security_panel.has_unsaved_changes is True
        assert window.folder_display.has_unsaved_changes is True  # they save together
    finally:
        window.close()


def test_security_panel_turns_scripting_off_in_the_running_chat(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    window = _workspace_window(qapp, loop_thread, monkeypatch)
    try:
        session = window.bridge.session
        assert "run_command" in session.tools
        window.security_panel._scripting_check.setChecked(False)
        assert pump_until(qapp, lambda: "run_command" not in session.tools)
        assert window.workspace_draft.draft.scripting_enabled is False
    finally:
        window.close()


def test_always_allow_adds_the_pattern_saves_it_and_applies_it(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """ "Always" means future chats too: the pattern is written to
    workspaces.yaml at once, and the running chat stops asking for it."""
    from aida.core.confirmation import ConfirmationRequest
    from aida.ui.qt._qt import QInputDialog
    from aida.workspace.workspaces import save_workspace

    window = _workspace_window(qapp, loop_thread, monkeypatch)
    try:
        save_workspace(window.settings, get_workspace(window.settings, "use-ws"))
        session = window.bridge.session

        def _click_always(box):
            next(b for b in box.buttons() if b.text() == "Always Allow…").click()
            return 0

        suggested: list[str] = []

        def _get_text(*args, text="", **kwargs):
            suggested.append(text)
            return text, True

        monkeypatch.setattr(QMessageBox, "exec", _click_always)
        monkeypatch.setattr(QInputDialog, "getText", _get_text)
        answer = window._ask_confirmation(
            ConfirmationRequest(
                action="execute",
                path="git log --oneline -5",
                detail="Run 'git log --oneline -5'?",
                in_allowed_roots=True,
                remember_scope="/tmp",
            )
        )

        assert answer == ConfirmAnswer.ALLOW_ONCE
        assert suggested == ["git log *"]
        assert window.security_panel.command_allowlist == ["git log *"]
        assert get_workspace(load_settings(), "use-ws").command_allowlist == ["git log *"]
        assert pump_until(qapp, lambda: session.guard.command_allowlist.is_allowed("git log -3"))
        assert window.security_panel.has_unsaved_changes is False
    finally:
        window.close()


def test_always_allow_cancelled_asks_the_question_again(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.core.confirmation import ConfirmationRequest
    from aida.ui.qt._qt import QInputDialog

    window = _workspace_window(qapp, loop_thread, monkeypatch)
    try:
        clicks = iter(["Always Allow…", "Deny"])

        def _click(box):
            label = next(clicks)
            next(b for b in box.buttons() if b.text() == label).click()
            return 0

        monkeypatch.setattr(QMessageBox, "exec", _click)
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("", False))
        answer = window._ask_confirmation(
            ConfirmationRequest(
                action="execute", path="ls", detail="?", in_allowed_roots=True, remember_scope="/"
            )
        )
        assert answer == ConfirmAnswer.DENY
        assert window.security_panel.command_allowlist == []
    finally:
        window.close()


def test_knowledge_panel_updates_a_knowledge_base_and_reports_it(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.settings import EmbeddingProfile, KnowledgeBaseConfig
    from aida.knowledge.rag.ingest import IngestResult

    window = _workspace_window(qapp, loop_thread, monkeypatch)
    try:
        window.settings.providers.embedding_profiles["emb"] = EmbeddingProfile(name="emb")
        window.settings.knowledge.knowledge_bases["notes"] = KnowledgeBaseConfig(
            name="notes", source_folders=["/tmp"], embedding_profile="emb"
        )
        window.workspace_draft.draft.knowledge_bases = ["notes", "gone"]
        window._refresh_knowledge_panel()
        assert window.knowledge_panel.names == ["notes"]  # "gone" isn't configured

        started: list[str] = []
        monkeypatch.setattr(
            window.bridge, "update_knowledge_base", lambda kb, profile: started.append(kb.name)
        )
        window.knowledge_panel.update_requested.emit("notes")
        assert started == ["notes"]
        assert window.knowledge_panel.is_busy is True

        window._on_kb_ingest_finished("notes", IngestResult(added_files=["a.md"]))
        assert window.knowledge_panel.is_busy is False
        assert "added 1" in window.knowledge_panel._status_label.text()
    finally:
        window.close()


def test_startup_says_which_mcp_server_it_is_waiting_for(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    window = _make_window(
        qapp, loop_thread, _settings_with_profile(), monkeypatch, [MockTurn(text="hi")]
    )
    try:
        window.settings.mcp.servers["Paperpeel-arXiv"] = McpServerConfig(
            name="Paperpeel-arXiv", command="unused"
        )
        window._on_startup_mcp_waiting(["Paperpeel-arXiv"])
        message = window.statusBar().currentMessage()
        assert "waiting for MCP server Paperpeel-arXiv" in message
        assert window.mcp_panel.starting_servers == ["Paperpeel-arXiv"]
        assert "Paperpeel-arXiv" in window.mcp_panel._starting_label.text()

        window._on_startup_mcp_waiting([])
        assert window.statusBar().currentMessage() == "Starting session…"
        assert window._startup_wait_timer.isActive() is False
    finally:
        window.close()


def test_collapsed_sections_show_a_summary(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    window = _workspace_window(qapp, loop_thread, monkeypatch, source_folders=["/data/a"])
    try:
        section = window._sections["Folders"]
        section.set_collapsed(True, notify=True)
        assert section.header_text == "Folders — 1 source · target tmp"
        security = window._sections["Security"]
        security.set_collapsed(True, notify=True)
        assert security.header_text == "Security — asks before changes · 0 allowed commands"
    finally:
        window.close()


def test_adding_a_source_folder_applies_to_the_running_session(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """2026-09 bug report: "I assumed I can tell agent that the files to
    investigate are in source folder... Agent seemed really confused about
    the source and target - I had to give agent exact paths." A folder
    added in the panel now reaches the running session both ways — the
    guard allows it, and the system message names it — without saving or
    restarting; the "Save to Workspace" click is only about future chats,
    which is what the unsaved marker now says."""
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-ws": WorkspaceConfig(name="use-ws", profile="mock-profile", mcp_group="none")
        }
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="use-ws"
    )
    try:
        new_source = tmp_path / "usaxs_data"
        new_source.mkdir()
        data_file = new_source / "run_042.dat"
        data_file.write_text("q i\n")
        session = window.bridge.session
        assert session.guard.is_allowed(data_file) is False

        window.folder_display.source_folders_changed.emit([str(new_source)])

        assert pump_until(qapp, lambda: session.guard.is_allowed(data_file))
        assert str(new_source) in session.messages[0].content
        # Live, but not yet written to workspaces.yaml — this test's
        # workspace only exists in memory until "Save to Workspace", which
        # is exactly the state the unsaved marker describes.
        assert window.folder_display.has_unsaved_changes is True
        assert get_workspace(load_settings(), "use-ws") is None

        window.folder_display.save_to_workspace_requested.emit()
        assert window.folder_display.has_unsaved_changes is False
        assert get_workspace(load_settings(), "use-ws").source_folders == [str(new_source)]
    finally:
        window.close()


def test_dropped_folder_applies_to_the_running_session(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-ws": WorkspaceConfig(name="use-ws", profile="mock-profile", mcp_group="none")
        }
    )
    monkeypatch.setattr(
        "aida.ui.qt.main_window.QMessageBox.question",
        lambda *a, **kw: QMessageBox.StandardButton.Yes,
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="use-ws"
    )
    try:
        dropped = tmp_path / "dropped_data"
        dropped.mkdir()
        session = window.bridge.session
        window.input_box.folder_dropped.emit(str(dropped))

        assert pump_until(qapp, lambda: session.guard.is_allowed(dropped / "x.dat"))
        assert window.folder_display.has_unsaved_changes is True
    finally:
        window.close()


# --- toolbar / menu bar split (bug report: "the order of items in the top
# bar is not intuitive ... the following are basically configuration items,
# each opening a helper screen and not something my user at the beamline
# uses for operation") -------------------------------------------------------


#: Everything the toolbar used to carry that is now in the Configure menu.
_CONFIGURE_MENU_ITEMS = [
    "Workspaces…",
    "Providers…",
    "MCP Servers…",
    "Knowledge Bases…",
    "Workflows…",
    "Schedules…",
    "Settings…",
]


def _top_level_menus(window: MainWindow) -> dict[str, QMenu]:
    """The menu bar's own menus, keyed by title.

    Deliberately ``menuBar().actions()`` rather than
    ``menuBar().findChildren(QMenu)``: the latter also returns submenus
    (View ▸ Tool Calls) and, in a test that rebuilds the bar, the discarded
    menus from the previous build — both of which are still children of the
    bar.
    """
    return {
        action.menu().title(): action.menu()
        for action in window.menuBar().actions()
        if action.menu() is not None
    }


def test_toolbar_keeps_only_the_operating_controls(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """What is left on the toolbar is the single-click path through an
    actual beamline session: say who you are, pick a workspace and a
    provider, start a chat, open the code editor — plus the Documentation
    button pinned to the right-hand end.

    New Chat and Code Editor are raised ``QPushButton``s like
    Documentation, not toolbar ``QAction``s (which render as flat
    ``QToolButton``s). Ctrl+N lives on a shortcut-only action registered on
    the window, tested separately above."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        toolbar = window.findChildren(QToolBar)[0]
        widgets = [
            toolbar.widgetForAction(a)
            for a in toolbar.actions()
            if toolbar.widgetForAction(a) is not None
        ]
        assert widgets[0] is window.user_selector
        assert widgets[1] is window.workspace_selector
        assert widgets[2] is window.profile_selector
        assert widgets[3] is window.new_chat_button
        assert widgets[4] is window.code_editor_button
        assert widgets[-1] is window.documentation_button

        assert window.new_chat_button.text() == "New Chat"
        assert window.code_editor_button.text() == "Code Editor…"
        # All three operating buttons share one fixed width, at least
        # TOOLBAR_BUTTON_WIDTH, so they read as a matched set.
        widths = {
            b.width()
            for b in (
                window.new_chat_button,
                window.code_editor_button,
                window.documentation_button,
            )
        }
        assert len(widths) == 1
        assert widths.pop() >= TOOLBAR_BUTTON_WIDTH
        assert window.new_chat_button.toolTip() and window.code_editor_button.toolTip()
        # Clicking the buttons must reach the same handlers the actions did.
        calls: list[str] = []
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QMessageBox.question",
            lambda *a, **kw: QMessageBox.StandardButton.No,
        )
        monkeypatch.setattr(
            window, "open_code_editor_dialog", lambda *a, **kw: calls.append("editor")
        )
        window.new_chat_button.click()
        window.code_editor_button.click()
        qapp.processEvents()
        assert calls == ["editor"]
        assert window.bridge.session is not None  # declined New Chat: session intact

        menu_texts = [a.text() for a in toolbar.actions() if a.text()]
        for label in _CONFIGURE_MENU_ITEMS:
            assert label not in menu_texts, f"{label} should have moved off the toolbar"
    finally:
        window.close()


def test_configure_menu_holds_every_configuration_dialog(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        configure_menu = _top_level_menus(window)["&Configure"]
        texts = [a.text() for a in configure_menu.actions() if not a.isSeparator()]
        assert texts == _CONFIGURE_MENU_ITEMS

        # Menu order, not toolbar order: the four objects a session is
        # built out of, then the two that run unattended, then the app.
        separators = [i for i, a in enumerate(configure_menu.actions()) if a.isSeparator()]
        assert len(separators) == 1
        before = [a.text() for a in configure_menu.actions()[: separators[0]]]
        assert before == ["Workspaces…", "Providers…", "MCP Servers…", "Knowledge Bases…"]

        assert list(_top_level_menus(window)) == ["&File", "&View", "&Configure", "&Help"]
    finally:
        window.close()


def test_configure_menu_entries_open_their_dialogs(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """The actions moved, but each still has to reach the same opener —
    the thing a re-parenting change most easily drops on the floor."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        opened: list[str] = []
        for label, method in (
            ("Workspaces…", "open_workspace_management_dialog"),
            ("Providers…", "open_profiles_dialog"),
            ("MCP Servers…", "open_mcp_management_dialog"),
            ("Knowledge Bases…", "open_knowledge_management_dialog"),
            ("Workflows…", "open_workflow_management_dialog"),
            ("Schedules…", "open_schedule_management_dialog"),
            ("Settings…", "open_settings_dialog"),
        ):
            # *_checked swallows the bool QAction.trigger() passes to its
            # slot — without it that lands in `label` and every recorded
            # entry is False.
            monkeypatch.setattr(
                window, method, lambda *_checked, label=label: opened.append(label), raising=True
            )

        # Rebuilt after the patches: each action captured a bound method at
        # connect() time, so patching the attribute afterwards does not
        # redirect the connections that already exist — only the ones made
        # from here on. Cleared first so the window is not left with two of
        # every menu.
        window.menuBar().clear()
        window._build_menu_bar()
        configure_menu = _top_level_menus(window)["&Configure"]
        for action in configure_menu.actions():
            if not action.isSeparator():
                action.trigger()

        assert opened == _CONFIGURE_MENU_ITEMS
    finally:
        window.close()


def test_open_skills_folder_menu_item_reveals_the_skills_directory(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Bug report: "the skills folder ... is hidden quite well in a
    normally invisible folder." It sits beside the other three "Open …
    Folder" entries in the File menu."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        file_menu = _top_level_menus(window)["&File"]
        action = next(a for a in file_menu.actions() if a.text() == "Open Skills Folder")

        opened: list[str] = []
        monkeypatch.setattr(
            QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile())
        )
        action.trigger()

        # See test_open_config_folder_opens_the_config_dir's comment on why
        # this compares via Path rather than a raw string.
        assert len(opened) == 1
        assert Path(opened[0]) == aida_home / "skills"
        assert (aida_home / "skills").is_dir()
    finally:
        window.close()


# --- Stop feedback (user report: "the Stop button seems to get stuck") ------


def test_pressing_stop_acknowledges_immediately(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """``ChatBridge.cancel`` only sets a cooperative flag, so the turn ends
    at the next checkpoint rather than the instant Stop is pressed. Without
    an acknowledgement the label went on saying "Working… press Stop to
    cancel" for the whole wait, which is what made a working button look
    broken."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        cancelled: list[bool] = []
        monkeypatch.setattr(window.bridge, "cancel", lambda: cancelled.append(True))
        window._on_turn_started()

        window.input_box.cancel_requested.emit()

        assert cancelled == [True], "the cancel still has to reach the bridge"
        assert window.input_box.is_stopping
        assert window.input_box.busy_status_text().startswith("Stopping")
        assert not window.stop_action.isEnabled()
    finally:
        window.close()


def test_stop_names_the_tool_call_it_is_waiting_on(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """An in-flight tool call is the one thing cancellation cannot cut
    short, so the label says which one rather than leaving the user to
    guess why Stop has not taken effect yet."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        monkeypatch.setattr(window.bridge, "cancel", lambda: None)
        window._on_turn_started()
        window._on_event_received(
            ToolCallStarted(call_id="c1", tool_name="pyirena_fit_unified", arguments={})
        )

        window.input_box.cancel_requested.emit()

        assert "waiting for pyirena_fit_unified" in window.input_box.busy_status_text()
    finally:
        window.close()


def test_stop_says_it_is_ending_a_running_script(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A script or command is ended at once, so the label does not say it
    is waiting for it."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        monkeypatch.setattr(window.bridge, "cancel", lambda: None)
        window._on_turn_started()
        window._on_event_received(
            ToolCallStarted(call_id="c1", tool_name="run_python_script", arguments={})
        )

        window.input_box.cancel_requested.emit()

        status = window.input_box.busy_status_text()
        assert "ending run_python_script" in status
        assert "waiting for" not in status
    finally:
        window.close()


def test_stop_after_the_tool_finished_does_not_name_a_stale_tool(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        monkeypatch.setattr(window.bridge, "cancel", lambda: None)
        window._on_turn_started()
        window._on_event_received(
            ToolCallStarted(call_id="c1", tool_name="pyirena_fit_unified", arguments={})
        )
        window._on_event_received(
            ToolCallFinished(call_id="c1", tool_name="pyirena_fit_unified", result="ok")
        )

        window.input_box.cancel_requested.emit()

        status = window.input_box.busy_status_text()
        assert "pyirena_fit_unified" not in status
        assert "finishing the current step" in status
    finally:
        window.close()


def test_a_new_turn_resets_the_stopping_state(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        monkeypatch.setattr(window.bridge, "cancel", lambda: None)
        window._on_turn_started()
        window._on_event_received(
            ToolCallStarted(call_id="c1", tool_name="slow_tool", arguments={})
        )
        window.input_box.cancel_requested.emit()
        window._on_turn_finished()

        window._on_turn_started()

        assert not window.input_box.is_stopping
        assert window.input_box.busy_status_text().startswith("Working")
        assert window.stop_action.isEnabled()
        # The tool from the cancelled turn must not leak into the next one.
        window.input_box.cancel_requested.emit()
        assert "slow_tool" not in window.input_box.busy_status_text()
    finally:
        window.close()


# --- the conversation's name, in the window ------------------------------
#
# Bug report: "unless user renames the chat, the chat name is start of the
# user question — rarely useful ... we need some kind of flexible chat
# title - which will be displayed during the chat already."


def _titling_settings() -> Settings:
    """``_settings_with_profile`` with auto-titling back on — see the
    comment there for why the window tests switch it off by default."""
    settings = _settings_with_profile()
    settings.app.auto_title_conversations = True
    return settings


def test_the_header_starts_on_the_placeholder_and_names_the_session(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert window.conversation_header.title_text() == PLACEHOLDER_TITLE
        # The subtitle says which provider the conversation is running on
        # even before it has a name of its own.
        assert "mock-profile" in window.conversation_header.subtitle_text()
    finally:
        window.close()


def test_the_header_picks_up_the_derived_title_after_the_first_turn(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """The recorder derives a placeholder from the opening message and
    emits no event for it, so the header has to refresh on turn end."""
    settings = _settings_with_profile()  # auto-titling off: the derived name only
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window.input_box.set_text("subtract the background from run_042")
        window.input_box._send_button.click()
        assert pump_until(
            qapp,
            lambda: (
                window.conversation_header.title_text() == "subtract the background from run_042"
            ),
        )
    finally:
        window.close()


def test_a_generated_title_reaches_the_header_the_sidebar_and_the_status_bar(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    window = _make_window(
        qapp,
        loop_thread,
        _titling_settings(),
        monkeypatch,
        [MockTurn(text="load the file first"), MockTurn(text="Unified fit of S12_0042.h5")],
        profile_name="mock-profile",
    )
    try:
        conv_id = window.bridge.session.recorder.conversation_id
        window.input_box.set_text("can you look at the file I just put in the target folder")
        window.input_box._send_button.click()

        assert pump_until(
            qapp,
            lambda: window.conversation_header.title_text() == "Unified fit of S12_0042.h5",
        )
        # Waited for separately: the background titling task stores the title
        # before it queues ConversationTitled, so the turn-end header refresh
        # can show the new name before the event that sets the status bar
        # has been delivered (seen on a slow Windows runner).
        assert pump_until(
            qapp,
            lambda: "Unified fit of S12_0042.h5" in window.statusBar().currentMessage(),
        )
        # The history column renamed itself live, without a manual refresh.
        assert conv_id in window.sidebar.listed_conversation_ids()
        row = window.sidebar._ids_by_row.index(conv_id)
        assert window.sidebar._list.item(row).data(TITLE_ROLE) == "Unified fit of S12_0042.h5"
    finally:
        window.close()


def test_renaming_from_the_header_locks_the_title_against_the_model(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """The repair for a name the model got wrong: it has to stick, both in
    the database and on the live session."""
    window = _make_window(
        qapp,
        loop_thread,
        _titling_settings(),
        monkeypatch,
        [MockTurn(text="hi"), MockTurn(text="A Name The Model Chose")],
        profile_name="mock-profile",
    )
    try:
        conv_id = window.bridge.session.recorder.conversation_id
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QInputDialog.getText",
            staticmethod(lambda *a, **kw: ("USAXS beamtime notes", True)),
        )
        window.conversation_header.rename_requested.emit()

        assert window.conversation_header.title_text() == "USAXS beamtime notes"
        store = ConversationStore()
        try:
            summary = store.get_conversation(conv_id)
            assert summary.title == "USAXS beamtime notes"
            assert summary.title_locked is True
        finally:
            store.close()
        # And the live recorder knows, so the next turn will not re-title.
        assert window.bridge.session.recorder.title_locked is True
    finally:
        window.close()


def test_a_cancelled_header_rename_changes_nothing(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        monkeypatch.setattr(
            "aida.ui.qt.main_window.QInputDialog.getText",
            staticmethod(lambda *a, **kw: ("ignored", False)),
        )
        window.conversation_header.rename_requested.emit()
        assert window.conversation_header.title_text() == PLACEHOLDER_TITLE
    finally:
        window.close()


def test_renaming_from_the_sidebar_also_updates_the_header(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Both rename entry points end at _on_rename_requested, so the one
    showing the name has to be refreshed from there rather than from
    whichever widget happened to start it."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        conv_id = window.bridge.session.recorder.conversation_id
        window._on_rename_requested(conv_id, "Renamed from the list")
        assert window.conversation_header.title_text() == "Renamed from the list"
    finally:
        window.close()


def test_startup_warnings_are_shown_in_the_chat_not_printed(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, capsys
):
    """A workspace naming a knowledge base that does not exist used to
    produce only a print() to a console a GUI user never sees (review P4)."""
    from aida.ui.qt.chat_panel import StartupNoticeBanner

    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "ws": WorkspaceConfig(name="ws", profile="mock-profile", knowledge_bases=["no-such-kb"])
        }
    )
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="ws"
    )
    try:
        banners = window.chat_panel.findChildren(StartupNoticeBanner)
        assert len(banners) == 1
        assert any("no-such-kb" in line for line in banners[0].lines)
        assert "startup warning" in window.statusBar().currentMessage()
        assert "no-such-kb" not in capsys.readouterr().out
    finally:
        window.close()


def test_scheduler_health_badge_appears_and_clears(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """A failing scheduler used to be a log line only (review P6)."""
    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window.scheduler_bridge.health_changed.emit("config.yaml line 3: YAML syntax error")
        assert pump_until(qapp, lambda: window._scheduler_health_button.isVisibleTo(window))
        assert "config.yaml line 3" in window._scheduler_health_button.toolTip()

        window.scheduler_bridge.health_changed.emit("")
        assert pump_until(qapp, lambda: not window._scheduler_health_button.isVisibleTo(window))
    finally:
        window.close()


def test_schedules_dialog_shows_the_scheduler_problem(qapp, aida_home: Path):
    from aida.config.settings import load_settings
    from aida.ui.qt.schedule_management_dialog import ScheduleManagementDialog

    class _Bridge(QObject):
        run_started = Signal(str)
        run_finished = Signal(str, bool, str, str)
        health_changed = Signal(str)
        health_error = "poll failed: database is locked"

    bridge = _Bridge()
    dialog = ScheduleManagementDialog(load_settings(), bridge)
    try:
        assert dialog._health_label.isVisibleTo(dialog)
        assert "database is locked" in dialog._health_label.text()
        bridge.health_changed.emit("")
        assert not dialog._health_label.isVisibleTo(dialog)
    finally:
        dialog.close()


# --- the session column's workspace copy -----------------------------------
#
# The Folders and Security panels edit the window's own copy of the active
# workspace; self.settings keeps the saved one. Every save writes only the
# fields its panel owns.


def _saved_workspace_window(qapp, loop_thread, monkeypatch, **workspace_fields):
    from aida.workspace.workspaces import save_workspace

    window = _workspace_window(qapp, loop_thread, monkeypatch, **workspace_fields)
    save_workspace(window.settings, get_workspace(window.settings, "use-ws"))
    return window


def _switch_to_relaxed(window, monkeypatch) -> None:
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Ok)
    _select_mode(window.security_panel._mode_combo, "relaxed")
    assert window.security_panel.has_unsaved_changes


def test_a_note_does_not_save_an_unsaved_safety_mode(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    try:
        _switch_to_relaxed(window, monkeypatch)
        window._on_notes_changed("just a note")
        saved = get_workspace(load_settings(), "use-ws")
        assert saved.notes == "just a note"
        assert saved.safety == "confirm"
        assert window.security_panel.has_unsaved_changes is True
        assert get_workspace(window.settings, "use-ws").safety == "confirm"
    finally:
        window.close()


def test_quick_tasks_and_skills_saves_leave_folder_edits_unsaved(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.ui.qt.quick_tasks_panel import QuickTaskData

    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    try:
        window._on_source_folders_changed(["/tmp/unsaved"])
        window._on_quick_tasks_changed([QuickTaskData(name="t", text="do it")])
        window._on_save_skills_to_workspace()
        saved = get_workspace(load_settings(), "use-ws")
        assert [t.name for t in saved.quick_tasks] == ["t"]
        assert saved.source_folders == []
        assert window.folder_display.has_unsaved_changes is True
    finally:
        window.close()


def test_new_chat_starts_from_the_saved_workspace(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Unsaved panel edits are this chat's only; New Chat used to keep the
    relaxed mode while clearing the unsaved marker."""
    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    try:
        _switch_to_relaxed(window, monkeypatch)
        window._restart_session(
            workspace_name="use-ws", profile_name=None, resume_conversation_id=None
        )
        assert pump_until(qapp, lambda: window.statusBar().currentMessage().startswith("Ready"))
        assert window.bridge.session.guard.mode == "confirm"
        assert window.security_panel.safety_mode == "confirm"
        assert window.security_panel.has_unsaved_changes is False
    finally:
        window.close()


def test_new_chat_question_warns_about_unsaved_panel_edits(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    try:
        asked: list[str] = []
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda _parent, _title, text, *a, **k: (
                asked.append(text) or QMessageBox.StandardButton.No
            ),
        )
        window._on_new_chat_requested()
        window._on_source_folders_changed(["/tmp/unsaved"])
        window._on_new_chat_requested()
        assert "will be discarded" not in asked[0]
        assert "will be discarded" in asked[1]
    finally:
        window.close()


def test_save_to_workspace_writes_the_panel_fields_only(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    import dataclasses

    from aida.config.settings import load_workspaces_config, save_workspaces_config

    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    try:
        # Another window changed the system prompt since this one loaded.
        on_disk = load_workspaces_config()
        on_disk.workspaces["use-ws"] = dataclasses.replace(
            on_disk.workspaces["use-ws"], system_prompt="from elsewhere"
        )
        save_workspaces_config(on_disk)

        window._on_source_folders_changed(["/tmp/kept"])
        window._on_save_folders_to_workspace()

        saved = get_workspace(load_settings(), "use-ws")
        assert saved.source_folders == ["/tmp/kept"]
        assert saved.system_prompt == "from elsewhere"
        assert window.folder_display.has_unsaved_changes is False
    finally:
        window.close()


def test_save_to_workspace_takes_an_interpreter_still_being_typed(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    try:
        window.security_panel._interpreter_edit.setText("/opt/py/bin/python")  # no editingFinished
        window.folder_display._save_button.click()
        assert get_workspace(load_settings(), "use-ws").python_interpreter == "/opt/py/bin/python"
    finally:
        window.close()


def test_always_allow_saves_only_the_pattern(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Other unsaved edits to the allowed commands stay unsaved, and stay
    in the panel."""
    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    try:
        window.security_panel.add_command("make test")  # unsaved
        window._always_allow_command("git log *")
        assert get_workspace(load_settings(), "use-ws").command_allowlist == ["git log *"]
        assert window.security_panel.command_allowlist == ["make test", "git log *"]
        assert window.security_panel.has_unsaved_changes is True
    finally:
        window.close()


def test_workspace_editor_changes_survive_the_next_note(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    import dataclasses

    from aida.ui.qt.workspace_management_dialog import WorkspaceManagementDialog
    from aida.workspace.workspaces import save_workspace

    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)

    def fake_exec(dialog):
        edited = dataclasses.replace(
            dialog._settings.workspaces.workspaces["use-ws"],
            system_prompt="NEW PROMPT",
            command_allowlist=["ls"],
        )
        save_workspace(dialog._settings, edited)
        return 1

    monkeypatch.setattr(WorkspaceManagementDialog, "exec", fake_exec)
    try:
        session = window.bridge.session
        window.open_workspace_management_dialog()
        assert window.security_panel.command_allowlist == ["ls"]
        assert pump_until(qapp, lambda: session.guard.command_allowlist.is_allowed("ls"))
        window._on_notes_changed("typed a note")
        saved = get_workspace(load_settings(), "use-ws")
        assert saved.system_prompt == "NEW PROMPT"
        assert saved.command_allowlist == ["ls"]
        assert saved.notes == "typed a note"
    finally:
        window.close()


def _editor_saving(**fields):
    """A WorkspaceManagementDialog.exec that saves ``fields`` into use-ws."""
    import dataclasses

    from aida.workspace.workspaces import save_workspace

    def fake_exec(dialog):
        if fields:
            edited = dataclasses.replace(dialog._settings.workspaces.workspaces["use-ws"], **fields)
            save_workspace(dialog._settings, edited)
        return 1

    return fake_exec


def _no_question(box):
    raise AssertionError(f"unexpected question: {box.text()}")


def test_workspace_editor_conflict_asks_which_changes_to_keep(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.ui.qt.workspace_management_dialog import WorkspaceManagementDialog

    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)

    def keep_mine(box):
        assert "target folder" in box.text()
        next(b for b in box.buttons() if b.text() == "Keep My Changes").click()
        return 0

    monkeypatch.setattr(
        WorkspaceManagementDialog, "exec", _editor_saving(target_folder="/tmp/editor")
    )
    monkeypatch.setattr(QMessageBox, "exec", keep_mine)
    try:
        window._on_target_folder_changed("/tmp/mine")
        window.open_workspace_management_dialog()
        assert window.folder_display.target_folder == "/tmp/mine"
        assert window.folder_display.has_unsaved_changes is True
        assert get_workspace(load_settings(), "use-ws").target_folder == "/tmp/editor"
    finally:
        window.close()


def test_closing_the_workspace_editor_unchanged_keeps_panel_edits_without_asking(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.ui.qt.workspace_management_dialog import WorkspaceManagementDialog

    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    monkeypatch.setattr(WorkspaceManagementDialog, "exec", _editor_saving())
    monkeypatch.setattr(QMessageBox, "exec", _no_question)
    try:
        window._on_source_folders_changed(["/tmp/mine"])
        window.open_workspace_management_dialog()
        assert window.folder_display.source_folders == ["/tmp/mine"]
        assert window.folder_display.has_unsaved_changes is True
    finally:
        window.close()


def test_workspace_editor_and_panel_edits_to_different_fields_are_both_kept(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.ui.qt.workspace_management_dialog import WorkspaceManagementDialog

    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    monkeypatch.setattr(
        WorkspaceManagementDialog,
        "exec",
        _editor_saving(python_interpreter="/opt/editor/bin/python", source_folders=["/tmp/ed"]),
    )
    monkeypatch.setattr(QMessageBox, "exec", _no_question)
    try:
        window._on_source_folders_changed(["/tmp/mine"])
        window.open_workspace_management_dialog()
        # Both sides' additions to the folder list are kept.
        assert window.folder_display.source_folders == ["/tmp/ed", "/tmp/mine"]
        assert window.security_panel.python_interpreter == "/opt/editor/bin/python"
        assert window.folder_display.has_unsaved_changes is True
    finally:
        window.close()


def test_save_to_workspace_keeps_permissions_revoked_in_another_window(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Saving a folder change from a window loaded with relaxed mode and
    scripts on used to write those back over a later save that turned
    them off."""
    import dataclasses

    from aida.config.settings import load_workspaces_config, save_workspaces_config

    window = _saved_workspace_window(
        qapp, loop_thread, monkeypatch, safety="relaxed", scripting_enabled=True
    )
    monkeypatch.setattr(QMessageBox, "exec", _no_question)
    try:
        session = window.bridge.session
        on_disk = load_workspaces_config()
        on_disk.workspaces["use-ws"] = dataclasses.replace(
            on_disk.workspaces["use-ws"], safety="confirm", scripting_enabled=False
        )
        save_workspaces_config(on_disk)

        window._on_target_folder_changed("/tmp/new-target")
        window._on_save_folders_to_workspace()
        assert "took in changes saved elsewhere" in window.statusBar().currentMessage()

        saved = get_workspace(load_settings(), "use-ws")
        assert (saved.safety, saved.scripting_enabled) == ("confirm", False)
        assert saved.target_folder == "/tmp/new-target"
        # This window now shows, and its chat runs with, what is saved.
        assert window.security_panel.safety_mode == "confirm"
        assert pump_until(qapp, lambda: session.guard.mode == "confirm")
        assert window.folder_display.has_unsaved_changes is False
        assert "Save to Workspace" not in window.statusBar().currentMessage()
    finally:
        window.close()


def test_save_to_workspace_merges_allowed_commands_removed_and_added_elsewhere(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    import dataclasses

    from aida.config.settings import load_workspaces_config, save_workspaces_config

    window = _saved_workspace_window(
        qapp, loop_thread, monkeypatch, command_allowlist=["ls", "rm *"]
    )
    monkeypatch.setattr(QMessageBox, "exec", _no_question)
    try:
        on_disk = load_workspaces_config()
        on_disk.workspaces["use-ws"] = dataclasses.replace(
            on_disk.workspaces["use-ws"],
            command_allowlist=["ls"],  # "rm *" removed elsewhere
        )
        save_workspaces_config(on_disk)

        window.security_panel.add_command("make")
        window._on_save_folders_to_workspace()
        assert get_workspace(load_settings(), "use-ws").command_allowlist == ["ls", "make"]
        assert window.security_panel.command_allowlist == ["ls", "make"]
    finally:
        window.close()


@pytest.mark.parametrize("answer", ["Keep the Saved", "Cancel"])
def test_save_to_workspace_asks_about_a_setting_changed_in_both_places(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, answer
):
    import dataclasses

    from aida.config.settings import load_workspaces_config, save_workspaces_config

    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    asked: list[str] = []

    def choose(box):
        asked.append(box.text())
        next(b for b in box.buttons() if b.text() == answer).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", choose)
    try:
        on_disk = load_workspaces_config()
        on_disk.workspaces["use-ws"] = dataclasses.replace(
            on_disk.workspaces["use-ws"], python_interpreter="/opt/theirs/bin/python"
        )
        save_workspaces_config(on_disk)

        window.security_panel._interpreter_edit.setText("/opt/mine/bin/python")
        window._on_target_folder_changed("/tmp/new-target")
        window._on_save_folders_to_workspace()

        assert len(asked) == 1 and "Python interpreter" in asked[0]
        saved = get_workspace(load_settings(), "use-ws")
        assert saved.python_interpreter == "/opt/theirs/bin/python"
        if answer == "Cancel":
            assert saved.target_folder == "/tmp"
            assert window.folder_display.has_unsaved_changes is True
        else:
            assert saved.target_folder == "/tmp/new-target"
            assert window.security_panel.python_interpreter == "/opt/theirs/bin/python"
            assert window.folder_display.has_unsaved_changes is False
    finally:
        window.close()


def test_settings_allowed_commands_reach_the_running_chat(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.ui.qt.settings_dialog import SettingsDialog

    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)

    def fake_exec(dialog):
        dialog._command_allowlist_edit.setPlainText("pwd")
        return 1

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    try:
        session = window.bridge.session
        window.open_settings_dialog()
        assert pump_until(qapp, lambda: session.guard.command_allowlist.is_allowed("pwd"))
        assert "pwd" in window.security_panel._global_label.text()
    finally:
        window.close()


def test_settings_cleans_a_pasted_folder(qapp, aida_home: Path) -> None:
    from aida.config.settings import AppConfig
    from aida.ui.qt.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppConfig(), {})
    dialog._allowed_folders_edit.add_paths(["'/tmp/my dir'", "/tmp/my dir"])
    assert dialog.allowed_folders() == ["/tmp/my dir"]


# --- knowledge base builds across a new chat --------------------------------


def _window_with_kb(qapp, loop_thread, monkeypatch):
    from aida.config.settings import EmbeddingProfile, KnowledgeBaseConfig

    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    window.settings.providers.embedding_profiles["emb"] = EmbeddingProfile(name="emb")
    window.settings.knowledge.knowledge_bases["notes"] = KnowledgeBaseConfig(
        name="notes", source_folders=["/tmp"], embedding_profile="emb"
    )
    window.workspace_draft.draft.knowledge_bases = ["notes"]
    window._refresh_knowledge_panel()
    return window


def test_a_panel_build_still_reports_after_new_chat(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """The Update and Rebuild buttons stayed disabled until AIDA restarted."""
    import asyncio

    import aida.ui.qt.bridge as bridge_module
    from aida.knowledge.rag.ingest import IngestResult

    async def slow_update(*_args, **_kwargs):
        await asyncio.sleep(0.5)
        return IngestResult()

    monkeypatch.setattr(bridge_module, "ingest_update", slow_update)
    window = _window_with_kb(qapp, loop_thread, monkeypatch)
    try:
        window.knowledge_panel.update_requested.emit("notes")
        assert window.knowledge_panel.is_busy
        window._restart_session(
            workspace_name="use-ws", profile_name=None, resume_conversation_id=None
        )
        assert pump_until(qapp, lambda: not window.knowledge_panel.is_busy, timeout=5)
        assert window._kb_build_bridge is None
    finally:
        window.close()


def test_an_index_that_cannot_be_opened_ends_the_build(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    import aida.ui.qt.bridge as bridge_module

    def broken_connect(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(bridge_module.kb_index, "connect", broken_connect)
    window = _window_with_kb(qapp, loop_thread, monkeypatch)
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a[2]))
    try:
        window.knowledge_panel.update_requested.emit("notes")
        assert pump_until(qapp, lambda: not window.knowledge_panel.is_busy, timeout=3)
        assert any("disk full" in text for text in warnings)
    finally:
        window.close()


# --- MCP servers while a chat starts ----------------------------------------


def _slow_mcp_settings() -> Settings:
    settings = _settings_with_profile()
    settings.mcp.servers["slow"] = McpServerConfig(
        name="slow",
        command=sys.executable,
        args=["-c", "import time; time.sleep(60)"],
        groups=["g"],
    )
    settings.mcp.servers["other"] = McpServerConfig(
        name="other", command=sys.executable, args=[str(MOCK_SERVER_PATH)]
    )
    settings.workspaces.workspaces["w"] = WorkspaceConfig(name="w", mcp_group="g")
    return settings


def _short_mcp_startup_timeout(monkeypatch, seconds: float) -> None:
    import aida.mcp.server as server_module

    original = server_module.McpServerHandle.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.startup_timeout_seconds = seconds

    monkeypatch.setattr(server_module.McpServerHandle, "__init__", init)


def test_a_server_ticked_while_the_chat_starts_joins_that_chat(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Its start waits for the chat; a manager built before the chat's own
    was replaced by it, leaving the server running with no tools in the chat."""
    monkeypatch.setattr("aida.core.session.build_provider", lambda p: MockProvider([]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)  # "slow" times out
    _short_mcp_startup_timeout(monkeypatch, 3)
    window = MainWindow(
        _slow_mcp_settings(),
        loop_thread,
        start_kwargs={"profile_name": "mock-profile", "workspace_name": "w"},
    )
    try:
        assert pump_until(qapp, lambda: "slow" in window.mcp_panel.starting_servers, timeout=5)
        window.mcp_panel._checkboxes["other"].click()
        assert "other" in window.mcp_panel.starting_servers
        assert pump_until(
            qapp,
            lambda: (
                window.bridge.mcp_manager is not None
                and "other" in window.bridge.mcp_manager.running_server_names
            ),
            timeout=15,
        )
        assert pump_until(
            qapp, lambda: any(name.startswith("other__") for name in window.bridge.session.tools)
        )
        assert pump_until(qapp, lambda: "other" in window.mcp_panel.enabled_servers())
    finally:
        window.close()


def test_a_failed_start_clears_the_starting_servers(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _slow_mcp_settings()
    settings.workspaces.workspaces["bad"] = WorkspaceConfig(name="bad", profile="nope")
    monkeypatch.setattr("aida.core.session.build_provider", lambda p: MockProvider([]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)
    _short_mcp_startup_timeout(monkeypatch, 3)
    window = MainWindow(
        settings, loop_thread, start_kwargs={"profile_name": "mock-profile", "workspace_name": "w"}
    )
    try:
        assert pump_until(qapp, lambda: "slow" in window.mcp_panel.starting_servers, timeout=5)
        window._restart_session(
            workspace_name="bad", profile_name=None, resume_conversation_id=None
        )
        assert pump_until(
            qapp, lambda: window.statusBar().currentMessage() == "Startup failed", timeout=8
        )
        assert window.mcp_panel.starting_servers == []
    finally:
        window.close()


def test_stopping_a_dotted_server_drops_its_tools(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.mcp.manager import namespaced_tool_name

    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    try:
        tools = window.bridge.session.tools
        key = namespaced_tool_name("paper.search", "find")
        tools[key] = None
        window.bridge._drop_server_tools_from_session("paper.search")
        assert key not in tools
    finally:
        window.close()


def test_cancel_stops_a_panel_build_and_says_how_far_it_got(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    import asyncio

    import aida.ui.qt.bridge as bridge_module
    from aida.knowledge.rag.ingest import IngestResult

    async def slow_update(*_args, on_progress=None, **_kwargs):
        on_progress(0, 4)
        on_progress(1, 4)
        await asyncio.sleep(5)
        return IngestResult()

    monkeypatch.setattr(bridge_module, "ingest_update", slow_update)
    window = _window_with_kb(qapp, loop_thread, monkeypatch)
    try:
        window.knowledge_panel.update_requested.emit("notes")
        assert pump_until(
            qapp, lambda: "1 of 4 files" in window.knowledge_panel._status_label.text()
        )
        window.knowledge_panel._cancel_button.click()
        assert pump_until(qapp, lambda: not window.knowledge_panel.is_busy, timeout=3)
        assert "cancelled after 1 of 4 files" in window.knowledge_panel._status_label.text()
    finally:
        window.close()


def test_relaxed_badge_follows_the_safety_mode(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    window = _saved_workspace_window(qapp, loop_thread, monkeypatch)
    try:
        assert window._relaxed_badge.isHidden()
        _switch_to_relaxed(window, monkeypatch)
        assert not window._relaxed_badge.isHidden()
        assert "Work without asking" in window._relaxed_badge.text()
        window._sections["Security"].set_collapsed(True)
        window._relaxed_badge.click()
        assert not window._sections["Security"].is_collapsed
        _select_mode(window.security_panel._mode_combo, "confirm")
        assert window._relaxed_badge.isHidden()
    finally:
        window.close()


def test_mcp_show_log_opens_the_dialog_on_that_server(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.ui.qt.mcp_management_dialog import McpManagementDialog

    settings = _settings_with_profile()
    for name in ("alpha", "beta"):
        settings.mcp.servers[name] = McpServerConfig(name=name, command="unused")
    save_settings(settings)  # the dialog starts from the saved mcp.json
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    shown: list[tuple[str, str]] = []

    def fake_exec(dialog):
        shown.append((dialog._selected_name(), dialog._tabs.tabText(dialog._tabs.currentIndex())))
        return 0

    monkeypatch.setattr(McpManagementDialog, "exec", fake_exec)
    try:
        window.mcp_panel.server_details_requested.emit("beta", "Log")
        assert shown == [("beta", "Log")]
    finally:
        window.close()


def test_an_mcp_group_set_from_the_groups_dialog_reaches_the_open_workspace(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """Use in Workspace… saves the group; the window then takes it in, the
    way it takes in an edit from the workspace editor."""
    from aida.config.settings import update_workspace_config
    from aida.ui.qt.mcp_management_dialog import McpManagementDialog

    settings = _settings_with_profile()
    settings.mcp.servers["bait"] = McpServerConfig(name="bait", command="unused", groups=["ops"])
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-ws": WorkspaceConfig(name="use-ws", profile="mock-profile", mcp_group="none")
        }
    )
    save_settings(settings)
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="use-ws"
    )

    def fake_exec(dialog):
        dialog._settings.workspaces = update_workspace_config("use-ws", {"mcp_group": "ops"})
        dialog.workspaces_changed = True
        return 0

    monkeypatch.setattr(McpManagementDialog, "exec", fake_exec)
    try:
        assert pump_until(qapp, lambda: window.workspace_draft.draft is not None)
        window.open_mcp_management_dialog()
        assert window.workspace_draft.draft.mcp_group == "ops"
        assert window.settings.workspaces.workspaces["use-ws"].mcp_group == "ops"
    finally:
        window.close()


# --- config changes saved by another AIDA window (L1) -------------------------


def _window_on_workspace(qapp, loop_thread, monkeypatch, **fields):
    settings = _settings_with_profile()
    settings.workspaces = WorkspacesConfig(
        workspaces={
            "use-ws": WorkspaceConfig(
                name="use-ws", profile="mock-profile", mcp_group="none", **fields
            )
        }
    )
    save_settings(settings)
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], workspace_name="use-ws"
    )
    assert pump_until(qapp, lambda: window.workspace_draft.draft is not None)
    return window


def test_notes_saved_in_another_window_show_up_here(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.settings import update_workspace_config

    window = _window_on_workspace(qapp, loop_thread, monkeypatch, notes="old")
    try:
        update_workspace_config("use-ws", {"notes": "written in the other window"})
        window._poll_config_files()
        assert window.notes_panel.notes() == "written in the other window"
        assert "another AIDA window" in window.statusBar().currentMessage()
    finally:
        window.close()


def test_nothing_is_taken_in_while_a_dialog_is_open(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.settings import update_workspace_config
    from aida.ui.qt._qt import QWidget

    window = _window_on_workspace(qapp, loop_thread, monkeypatch, notes="old")
    try:
        update_workspace_config("use-ws", {"notes": "new"})
        dialog = QWidget()
        monkeypatch.setattr(QApplication, "activeModalWidget", staticmethod(lambda: dialog))
        window._poll_config_files()
        assert window.notes_panel.notes() == "old"
        monkeypatch.setattr(QApplication, "activeModalWidget", staticmethod(lambda: None))
        window._poll_config_files()
        assert window.notes_panel.notes() == "new"
    finally:
        window.close()


def test_quick_tasks_added_in_two_windows_are_both_kept(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """R11: the last save used to win. Each window's addition survives."""
    from aida.config.settings import QuickTask, update_workspace_config
    from aida.ui.qt.quick_tasks_panel import QuickTaskData

    window = _window_on_workspace(
        qapp, loop_thread, monkeypatch, quick_tasks=[QuickTask(name="A", text="a")]
    )
    try:
        update_workspace_config(
            "use-ws",
            {"quick_tasks": [QuickTask(name="A", text="a"), QuickTask(name="B", text="b")]},
        )
        # This window has not polled yet: it adds C to the list it loaded.
        window._on_quick_tasks_changed([QuickTaskData("A", "a"), QuickTaskData("C", "c")])
        saved = [t.name for t in get_workspace(load_settings(), "use-ws").quick_tasks]
        assert saved == ["A", "B", "C"]
        assert [t.name for t in window.workspace_draft.draft.quick_tasks] == ["A", "B", "C"]
    finally:
        window.close()


def test_notes_changed_in_both_windows_ask_which_to_keep(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.settings import update_workspace_config

    window = _window_on_workspace(qapp, loop_thread, monkeypatch, notes="start")
    clicks = iter(["Keep Mine", "Use the Other Window's"])
    asked = []

    def _fake_exec(box):
        asked.append(box.text())
        label = next(clicks)
        next(b for b in box.buttons() if b.text() == label).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", _fake_exec)
    try:
        update_workspace_config("use-ws", {"notes": "theirs 1"})
        window.notes_panel.notes_changed.emit("mine 1")
        assert "also changed in another AIDA window" in asked[0]
        assert get_workspace(load_settings(), "use-ws").notes == "mine 1"

        update_workspace_config("use-ws", {"notes": "theirs 2"})
        window.notes_panel.notes_changed.emit("mine 2")
        assert get_workspace(load_settings(), "use-ws").notes == "theirs 2"
        assert window.notes_panel.notes() == "theirs 2"
    finally:
        window.close()


def test_a_change_to_another_field_does_not_disturb_notes_being_typed(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.settings import update_workspace_config

    window = _window_on_workspace(qapp, loop_thread, monkeypatch, notes="draft")
    try:
        window.notes_panel._edit.setPlainText("draft, still typing")  # pending save
        update_workspace_config("use-ws", {"python_interpreter": "/opt/py"})
        window._poll_config_files()
        assert window.notes_panel.notes() == "draft, still typing"
        saved = get_workspace(load_settings(), "use-ws")
        assert saved.notes == "draft, still typing"  # flushed, not overwritten
        assert saved.python_interpreter == "/opt/py"
    finally:
        window.close()


def test_global_allowed_commands_saved_elsewhere_reach_this_window(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.settings import update_app_config

    window = _window_on_workspace(qapp, loop_thread, monkeypatch)
    pushed = []
    monkeypatch.setattr(window.bridge, "update_global_command_allowlist", pushed.append)
    try:
        update_app_config({"command_allowlist": ["git status"]})
        window._poll_config_files()
        assert window.settings.app.command_allowlist == ["git status"]
        assert pushed == [["git status"]]
    finally:
        window.close()


def test_the_running_chat_follows_a_rename_of_its_profile(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.store import store_for
    from aida.core.renames import rename_profile
    from aida.ui.qt.profiles_dialog import ProfilesDialog

    settings = _settings_with_profile()
    save_settings(settings)
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )

    def fake_exec(dialog):
        rename_profile(store_for(dialog._settings), "mock-profile", "mock-renamed")
        dialog.renamed_profiles["mock-profile"] = "mock-renamed"
        return 0

    monkeypatch.setattr(ProfilesDialog, "exec", fake_exec)
    try:
        assert pump_until(qapp, lambda: window.bridge.session is not None)
        window.open_profiles_dialog()
        assert window.bridge.session.profile_name == "mock-renamed"
        assert "mock-renamed" in window.settings.providers.profiles
    finally:
        window.close()


def test_an_imported_setup_is_taken_in_and_the_window_keeps_its_own_state(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.config.settings import (
        ProviderProfile,
        load_app_config,
        load_providers_config,
        save_app_config,
        save_providers_config,
    )
    from aida.ui.qt.portability_dialog import BundleReportDialog

    settings = _settings_with_profile()
    settings.app.active_user = "Jan"
    save_settings(settings)
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )

    def fake_import(_parent):
        providers = load_providers_config()
        providers.profiles["imported"] = ProviderProfile(name="imported", model="m")
        save_providers_config(providers)
        app = load_app_config()
        app.active_user = "someone-else"
        save_app_config(app)
        return "imported 1 profile"

    reports = []
    monkeypatch.setattr("aida.ui.qt.main_window.import_setup", fake_import)
    monkeypatch.setattr(BundleReportDialog, "exec", lambda self: reports.append(True))
    try:
        window._on_import_setup()
        assert "imported" in window.settings.providers.profiles
        assert window.settings.app.active_user == "Jan"
        assert reports == [True]
    finally:
        window.close()


# --- MCP calls detached on Stop -----------------------------------------------


def test_stop_says_it_leaves_a_detachable_mcp_call_running(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.core.tools import STOP_DETACH, NativeTool, ToolResult
    from aida.providers.base import ToolSchema

    settings = _settings_with_profile()
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        assert pump_until(qapp, lambda: window.bridge.session is not None)

        async def _noop(_args):
            return ToolResult(content="")

        window.bridge.session.tools["papers__search"] = NativeTool(
            schema=ToolSchema(name="papers__search", description="", parameters={}),
            func=_noop,
            stop_policy=STOP_DETACH,
        )
        monkeypatch.setattr(window.bridge, "cancel", lambda: None)
        window._on_turn_started()
        window._on_event_received(
            ToolCallStarted(call_id="c1", tool_name="papers__search", arguments={})
        )
        window.input_box.cancel_requested.emit()
        assert "leaving papers__search running in the background" in (
            window.input_box.busy_status_text()
        )
    finally:
        window.close()


def test_a_detached_call_marks_its_server_busy_until_it_ends(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = _settings_with_profile()
    settings.mcp.servers["papers"] = McpServerConfig(name="papers", command="unused")
    save_settings(settings)
    window = _make_window(
        qapp, loop_thread, settings, monkeypatch, [MockTurn(text="hi")], profile_name="mock-profile"
    )
    try:
        window._on_detached_call_started("papers__search")
        assert "papers" in window.mcp_panel._busy_label.text()
        assert not window.mcp_panel._busy_label.isHidden()
        assert "running in the background" in window.statusBar().currentMessage()

        window._on_detached_call_finished("papers__search", True, "12 papers found")
        assert window.mcp_panel._busy_label.isHidden()
        assert window.statusBar().currentMessage() == (
            "papers__search finished after Stop: 12 papers found"
        )
        window._on_detached_call_started("papers__search")
        window._on_detached_call_finished("papers__search", False, "connection lost")
        assert "failed after Stop: connection lost" in window.statusBar().currentMessage()
    finally:
        window.close()
