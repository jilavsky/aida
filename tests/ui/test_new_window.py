"""Tests for File ▸ New Window: the spawn command builder (Qt-free part),
the placement in window_state.apply_new_window_geometry, and how a
--new-window MainWindow differs from a primary one."""

from __future__ import annotations

import os
import sys
from collections import Counter

from aida.config.settings import ProviderProfile, load_settings
from aida.providers.mock import MockProvider
from aida.ui.qt._qt import QAction, QKeySequence, QMainWindow
from aida.ui.qt.main_window import MainWindow
from aida.ui.qt.new_window import NEW_WINDOW_FLAG, find_app_bundle, new_window_command
from aida.ui.qt.window_state import (
    NEW_WINDOW_FRACTION,
    NEW_WINDOW_MIN_SIZE,
    apply_new_window_geometry,
)
from tests.ui._qt_test_utils import pump_until

# --- new_window_command / find_app_bundle ---------------------------------


def test_find_app_bundle_walks_up_to_an_aida_bundle():
    # find_app_bundle is pure path logic and runs on every platform (only
    # new_window_command restricts its use to macOS), so the expected value
    # gets the same os.path.abspath normalisation: on Windows that adds the
    # current drive and backslashes.
    fake = "/Applications/Aida.app/Contents/MacOS/aida"
    assert find_app_bundle(fake) == os.path.abspath("/Applications/Aida.app")


def test_find_app_bundle_ignores_a_python_bundle():
    # conda's pythonw and framework Pythons run from inside a python.app;
    # `open -n` on that would start a bare interpreter, not AIDA.
    fake = "/opt/miniconda3/envs/aida/python.app/Contents/MacOS/python"
    assert find_app_bundle(fake) is None


def test_find_app_bundle_returns_none_outside_a_bundle():
    assert find_app_bundle("/usr/lib/python3.11/site-packages/aida") is None


def test_new_window_command_on_macos_inside_bundle(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(
        "aida.ui.qt.new_window.find_app_bundle", lambda *a, **k: "/Applications/Aida.app"
    )
    command = new_window_command()
    assert command == ["open", "-n", "-a", "/Applications/Aida.app", "--args", NEW_WINDOW_FLAG]


def test_new_window_command_outside_bundle_reexecs_current_interpreter(monkeypatch):
    # A macOS venv/conda env and Windows/Linux all land here: the same
    # interpreter and environment this process already runs in.
    monkeypatch.setattr("aida.ui.qt.new_window.find_app_bundle", lambda *a, **k: None)
    command = new_window_command()
    assert command[0] == sys.executable
    # -P: the current folder is not put on the import path.
    assert command[1:3] == ["-P", "-c"]
    assert "main_gui" in command[3]
    assert command[-1] == NEW_WINDOW_FLAG


def test_spawn_new_window_reports_failure_without_raising(monkeypatch):
    import aida.ui.qt.new_window as nw

    def boom(command, **kwargs):
        raise OSError("nope")

    monkeypatch.setattr(nw.subprocess, "Popen", boom)
    assert "nope" in nw.spawn_new_window()


# --- apply_new_window_geometry ---------------------------------------------


def test_new_window_geometry_is_a_fraction_of_the_screen(qapp):
    window = QMainWindow()
    apply_new_window_geometry(window)
    available = qapp.primaryScreen().availableGeometry()
    assert window.width() == max(
        NEW_WINDOW_MIN_SIZE.width(), int(available.width() * NEW_WINDOW_FRACTION)
    )
    assert window.height() == max(
        NEW_WINDOW_MIN_SIZE.height(), int(available.height() * NEW_WINDOW_FRACTION)
    )


# --- MainWindow ------------------------------------------------------------


def _make_window(qapp, loop_thread, monkeypatch, *, is_new_window: bool) -> MainWindow:
    settings = load_settings()
    settings.providers.profiles["mock-profile"] = ProviderProfile(
        name="mock-profile", kind="openai_compat", model="mock-model"
    )
    settings.app.auto_title_conversations = False
    monkeypatch.setattr("aida.core.session.build_provider", lambda profile: MockProvider([]))
    window = MainWindow(
        settings,
        loop_thread,
        start_kwargs={"profile_name": "mock-profile"},
        is_new_window=is_new_window,
    )
    assert pump_until(qapp, lambda: window.statusBar().currentMessage().startswith("Ready"))
    return window


def test_no_two_window_actions_share_a_shortcut(
    qapp, loop_thread, aida_home, records_home, monkeypatch
):
    # Two actions on one key make Qt report an ambiguous shortcut and fire
    # neither (New Window first shipped on New Chat's Ctrl+N).
    window = _make_window(qapp, loop_thread, monkeypatch, is_new_window=False)
    try:
        keys = Counter(
            action.shortcut().toString(QKeySequence.SequenceFormat.PortableText)
            for action in window.findChildren(QAction)
            if not action.shortcut().isEmpty()
        )
        assert [key for key, count in keys.items() if count > 1] == []
        assert "Ctrl+Shift+N" in keys
    finally:
        window.close()


def test_closing_a_new_window_does_not_save_app_config(
    qapp, loop_thread, aida_home, records_home, monkeypatch
):
    saved = []
    monkeypatch.setattr(
        "aida.config.store.ConfigStore.update_app", lambda *a, **k: saved.append((a, k))
    )
    # Only saves made by closeEvent count: session start legitimately saves
    # the last workspace/profile in both kinds of window.
    window = _make_window(qapp, loop_thread, monkeypatch, is_new_window=True)
    saved.clear()
    window.close()
    assert saved == []

    primary = _make_window(qapp, loop_thread, monkeypatch, is_new_window=False)
    saved.clear()
    primary.close()
    assert saved != []


def test_dragging_a_column_in_a_new_window_does_not_save_widths(
    qapp, loop_thread, aida_home, records_home, monkeypatch
):
    """The saved column widths belong to the primary window, like its
    geometry; a New Window keeps its own for as long as it is open."""
    saved = []
    monkeypatch.setattr(
        "aida.config.store.ConfigStore.update_app", lambda *a, **k: saved.append((a, k))
    )
    for is_new_window in (True, False):
        window = _make_window(qapp, loop_thread, monkeypatch, is_new_window=is_new_window)
        try:
            saved.clear()
            sizes = window._splitter.sizes()
            window._splitter.setSizes([sizes[0] + 40, sizes[1], max(sizes[2] - 40, 1)])
            window._save_splitter_sizes()  # what the drag's debounce timer calls
            # a[0] is the store; a[1] the changed fields.
            wrote_widths = any("splitter_sizes" in (a[1] if len(a) > 1 else {}) for a, _k in saved)
            assert wrote_widths is not is_new_window
        finally:
            window.close()
