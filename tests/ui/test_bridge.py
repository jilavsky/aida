"""Tests for aida.ui.qt.bridge.ChatBridge — the async-generator-to-Qt-signal
adapter every widget builds on. Uses a real background asyncio loop thread
(AsyncLoopThread) and a real MockProvider, same as the CLI's own tests —
only the "is this delivered as a Qt signal on the right thread" part is
new here.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from aida.config.settings import ProviderProfile, load_settings
from aida.core.confirmation import ConfirmAnswer
from aida.providers.mock import MockProvider, MockToolCall, MockTurn
from aida.ui.qt.bridge import ChatBridge
from aida.workspace.safety import ConfirmationRequest
from tests.ui._qt_test_utils import pump_until


def _settings_with_profile(name: str = "mock-profile") -> object:
    settings = load_settings()
    settings.providers.profiles[name] = ProviderProfile(
        name=name, kind="openai_compat", model="mock-model"
    )
    return settings


def test_is_busy_reads_false_for_a_future_that_finished_before_being_assigned(qapp, loop_thread):
    """Regression for a theoretical race (planning/completed/improvement_plan_2026-09.md
    §3): ``send()`` assigns ``self._turn_future`` on the Qt thread *after*
    ``run_coroutine_threadsafe`` returns, while ``_drain``'s ``finally``
    clears it back to ``None`` on the loop thread. If ``_drain`` finishes
    before that assignment lands (only realistic when ``session.send``
    raises synchronously on its very first ``__anext__``, e.g. Send
    pressed during a manual compaction), ``is_busy`` must not read the
    just-assigned, already-finished future as "busy forever" — it has to
    check ``.done()``, not just "is something assigned"."""
    import concurrent.futures

    bridge = ChatBridge(loop_thread)
    future: concurrent.futures.Future = concurrent.futures.Future()
    future.set_result(None)
    bridge._turn_future = future

    assert bridge.is_busy is False


def test_is_busy_reads_true_for_a_future_still_running(qapp, loop_thread):
    import concurrent.futures

    bridge = ChatBridge(loop_thread)
    bridge._turn_future = concurrent.futures.Future()  # never resolved

    assert bridge.is_busy is True


def test_start_success_fires_session_ready(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    monkeypatch.setattr(
        "aida.core.session.build_provider", lambda profile: MockProvider([MockTurn(text="hi")])
    )
    settings = _settings_with_profile()

    bridge = ChatBridge(loop_thread)
    ready = []
    bridge.session_ready.connect(lambda: ready.append(True))
    failed = []
    bridge.startup_failed.connect(failed.append)

    bridge.start(settings, profile_name="mock-profile")
    assert pump_until(qapp, lambda: ready or failed), "session_ready/startup_failed never fired"
    assert ready and not failed
    assert bridge.session is not None

    bridge.shutdown()


def test_start_unknown_profile_fires_startup_failed(
    qapp, loop_thread, aida_home: Path, records_home: Path
):
    settings = load_settings()  # no profiles configured

    bridge = ChatBridge(loop_thread)
    failed = []
    bridge.startup_failed.connect(failed.append)

    bridge.start(settings, profile_name="does-not-exist")
    assert pump_until(qapp, lambda: failed), "startup_failed never fired"
    assert "does-not-exist" in failed[0]
    assert bridge.session is None


def test_start_unexpected_error_fires_startup_failed(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """An exception outside the known startup errors must reach the window
    as ``startup_failed``, not stay in the future with the window waiting."""

    async def broken_start_session(*_args, **_kwargs):
        raise OSError(63, "File name too long")

    monkeypatch.setattr("aida.ui.qt.bridge.start_session", broken_start_session)
    settings = _settings_with_profile()

    bridge = ChatBridge(loop_thread)
    failed = []
    bridge.startup_failed.connect(failed.append)

    bridge.start(settings, profile_name="mock-profile")
    assert pump_until(qapp, lambda: failed), "startup_failed never fired"
    assert "File name too long" in failed[0]
    assert bridge.session is None

    bridge.shutdown()


def test_send_emits_events_in_order_and_turn_finished(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    monkeypatch.setattr(
        "aida.core.session.build_provider",
        lambda profile: MockProvider([MockTurn(text="hello there")]),
    )
    settings = _settings_with_profile()

    bridge = ChatBridge(loop_thread)
    ready = []
    bridge.session_ready.connect(lambda: ready.append(True))
    bridge.start(settings, profile_name="mock-profile")
    assert pump_until(qapp, lambda: ready)

    events = []
    finished = []
    bridge.event_received.connect(events.append)
    bridge.turn_finished.connect(lambda: finished.append(True))

    bridge.send("hello")
    assert pump_until(qapp, lambda: finished), "turn_finished never fired"

    event_types = [type(e).__name__ for e in events]
    assert event_types == ["TextStarted", "TextDelta", "TextFinished", "MessageFinished"]
    assert events[1].text == "hello there"

    bridge.shutdown()


def test_send_before_session_ready_is_a_safe_noop(
    qapp, loop_thread, aida_home: Path, records_home: Path
):
    bridge = ChatBridge(loop_thread)
    bridge.send("too early")  # must not raise, must not hang
    qapp.processEvents()


def test_startup_failure_leaves_session_none_and_send_is_a_noop(
    qapp, loop_thread, aida_home: Path, records_home: Path
):
    settings = load_settings()
    bridge = ChatBridge(loop_thread)
    failed = []
    bridge.startup_failed.connect(failed.append)
    bridge.start(settings, profile_name="nope")
    assert pump_until(qapp, lambda: failed)

    events = []
    bridge.event_received.connect(events.append)
    bridge.send("hello")
    qapp.processEvents()
    assert events == []


def test_switch_profile_success(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    settings = load_settings()
    settings.providers.profiles["a"] = ProviderProfile(
        name="a", kind="openai_compat", model="model-a"
    )
    settings.providers.profiles["b"] = ProviderProfile(
        name="b", kind="openai_compat", model="model-b"
    )
    providers = {
        "a": MockProvider([MockTurn(text="from a")]),
        "b": MockProvider([MockTurn(text="from b")]),
    }
    monkeypatch.setattr("aida.core.session.build_provider", lambda profile: providers[profile.name])

    bridge = ChatBridge(loop_thread)
    ready = []
    bridge.session_ready.connect(lambda: ready.append(True))
    bridge.start(settings, profile_name="a")
    assert pump_until(qapp, lambda: ready)

    switched = []
    bridge.profile_switched.connect(switched.append)
    bridge.switch_profile("b")
    assert pump_until(qapp, lambda: switched)
    assert switched == ["b"]
    assert bridge.session.profile_name == "b"

    bridge.shutdown()


def test_switch_profile_unknown_fires_failure_signal(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    monkeypatch.setattr(
        "aida.core.session.build_provider", lambda profile: MockProvider([MockTurn(text="hi")])
    )
    settings = _settings_with_profile()

    bridge = ChatBridge(loop_thread)
    ready = []
    bridge.session_ready.connect(lambda: ready.append(True))
    bridge.start(settings, profile_name="mock-profile")
    assert pump_until(qapp, lambda: ready)

    failures = []
    bridge.profile_switch_failed.connect(failures.append)
    bridge.switch_profile("does-not-exist")
    assert pump_until(qapp, lambda: failures)
    assert "does-not-exist" in failures[0]
    assert bridge.session.profile_name == "mock-profile"  # unchanged

    bridge.shutdown()


def test_shutdown_closes_provider(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    closed = []

    class _TrackingProvider(MockProvider):
        async def aclose(self):
            closed.append(True)

    monkeypatch.setattr(
        "aida.core.session.build_provider", lambda profile: _TrackingProvider([MockTurn(text="hi")])
    )
    settings = _settings_with_profile()

    bridge = ChatBridge(loop_thread)
    ready = []
    bridge.session_ready.connect(lambda: ready.append(True))
    bridge.start(settings, profile_name="mock-profile")
    assert pump_until(qapp, lambda: ready)

    bridge.shutdown()
    assert closed == [True]


def test_shutdown_before_start_is_a_safe_noop(
    qapp, loop_thread, aida_home: Path, records_home: Path
):
    bridge = ChatBridge(loop_thread)
    bridge.shutdown()  # must not raise, must not hang


def test_cancel_forwards_to_the_session(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    """``ChatBridge.cancel`` (wired to InputBox's Stop button in
    MainWindow) is a thin synchronous forward to ``ChatSession.cancel`` —
    the actual mid-stream interruption semantics belong to
    ``aida.core.agent.AgentLoop`` and are covered by its own tests from
    earlier phases; what's specific to Phase 5 is that the GUI's wiring
    actually reaches it, which is what this pins down."""
    monkeypatch.setattr(
        "aida.core.session.build_provider", lambda profile: MockProvider([MockTurn(text="hi")])
    )
    settings = _settings_with_profile()

    bridge = ChatBridge(loop_thread)
    ready = []
    bridge.session_ready.connect(lambda: ready.append(True))
    bridge.start(settings, profile_name="mock-profile")
    assert pump_until(qapp, lambda: ready)

    cancelled = []
    monkeypatch.setattr(bridge.session, "cancel", lambda: cancelled.append(True))
    bridge.cancel()
    assert cancelled == [True]

    bridge.shutdown()


def test_cancel_before_session_ready_is_a_safe_noop(
    qapp, loop_thread, aida_home: Path, records_home: Path
):
    bridge = ChatBridge(loop_thread)
    bridge.cancel()  # must not raise even with no session yet


# --- confirmation_requested (Phase 6 SafetyGuard bridging) -------------------


def test_confirm_bridges_signal_to_a_resolvable_future(
    qapp, loop_thread, aida_home: Path, records_home: Path
):
    """``ChatBridge._confirm_interactive`` runs on the background asyncio
    thread; this pins down that emitting confirmation_requested delivers
    (request, future) to a Qt-thread receiver, and that resolving the plain
    concurrent.futures.Future there is what unblocks the awaiting
    coroutine — without going through a real tool call at all."""
    bridge = ChatBridge(loop_thread)
    received = []
    bridge.confirmation_requested.connect(
        lambda request, future: received.append((request, future))
    )

    request = ConfirmationRequest(action="write", path="/tmp/x", detail="Write /tmp/x?")
    outer_future = asyncio.run_coroutine_threadsafe(
        bridge._confirm_interactive(request), loop_thread.loop
    )

    assert pump_until(qapp, lambda: received), "confirmation_requested never fired"
    inner_request, inner_future = received[0]
    assert inner_request is request

    inner_future.set_result(ConfirmAnswer.ALLOW_ONCE)
    assert pump_until(qapp, lambda: outer_future.done())
    assert outer_future.result(timeout=1) is ConfirmAnswer.ALLOW_ONCE


def test_confirm_denial_resolves_false(qapp, loop_thread, aida_home: Path, records_home: Path):
    bridge = ChatBridge(loop_thread)
    received = []
    bridge.confirmation_requested.connect(
        lambda request, future: received.append((request, future))
    )

    request = ConfirmationRequest(action="delete", path="/tmp/x", detail="Delete /tmp/x?")
    outer_future = asyncio.run_coroutine_threadsafe(
        bridge._confirm_interactive(request), loop_thread.loop
    )
    assert pump_until(qapp, lambda: received)

    received[0][1].set_result(ConfirmAnswer.DENY)
    assert pump_until(qapp, lambda: outer_future.done())
    assert outer_future.result(timeout=1) is ConfirmAnswer.DENY


def test_remembering_confirm_skips_repeat_prompt_for_same_scope(
    qapp, loop_thread, aida_home: Path, records_home: Path
):
    """The RememberingConfirm wrapper start() hands to start_session: once
    an ALLOW_FOR_CHAT answer is given for a (action, remember_scope) pair,
    a second identical request never reaches the interactive dialog at
    all — this is the actual "Allow for this chat" behavior, independent
    of any specific tool call."""
    bridge = ChatBridge(loop_thread)
    prompted = []

    def _approve_once(request, future):
        prompted.append(request)
        future.set_result(ConfirmAnswer.ALLOW_FOR_CHAT)

    bridge.confirmation_requested.connect(_approve_once)
    remembering = bridge._remembering_confirm_callback()

    request = ConfirmationRequest(
        action="write", path="/tmp/a.txt", detail="Write /tmp/a.txt?", remember_scope="/tmp"
    )
    first = asyncio.run_coroutine_threadsafe(remembering(request), loop_thread.loop)
    assert pump_until(qapp, lambda: first.done())
    assert first.result(timeout=1) is True
    assert len(prompted) == 1

    second_request = ConfirmationRequest(
        action="write", path="/tmp/b.txt", detail="Write /tmp/b.txt?", remember_scope="/tmp"
    )
    second = asyncio.run_coroutine_threadsafe(remembering(second_request), loop_thread.loop)
    assert pump_until(qapp, lambda: second.done())
    assert second.result(timeout=1) is True
    assert len(prompted) == 1, (
        "second request in the same (action, folder) scope must not re-prompt"
    )


def test_start_defaults_confirm_callback_to_bridge_confirm(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch, tmp_path: Path
):
    """End-to-end: a write_file tool call to a path outside the (empty)
    allowed-folders set triggers SafetyGuard's confirmation, which — because
    ChatBridge.start defaults confirm_callback to a RememberingConfirm
    wrapping self._confirm_interactive — surfaces as confirmation_requested
    rather than silently denying (the CLI's deny_all-less default) or
    hanging."""
    target = tmp_path / "note.txt"
    monkeypatch.setattr(
        "aida.core.session.build_provider",
        lambda profile: MockProvider(
            [
                MockTurn(
                    tool_calls=[
                        MockToolCall(
                            name="write_file",
                            id="call_1",
                            arguments={"path": str(target), "content": "hi"},
                        )
                    ]
                ),
                MockTurn(text="done"),
            ]
        ),
    )
    settings = _settings_with_profile()

    bridge = ChatBridge(loop_thread)
    ready = []
    bridge.session_ready.connect(lambda: ready.append(True))
    bridge.start(settings, profile_name="mock-profile")
    assert pump_until(qapp, lambda: ready)

    confirmations = []

    def _approve(request, future):
        confirmations.append(request)
        future.set_result(ConfirmAnswer.ALLOW_ONCE)

    bridge.confirmation_requested.connect(_approve)

    finished = []
    bridge.turn_finished.connect(lambda: finished.append(True))
    bridge.send("please write the file")
    assert pump_until(qapp, lambda: finished), "turn_finished never fired"

    assert len(confirmations) == 1
    assert target.exists()
    assert target.read_text(encoding="utf-8") == "hi"

    bridge.shutdown()


# --- run_script / cancel_script_run (Phase 9 code editor) -------------------


def test_run_script_emits_finished_with_a_real_result(qapp, loop_thread, tmp_path: Path):
    script = tmp_path / "hello.py"
    script.write_text("print('hi')", encoding="utf-8")

    bridge = ChatBridge(loop_thread)
    finished = []
    bridge.script_run_finished.connect(finished.append)
    bridge.run_script(str(script), [], interpreter=None, cwd=str(tmp_path), timeout=10.0)

    assert pump_until(qapp, lambda: finished)
    assert not finished[0].timed_out
    assert "hi" in finished[0].stdout


def test_cancel_script_run_kills_a_sleeping_script(qapp, loop_thread, tmp_path: Path):
    script = tmp_path / "sleep.py"
    script.write_text("import time; time.sleep(30)", encoding="utf-8")

    bridge = ChatBridge(loop_thread)
    finished = []
    bridge.script_run_finished.connect(finished.append)
    bridge.run_script(str(script), [], interpreter=None, cwd=str(tmp_path), timeout=30.0)

    # Give the subprocess a moment to actually start before killing it.
    assert pump_until(qapp, lambda: bridge._running_script_proc is not None, timeout=5.0)
    bridge.cancel_script_run()

    assert pump_until(qapp, lambda: finished, timeout=10.0)
    assert finished[0].returncode != 0


def test_cancel_script_run_with_nothing_running_is_a_safe_noop(qapp, loop_thread):
    bridge = ChatBridge(loop_thread)
    bridge.cancel_script_run()  # must not raise


# --- provider/embedding profile validation (U2 "Test" button) ---------------


def test_validate_provider_profile_emits_profile_validated(qapp, loop_thread, monkeypatch):
    from aida.config.settings import ProviderProfile
    from aida.providers.profiles import ProfileValidation

    async def fake_validate_profile(profile, *, timeout=10.0):
        return ProfileValidation(name=profile.name, ok=True, detail="reachable (fake)")

    monkeypatch.setattr("aida.ui.qt.bridge.validate_profile", fake_validate_profile)

    bridge = ChatBridge(loop_thread)
    results = []
    bridge.profile_validated.connect(lambda name, result: results.append((name, result)))

    bridge.validate_provider_profile(
        ProviderProfile(name="argo-claude", kind="anthropic", model="claude-x")
    )

    assert pump_until(qapp, lambda: results)
    name, result = results[0]
    assert name == "argo-claude"
    assert result.ok
    assert result.detail == "reachable (fake)"


def test_validate_provider_profile_surfaces_a_failed_ping(qapp, loop_thread, monkeypatch):
    from aida.config.settings import ProviderProfile
    from aida.providers.profiles import ProfileValidation

    async def fake_validate_profile(profile, *, timeout=10.0):
        return ProfileValidation(name=profile.name, ok=False, detail="not reachable (fake)")

    monkeypatch.setattr("aida.ui.qt.bridge.validate_profile", fake_validate_profile)

    bridge = ChatBridge(loop_thread)
    results = []
    bridge.profile_validated.connect(lambda name, result: results.append((name, result)))

    bridge.validate_provider_profile(
        ProviderProfile(name="local", kind="openai_compat", model="llama")
    )

    assert pump_until(qapp, lambda: results)
    assert results[0][1].ok is False


def test_validate_embedding_provider_profile_emits_embedding_profile_validated(
    qapp, loop_thread, monkeypatch
):
    from aida.config.settings import EmbeddingProfile
    from aida.providers.profiles import ProfileValidation

    async def fake_validate_embedding_profile(profile, *, timeout=10.0):
        return ProfileValidation(name=profile.name, ok=True, detail="reachable (fake)")

    monkeypatch.setattr(
        "aida.ui.qt.bridge.validate_embedding_profile", fake_validate_embedding_profile
    )

    bridge = ChatBridge(loop_thread)
    results = []
    bridge.embedding_profile_validated.connect(lambda name, result: results.append((name, result)))

    bridge.validate_embedding_provider_profile(
        EmbeddingProfile(name="local-embed", kind="openai_compat", model="nomic")
    )

    assert pump_until(qapp, lambda: results)
    name, result = results[0]
    assert name == "local-embed"
    assert result.ok


# --- export_conversation (bug report: "Export Conversation As…" for the
# active session raised sqlite3.ProgrammingError — the recorder's store
# connection is created on this bridge's background loop thread, so the
# write must be dispatched there rather than called directly from the Qt
# thread that owns the menu action) -----------------------------------------


def test_export_conversation_emits_finished_with_a_real_path(
    qapp, loop_thread, aida_home: Path, records_home: Path, tmp_path: Path, monkeypatch
):
    monkeypatch.setattr(
        "aida.core.session.build_provider",
        lambda profile: MockProvider([MockTurn(text="hello there")]),
    )
    settings = _settings_with_profile()

    bridge = ChatBridge(loop_thread)
    ready = []
    bridge.session_ready.connect(lambda: ready.append(True))
    bridge.start(settings, profile_name="mock-profile")
    assert pump_until(qapp, lambda: ready)

    finished_turn = []
    bridge.turn_finished.connect(lambda: finished_turn.append(True))
    bridge.send("plot dataset X")
    assert pump_until(qapp, lambda: finished_turn)

    finished = []
    failed = []
    bridge.conversation_export_finished.connect(finished.append)
    bridge.conversation_export_failed.connect(failed.append)

    destination = tmp_path / "vault"
    bridge.export_conversation(str(destination), "full")

    assert pump_until(qapp, lambda: finished or failed), "neither signal fired"
    assert not failed
    path = Path(finished[0])
    assert path.parent == destination
    assert "plot dataset X" in path.read_text(encoding="utf-8")

    bridge.shutdown()


def test_export_conversation_with_no_session_emits_failed(qapp, loop_thread):
    bridge = ChatBridge(loop_thread)
    failed = []
    bridge.conversation_export_failed.connect(failed.append)

    bridge.export_conversation("/tmp/somewhere", "full")

    assert failed == ["No conversation open yet."]


# --- knowledge base builds: one per knowledge base -------------------------


def _kb_and_profile():
    from aida.config.settings import EmbeddingProfile, KnowledgeBaseConfig

    return (
        KnowledgeBaseConfig(name="notes", source_folders=["/tmp"], embedding_profile="emb"),
        EmbeddingProfile(name="emb"),
    )


def _blocking_ingest(monkeypatch, *, unwind_seconds: float = 0.0):
    """Replace ingest_update with a build that blocks until cancelled and
    then takes ``unwind_seconds`` to clean up; returns its start count."""
    import aida.ui.qt.bridge as bridge_module
    from aida.knowledge.rag.ingest import IngestResult

    state = {"started": 0, "running": 0}

    async def blocking_update(*_args, on_progress=None, **_kwargs):
        state["started"] += 1
        state["running"] += 1
        try:
            on_progress(0, 2)
            await asyncio.sleep(30)
            return IngestResult()
        finally:
            await asyncio.sleep(unwind_seconds)  # e.g. closing an HTTP client
            state["running"] -= 1

    monkeypatch.setattr(bridge_module, "ingest_update", blocking_update)
    monkeypatch.setattr(bridge_module.kb_index, "connect", lambda _path: None)
    return state


def test_a_second_build_of_the_same_knowledge_base_is_refused(
    qapp, loop_thread, aida_home: Path, monkeypatch
):
    state = _blocking_ingest(monkeypatch)
    bridge = ChatBridge(loop_thread)
    other = ChatBridge(loop_thread)  # a New Chat's bridge, or the dialog's
    cancelled: list[tuple] = []
    bridge.kb_ingest_cancelled.connect(lambda *a: cancelled.append(a))
    kb, profile = _kb_and_profile()

    assert bridge.update_knowledge_base(kb, profile) is True
    assert pump_until(qapp, lambda: state["started"] == 1)
    assert bridge.update_knowledge_base(kb, profile) is False
    assert other.rebuild_knowledge_base(kb, profile) is False

    assert other.cancel_knowledge_build("notes") is True  # reaches the owner
    assert pump_until(qapp, lambda: cancelled == [("notes", 0, 2)], timeout=3)
    assert state == {"started": 1, "running": 0}
    assert ChatBridge.knowledge_build_running("notes") is False


def test_a_cancelled_build_holds_its_place_until_it_has_unwound(
    qapp, loop_thread, aida_home: Path, monkeypatch
):
    state = _blocking_ingest(monkeypatch, unwind_seconds=0.3)
    bridge = ChatBridge(loop_thread)
    cancelled: list[tuple] = []
    bridge.kb_ingest_cancelled.connect(lambda *a: cancelled.append(a))
    kb, profile = _kb_and_profile()

    bridge.update_knowledge_base(kb, profile)
    assert pump_until(qapp, lambda: state["started"] == 1)
    bridge.cancel_knowledge_build("notes")
    assert bridge.update_knowledge_base(kb, profile) is False  # still unwinding
    assert pump_until(qapp, lambda: cancelled, timeout=3)
    assert state["running"] == 0

    # Once reported, a new build can start; it is a fresh one.
    assert bridge.update_knowledge_base(kb, profile) is True
    assert pump_until(qapp, lambda: state["started"] == 2)
    bridge.cancel_knowledge_build("notes")
    assert pump_until(qapp, lambda: len(cancelled) == 2, timeout=3)


def test_a_build_cancelled_before_it_starts_reports_and_frees_its_place(
    qapp, loop_thread, aida_home: Path, monkeypatch
):
    import time

    state = _blocking_ingest(monkeypatch)
    bridge = ChatBridge(loop_thread)
    cancelled: list[tuple] = []
    bridge.kb_ingest_cancelled.connect(lambda *a: cancelled.append(a))
    kb, profile = _kb_and_profile()

    # Keep the loop busy so the cancel is queued before the build's task
    # takes its first step (the loop runs callbacks in order).
    loop_thread.loop.call_soon_threadsafe(time.sleep, 0.3)
    bridge.update_knowledge_base(kb, profile)
    bridge.cancel_knowledge_build("notes")

    assert pump_until(qapp, lambda: cancelled == [("notes", 0, 0)], timeout=3)
    assert state["started"] == 0
    assert ChatBridge.knowledge_build_running("notes") is False


# --- calls Stop left running ----------------------------------------------------


def test_the_session_reports_calls_left_running_through_the_bridge(
    qapp, loop_thread, aida_home: Path, records_home: Path, monkeypatch
):
    from aida.core.tools import ToolResult

    monkeypatch.setattr(
        "aida.core.session.build_provider",
        lambda profile: MockProvider([MockTurn(text="hi")]),
    )
    bridge = ChatBridge(loop_thread)
    ready: list[bool] = []
    bridge.session_ready.connect(lambda: ready.append(True))
    bridge.start(_settings_with_profile(), profile_name="mock-profile")
    assert pump_until(qapp, lambda: ready)
    assert bridge.session.loop.on_detached == bridge._on_tool_detached

    started: list[str] = []
    finished: list[tuple] = []
    bridge.detached_call_started.connect(started.append)
    bridge.detached_call_finished.connect(lambda *args: finished.append(args))

    async def detach_one() -> None:
        future = asyncio.get_running_loop().create_future()
        bridge._on_tool_detached("papers__search", "c1", future)
        future.set_result(ToolResult(content="12 papers\nmore lines"))
        await asyncio.sleep(0)

    asyncio.run_coroutine_threadsafe(detach_one(), loop_thread.loop).result(5)
    assert pump_until(qapp, lambda: finished)
    assert started == ["papers__search"]
    assert finished == [("papers__search", True, "12 papers")]
    assert bridge._detached_tasks == set()
    bridge.shutdown()
