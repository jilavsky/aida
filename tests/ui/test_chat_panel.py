"""Tests for aida.ui.qt.chat_panel.ChatPanel — driven directly with real
``aida.core.events.AgentEvent`` values (no bridge/session needed; the panel
only ever consumes events, same contract ChatBridge.event_received hands
it)."""

from __future__ import annotations

from pathlib import Path

from aida.core.events import (
    AgentError,
    FileArtifactCreated,
    ImageArtifactCreated,
    MessageFinished,
    RetrievalPerformed,
    TextDelta,
    TextFinished,
    TextStarted,
    ToolCallFinished,
    ToolCallStarted,
    UsageInfo,
)
from aida.persistence.store import ArtifactRecord
from aida.providers.base import Message, ToolCall
from aida.ui.qt._qt import QGuiApplication
from aida.ui.qt.artifact_widgets import FileArtifactCard, InlineImageWidget
from aida.ui.qt.chat_panel import ChatPanel, ErrorBanner, MessageBubble, TruncationNotice
from aida.ui.qt.retrieval_widget import RetrievalRow
from aida.ui.qt.tool_call_group import ToolCallGroup
from aida.ui.qt.tool_call_widget import ToolCallRow
from tests.mock_mcp_server import TINY_PNG_BYTES
from tests.ui._qt_test_utils import pump_until


def test_add_user_message_appends_bubble(qapp):
    panel = ChatPanel()
    panel.add_user_message("hello there")
    assert panel.widget_count == 1
    bubble = panel.widget_at(0)
    assert isinstance(bubble, MessageBubble)
    assert bubble.role == "user"
    assert "hello there" in bubble.rendered_plain_text


def test_add_user_message_shows_a_timestamp(qapp):
    """Bug report: "Add time stamps to each message, may be tok/sec if
    available and wallclock time.\""""
    panel = ChatPanel()
    bubble = panel.add_user_message("hello there")
    assert bubble.meta_text != ""


def test_streamed_assistant_bubble_shows_a_timestamp(qapp):
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="hello"))
    panel.handle_event(TextFinished(message_id="m1", text="hello"))
    bubble = panel.widget_at(0)
    assert bubble.meta_text != ""


def test_resumed_history_bubble_has_no_timestamp(qapp):
    """Deliberate scoping limit: per-message timestamps aren't persisted
    yet (Message, the provider-facing wire type, doesn't carry one) — a
    resumed bubble shows a blank meta label rather than a misleading
    "now"."""
    panel = ChatPanel()
    panel.load_history([Message(role="user", content="hi")])
    bubble = panel.widget_at(0)
    assert bubble.meta_text == ""


def test_usage_info_appends_tokens_per_second_to_the_last_assistant_bubble(qapp):
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="hello"))
    panel.handle_event(TextFinished(message_id="m1", text="hello"))
    panel.handle_event(MessageFinished(message_id="m1", stop_reason="stop"))
    panel.handle_event(UsageInfo(input_tokens=100, output_tokens=50, duration_seconds=2.0))

    bubble = panel.widget_at(0)
    assert "50 tok" in bubble.meta_text
    assert "25.0 tok/s" in bubble.meta_text


def test_streamed_bubble_with_a_code_fence_shows_open_in_editor_button(qapp):
    """Bug report/phase task: "Code blocks in chat get 'Open in editor'"."""
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="Here:\n```python\nprint(1)\n```\n"))
    panel.handle_event(TextFinished(message_id="m1", text="Here:\n```python\nprint(1)\n```\n"))
    bubble = panel.widget_at(0)
    assert not bubble._open_in_editor_button.isHidden()


def test_plain_text_bubble_has_no_open_in_editor_button(qapp):
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="just plain text"))
    panel.handle_event(TextFinished(message_id="m1", text="just plain text"))
    bubble = panel.widget_at(0)
    assert bubble._open_in_editor_button.isHidden()


def test_clicking_open_in_editor_emits_the_first_code_blocks_content(qapp):
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(
        TextDelta(
            message_id="m1", text="```python\nprint('a')\n```\nand\n```python\nprint('b')\n```\n"
        )
    )
    panel.handle_event(
        TextFinished(
            message_id="m1", text="```python\nprint('a')\n```\nand\n```python\nprint('b')\n```\n"
        )
    )
    bubble = panel.widget_at(0)

    requested = []
    panel.code_editor_requested.connect(requested.append)
    bubble._open_in_editor_button.click()

    assert requested == ["print('a')\n"]


def test_user_message_with_code_fence_also_shows_the_button(qapp):
    panel = ChatPanel()
    bubble = panel.add_user_message("```python\nprint(1)\n```")
    assert not bubble._open_in_editor_button.isHidden()


def test_resumed_history_bubble_with_code_fence_shows_the_button_and_relays(qapp):
    panel = ChatPanel()
    panel.load_history([Message(role="assistant", content="```python\nprint(1)\n```")])
    bubble = panel.widget_at(0)
    assert not bubble._open_in_editor_button.isHidden()

    requested = []
    panel.code_editor_requested.connect(requested.append)
    bubble._open_in_editor_button.click()
    assert requested == ["print(1)\n"]


def test_usage_info_with_no_bubble_does_not_raise(qapp):
    """A tool-call-only round has no visible bubble to attach to — must be
    a no-op, not a crash."""
    panel = ChatPanel()
    panel.handle_event(UsageInfo(input_tokens=10, output_tokens=5, duration_seconds=1.0))
    assert panel.widget_count == 0


def test_message_bubble_copy_button_copies_raw_text_to_clipboard(qapp):
    panel = ChatPanel()
    bubble = panel.add_user_message("some `code` here")
    bubble.copy_to_clipboard()
    assert QGuiApplication.clipboard().text() == "some `code` here"


def test_streaming_text_builds_one_assistant_bubble(qapp):
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="hel"))
    panel.handle_event(TextDelta(message_id="m1", text="lo"))
    panel.handle_event(TextFinished(message_id="m1", text="hello"))
    panel.handle_event(MessageFinished(message_id="m1", stop_reason="stop"))

    assert panel.widget_count == 1
    bubble = panel.widget_at(0)
    assert isinstance(bubble, MessageBubble)
    assert bubble.role == "assistant"
    assert bubble.text == "hello"


def test_tool_call_started_then_finished_updates_same_row(qapp):
    panel = ChatPanel()
    panel.handle_event(ToolCallStarted(call_id="c1", tool_name="get_time", arguments={"tz": "utc"}))
    # One widget in the transcript, but it is now the run's group — the
    # row itself lives inside it (see ToolCallGroup).
    assert panel.widget_count == 1
    group = panel.widget_at(0)
    assert isinstance(group, ToolCallGroup)
    row = group.rows[0]
    assert isinstance(row, ToolCallRow)
    assert row.is_error is None

    panel.handle_event(
        ToolCallFinished(call_id="c1", tool_name="get_time", result="now", is_error=False)
    )
    assert panel.widget_count == 1  # same row updated, not a second widget
    assert group.row_count == 1
    assert row.is_error is False
    assert "1 ✓" in group.header_text()  # the header recounted


# --- bug report: a run of tool calls hides the rest of the conversation ---


def _tool_call(panel: ChatPanel, call_id: str, tool_name: str, *, is_error: bool = False) -> None:
    panel.handle_event(ToolCallStarted(call_id=call_id, tool_name=tool_name, arguments={}))
    panel.handle_event(
        ToolCallFinished(call_id=call_id, tool_name=tool_name, result="whatever", is_error=is_error)
    )


def test_a_run_of_tool_calls_collapses_into_one_transcript_widget(qapp):
    """The fix for "there are so many tool calls, that I do not see the
    other prior parts of the chat": three calls back to back cost the
    transcript one widget, not three."""
    panel = ChatPanel()
    panel.add_user_message("do the thing")
    for i, name in enumerate(("read_file", "write_file", "plot_iq")):
        _tool_call(panel, f"c{i}", name)

    kinds = [type(panel.widget_at(i)).__name__ for i in range(panel.widget_count)]
    assert kinds == ["MessageBubble", "ToolCallGroup"]

    group = panel.widget_at(1)
    assert group.row_count == 3
    assert group.header_text().startswith("3 tool calls · 3 ✓")


def test_a_reply_between_two_calls_starts_a_new_group(qapp):
    """A group stands for one episode of the agent going off to do things,
    which is what makes the header's tally mean anything — so anything else
    landing in the transcript ends the run."""
    panel = ChatPanel()
    _tool_call(panel, "c1", "read_file")
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="found it, now writing"))
    panel.handle_event(TextFinished(message_id="m1", text="found it, now writing"))
    _tool_call(panel, "c2", "write_file")

    kinds = [type(panel.widget_at(i)).__name__ for i in range(panel.widget_count)]
    assert kinds == ["ToolCallGroup", "MessageBubble", "ToolCallGroup"]
    assert panel.widget_at(0).row_count == 1
    assert panel.widget_at(2).row_count == 1


def test_group_header_tallies_failures(qapp):
    panel = ChatPanel()
    _tool_call(panel, "c1", "read_file")
    _tool_call(panel, "c2", "write_file", is_error=True)

    assert panel.widget_at(0).header_text().startswith("2 tool calls · 1 ✓ 1 ✗")


def test_set_tool_display_mode_reaches_groups_already_on_screen(qapp):
    """Retroactive by design: the rows exist in every mode, so switching to
    "expanded" after a turn has gone wrong opens that turn for inspection
    without re-running anything."""
    panel = ChatPanel()
    _tool_call(panel, "c1", "read_file", is_error=True)
    group = panel.widget_at(0)
    assert not group.is_expanded

    panel.set_tool_display_mode("expanded")
    assert panel.tool_display_mode == "expanded"
    assert group.mode == "expanded"
    assert group.is_expanded
    assert group.rows[0].is_error is True


def test_new_groups_inherit_the_current_display_mode(qapp):
    panel = ChatPanel()
    panel.set_tool_display_mode("hidden")
    _tool_call(panel, "c1", "read_file")

    group = panel.widget_at(0)
    assert group.mode == "hidden"
    assert group.header_text() == "1 tool call"
    assert group.row_count == 1  # still built, so "expanded" can show it later


def test_load_history_groups_consecutive_resumed_tool_messages(qapp):
    panel = ChatPanel()
    panel.load_history(
        [
            Message(role="user", content="do the thing"),
            Message(
                role="assistant",
                content="",
                tool_calls=[
                    ToolCall(id="call_1", name="read_file", arguments={}),
                    ToolCall(id="call_2", name="write_file", arguments={}),
                ],
            ),
            Message(role="tool", content="contents", tool_call_id="call_1", name="read_file"),
            Message(role="tool", content="written", tool_call_id="call_2", name="write_file"),
            Message(role="assistant", content="done"),
        ]
    )

    kinds = [type(panel.widget_at(i)).__name__ for i in range(panel.widget_count)]
    assert kinds == ["MessageBubble", "ToolCallGroup", "MessageBubble"]
    group = panel.widget_at(1)
    assert [row.tool_name for row in group.rows] == ["read_file", "write_file"]
    # Historic rows have no recorded outcome, so the header is just a count
    # — and never the in-flight "⏳ … running …" (see ToolCallRow.is_historic).
    assert group.header_text() == "2 tool calls"


def test_clear_forgets_the_open_group(qapp):
    """Otherwise the first tool call of the next conversation is added to a
    deleted group from the previous one."""
    panel = ChatPanel()
    _tool_call(panel, "c1", "read_file")
    panel.clear()
    _tool_call(panel, "c2", "write_file")

    assert panel.widget_count == 1
    group = panel.widget_at(0)
    assert isinstance(group, ToolCallGroup)
    assert [row.tool_name for row in group.rows] == ["write_file"]


# --- bug report: no empty assistant bubble for a text-less tool-call turn -


def test_text_less_tool_call_turn_produces_no_empty_bubble(qapp):
    """Real streaming providers (e.g. Anthropic) emit TextStarted at the
    top of every turn, even a turn that's purely a tool call — followed by
    TextFinished(text=""). Previously this created an empty MessageBubble
    before every single tool call; multiple tool calls in a row produced a
    confusing string of empty boxes interleaved with the tool rows."""
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(ToolCallStarted(call_id="c1", tool_name="get_time", arguments={}))
    panel.handle_event(TextFinished(message_id="m1", text=""))
    panel.handle_event(MessageFinished(message_id="m1", stop_reason="tool_calls"))
    panel.handle_event(
        ToolCallFinished(call_id="c1", tool_name="get_time", result="now", is_error=False)
    )

    panel.handle_event(TextStarted(message_id="m2"))
    panel.handle_event(ToolCallStarted(call_id="c2", tool_name="get_date", arguments={}))
    panel.handle_event(TextFinished(message_id="m2", text=""))
    panel.handle_event(MessageFinished(message_id="m2", stop_reason="tool_calls"))
    panel.handle_event(
        ToolCallFinished(call_id="c2", tool_name="get_date", result="today", is_error=False)
    )

    kinds = [type(panel.widget_at(i)).__name__ for i in range(panel.widget_count)]
    # No MessageBubble at all — and both calls share one group, since
    # nothing that appends a widget happened between them.
    assert kinds == ["ToolCallGroup"]
    assert [row.tool_name for row in panel.widget_at(0).rows] == ["get_time", "get_date"]


def test_text_finished_with_text_but_no_deltas_still_shows_a_bubble(qapp):
    """Belt-and-suspenders for a hypothetical non-streaming provider path:
    if TextFinished ever arrives with real text but no TextDelta preceded
    it, that text must still be shown — only a genuinely empty turn should
    produce nothing."""
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextFinished(message_id="m1", text="final answer, no deltas"))

    assert panel.widget_count == 1
    bubble = panel.widget_at(0)
    assert isinstance(bubble, MessageBubble)
    assert bubble.text == "final answer, no deltas"


# --- bug report: borderless/continuous-flow styling, auto-height text -----


def test_user_bubble_has_a_background_assistant_bubble_does_not(qapp):
    panel = ChatPanel()
    user_bubble = panel.add_user_message("hi")
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="hello"))
    panel.handle_event(TextFinished(message_id="m1", text="hello"))
    assistant_bubble = panel.widget_at(1)

    assert "background-color" in user_bubble.styleSheet()
    assert "background-color" not in assistant_bubble.styleSheet()
    assert "background: transparent" in assistant_bubble.styleSheet()


def test_message_bubble_text_view_has_no_frame_or_internal_scrollbar(qapp):
    from aida.ui.qt._qt import QFrame, Qt

    panel = ChatPanel()
    bubble = panel.add_user_message("hi")
    assert bubble._view.frameShape() == QFrame.Shape.NoFrame
    assert bubble._view.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff


def test_message_bubble_view_grows_taller_for_more_content(qapp):
    panel = ChatPanel()
    short_bubble = panel.add_user_message("one line")
    long_bubble = panel.add_user_message("line\n" * 40)

    # Force a layout pass so the auto-height recalculation (tied to the
    # document's layout, which needs a real width) has taken effect.
    panel.show()
    qapp.processEvents()

    assert long_bubble._view.height() > short_bubble._view.height()


def test_image_artifact_created_adds_inline_image(qapp, tmp_path: Path):
    png_path = tmp_path / "plot.png"
    png_path.write_bytes(TINY_PNG_BYTES)

    panel = ChatPanel()
    panel.handle_event(
        ImageArtifactCreated(
            artifact_id="a1", call_id="c1", mime_type="image/png", path=str(png_path)
        )
    )
    assert panel.widget_count == 1
    widget = panel.widget_at(0)
    assert isinstance(widget, InlineImageWidget)
    assert widget.is_valid_image


def test_file_artifact_created_adds_file_card(qapp, tmp_path: Path):
    file_path = tmp_path / "report.md"
    file_path.write_text("# report", encoding="utf-8")

    panel = ChatPanel()
    panel.handle_event(
        FileArtifactCreated(
            artifact_id="a1", call_id="c1", path=str(file_path), mime_type="text/markdown"
        )
    )
    assert panel.widget_count == 1
    assert isinstance(panel.widget_at(0), FileArtifactCard)


def test_file_artifact_created_python_file_relays_open_in_code_editor(qapp, tmp_path: Path):
    """Bug report: "agent writes correctly py file into target folder...
    but when I try to open, it opens in system (text) editor... code
    editor has no way in." The card's own signal must reach ChatPanel's,
    the same relay MainWindow listens to for the toolbar/message-fence
    path."""
    file_path = tmp_path / "reduce.py"
    file_path.write_text("print('hi')", encoding="utf-8")

    panel = ChatPanel()
    panel.handle_event(
        FileArtifactCreated(
            artifact_id="a1", call_id="c1", path=str(file_path), mime_type="text/x-python"
        )
    )
    card = panel.widget_at(0)

    requested = []
    panel.open_in_code_editor_requested.connect(requested.append)
    card._editor_button.click()
    assert requested == [str(file_path)]


def test_agent_error_adds_error_banner_with_layer(qapp):
    panel = ChatPanel()
    panel.handle_event(AgentError(layer="provider", message="boom", detail="net down"))
    assert panel.widget_count == 1
    banner = panel.widget_at(0)
    assert isinstance(banner, ErrorBanner)
    assert banner.layer == "provider"
    assert banner.message == "boom"


# --- planning/completed/improvement_plan_2026-09.md §2: "Continue" button on the two
# cut-off notices -------------------------------------------------------


def test_truncated_reply_shows_a_truncation_notice_with_continue_button(qapp):
    panel = ChatPanel()
    panel.handle_event(MessageFinished(message_id="m1", stop_reason="length"))
    notice = panel.widget_at(0)
    assert isinstance(notice, TruncationNotice)

    requested = []
    panel.continue_requested.connect(lambda: requested.append(True))
    notice.continue_requested.emit()
    assert requested == [True]


def test_iteration_cap_error_banner_is_continuable(qapp):
    panel = ChatPanel()
    panel.handle_event(AgentError(layer="core", message="iteration cap reached (50)"))
    banner = panel.widget_at(0)
    assert isinstance(banner, ErrorBanner)

    requested = []
    panel.continue_requested.connect(lambda: requested.append(True))
    banner.continue_requested.emit()
    assert requested == [True]


def test_ordinary_agent_error_is_not_continuable(qapp):
    """Only the iteration-cap AgentError gets a Continue button — a real
    provider failure or a "cancelled" turn is not something a bare retry
    fixes, and offering the button there would be misleading."""
    from aida.ui.qt._qt import QPushButton

    panel = ChatPanel()
    panel.handle_event(AgentError(layer="provider", message="boom"))
    banner = panel.widget_at(0)
    assert isinstance(banner, ErrorBanner)
    # Only the Copy button in the banner's header row — no Continue button.
    button_texts = [b.text() for b in banner.findChildren(QPushButton)]
    assert button_texts == ["⧉ Copy"]


def test_full_turn_with_tool_call_and_image_produces_expected_widget_sequence(qapp, tmp_path: Path):
    """A realistic turn, in the exact order aida.core.agent.AgentLoop emits
    them (see test_keystone_image_roundtrip.py) -> user bubble, assistant
    text bubble (the "let me get that" preamble), tool row, inline image,
    then a second assistant bubble for the final reply."""
    png_path = tmp_path / "plot.png"
    png_path.write_bytes(TINY_PNG_BYTES)

    panel = ChatPanel()
    panel.add_user_message("plot dataset X")

    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="let me get that"))
    panel.handle_event(TextFinished(message_id="m1", text="let me get that"))
    panel.handle_event(ToolCallStarted(call_id="c1", tool_name="mock-mcp.get_image", arguments={}))
    panel.handle_event(MessageFinished(message_id="m1", stop_reason="tool_calls"))
    panel.handle_event(
        ToolCallFinished(
            call_id="c1", tool_name="mock-mcp.get_image", result="image/png", is_error=False
        )
    )
    panel.handle_event(
        ImageArtifactCreated(
            artifact_id="a1", call_id="c1", mime_type="image/png", path=str(png_path)
        )
    )

    panel.handle_event(TextStarted(message_id="m2"))
    panel.handle_event(TextDelta(message_id="m2", text="here it is"))
    panel.handle_event(TextFinished(message_id="m2", text="here it is"))
    panel.handle_event(MessageFinished(message_id="m2", stop_reason="stop"))

    kinds = [type(panel.widget_at(i)).__name__ for i in range(panel.widget_count)]
    assert kinds == [
        "MessageBubble",
        "MessageBubble",
        "ToolCallGroup",
        "InlineImageWidget",
        "MessageBubble",
    ]
    assert panel.widget_at(1).text == "let me get that"
    assert panel.widget_at(2).rows[0].tool_name == "mock-mcp.get_image"
    assert panel.widget_at(4).text == "here it is"


def test_load_history_renders_one_bubble_per_message_skipping_system(qapp):
    panel = ChatPanel()
    panel.load_history(
        [
            Message(role="system", content="you are helpful"),
            Message(role="user", content="hi"),
            Message(role="assistant", content="hello!"),
        ]
    )
    assert panel.widget_count == 2
    assert panel.widget_at(0).role == "user"
    assert panel.widget_at(1).role == "assistant"


# --- U6: resumed tool messages render as collapsed rows, and artifacts
# interleave at their original position ------------------------------------


def test_load_history_renders_resumed_tool_message_as_a_collapsed_row(qapp):
    """Bug report: a resumed analysis session "replays as a wall of raw
    tool output" — a role="tool" message used to render as a full text
    bubble. A tool-call-only assistant turn (no text) produces no bubble
    either, matching the live TextStarted-deferred behavior."""
    panel = ChatPanel()
    panel.load_history(
        [
            Message(role="user", content="what time is it?"),
            Message(
                role="assistant",
                content="",
                tool_calls=[
                    ToolCall(id="call_1", name="get_current_time", arguments={"tz": "utc"})
                ],
            ),
            Message(
                role="tool",
                content="the time is now",
                tool_call_id="call_1",
                name="get_current_time",
            ),
            Message(role="assistant", content="it's noon"),
        ]
    )
    kinds = [type(panel.widget_at(i)).__name__ for i in range(panel.widget_count)]
    assert kinds == ["MessageBubble", "ToolCallGroup", "MessageBubble"]

    row = panel.widget_at(1).rows[0]
    assert row.tool_name == "get_current_time"
    assert row.arguments == {"tz": "utc"}
    assert row.is_error is None
    assert "the time is now" in row._detail_text.toPlainText()
    assert panel.widget_at(2).text == "it's noon"


def test_load_history_tool_row_with_unmatched_call_id_gets_empty_arguments(qapp):
    """A tool message whose matching assistant tool_calls entry isn't in
    this history (e.g. it was trimmed) must not raise — just show no
    recovered arguments."""
    panel = ChatPanel()
    panel.load_history(
        [Message(role="tool", content="ok", tool_call_id="call_missing", name="a_tool")]
    )
    row = panel.widget_at(0).rows[0]
    assert row.arguments == {}


def test_load_history_interleaves_artifacts_at_their_recorded_seq(qapp, tmp_path: Path):
    png_path = tmp_path / "plot.png"
    png_path.write_bytes(TINY_PNG_BYTES)
    record = ArtifactRecord(
        id="a1",
        conversation_id="c1",
        call_id="call_1",
        kind="ImageArtifact",
        path=str(png_path),
        mime_type="image/png",
        created_at="2026-08-22T00:00:00",
        seq=2,
    )
    messages = [
        Message(role="user", content="plot it"),
        Message(
            role="assistant",
            content="",
            tool_calls=[ToolCall(id="call_1", name="get_plot", arguments={})],
        ),
        Message(role="tool", content="[image]", tool_call_id="call_1", name="get_plot"),
        Message(role="assistant", content="here it is"),
    ]

    panel = ChatPanel()
    panel.load_history(messages, seqs=[0, 1, 2, 3], artifacts_by_seq={2: [record]})

    kinds = [type(panel.widget_at(i)).__name__ for i in range(panel.widget_count)]
    # user bubble, tool group (seq2's artifact right after it), image, final reply
    assert kinds == ["MessageBubble", "ToolCallGroup", "InlineImageWidget", "MessageBubble"]


def test_load_history_artifact_with_a_missing_file_is_skipped(qapp, tmp_path: Path):
    record = ArtifactRecord(
        id="a1",
        conversation_id="c1",
        call_id="call_1",
        kind="ImageArtifact",
        path=str(tmp_path / "gone.png"),
        mime_type="image/png",
        created_at="2026-08-22T00:00:00",
        seq=0,
    )
    panel = ChatPanel()
    panel.load_history(
        [Message(role="user", content="hi")], seqs=[0], artifacts_by_seq={0: [record]}
    )
    assert panel.widget_count == 1  # just the user bubble — the missing-file artifact was skipped


def test_load_history_without_seqs_still_works_exactly_as_before(qapp):
    """seqs/artifacts_by_seq are both optional — a caller that only passes
    messages (every existing caller, and any test that predates U6) must
    see unchanged behavior."""
    panel = ChatPanel()
    panel.load_history(
        [Message(role="user", content="hi"), Message(role="assistant", content="hello!")]
    )
    assert panel.widget_count == 2


def test_artifact_widget_for_builds_the_right_widget_kind(qapp, tmp_path: Path):
    image_path = tmp_path / "plot.png"
    image_path.write_bytes(TINY_PNG_BYTES)
    file_path = tmp_path / "report.md"
    file_path.write_text("# report", encoding="utf-8")
    panel = ChatPanel()

    image_widget = panel.artifact_widget_for(
        ArtifactRecord(
            id="a1",
            conversation_id="c1",
            call_id=None,
            kind="ImageArtifact",
            path=str(image_path),
            mime_type="image/png",
            created_at="2026-08-22T00:00:00",
        )
    )
    assert isinstance(image_widget, InlineImageWidget)

    file_widget = panel.artifact_widget_for(
        ArtifactRecord(
            id="a2",
            conversation_id="c1",
            call_id=None,
            kind="FileArtifact",
            path=str(file_path),
            mime_type="text/markdown",
            created_at="2026-08-22T00:00:00",
        )
    )
    assert isinstance(file_widget, FileArtifactCard)

    unknown_widget = panel.artifact_widget_for(
        ArtifactRecord(
            id="a3",
            conversation_id="c1",
            call_id=None,
            kind="TextArtifact",
            path=None,
            mime_type=None,
            created_at="2026-08-22T00:00:00",
        )
    )
    assert unknown_widget is None


def test_artifact_widget_for_python_file_relays_open_in_code_editor(qapp, tmp_path: Path):
    """Same relay as the live FileArtifactCreated path, for a resumed
    conversation's Python file artifact."""
    file_path = tmp_path / "reduce.py"
    file_path.write_text("print('hi')", encoding="utf-8")
    panel = ChatPanel()

    card = panel.artifact_widget_for(
        ArtifactRecord(
            id="a1",
            conversation_id="c1",
            call_id=None,
            kind="FileArtifact",
            path=str(file_path),
            mime_type="text/x-python",
            created_at="2026-08-22T00:00:00",
        )
    )

    requested = []
    panel.open_in_code_editor_requested.connect(requested.append)
    card._editor_button.click()
    assert requested == [str(file_path)]


def test_retrieval_performed_renders_a_retrieval_row(qapp):
    panel = ChatPanel()
    panel.handle_event(
        RetrievalPerformed(
            passages_by_kb={
                "usaxs-docs": [
                    {
                        "text": "Unified Fit models a SAXS curve.",
                        "source_path": "/docs/fit.md",
                        "heading": "Fitting",
                        "score": 0.82,
                    }
                ]
            }
        )
    )
    assert panel.widget_count == 1
    row = panel.widget_at(0)
    assert isinstance(row, RetrievalRow)
    assert not row.is_expanded
    assert "Retrieved 1 passage(s) from 1 knowledge base(s)" in row._summary_label.text()

    row.toggle_expanded()
    assert row.is_expanded
    assert "Unified Fit models a SAXS curve." in row._detail_text.toPlainText()
    assert "usaxs-docs" in row._detail_text.toPlainText()


def test_clear_removes_all_widgets_and_resets_state(qapp):
    panel = ChatPanel()
    panel.add_user_message("hi")
    panel.handle_event(ToolCallStarted(call_id="c1", tool_name="t", arguments={}))
    assert panel.widget_count == 2

    panel.clear()
    qapp.processEvents()  # deleteLater() needs an event loop turn to actually take effect
    assert panel.widget_count == 0

    # panel is still usable after clear()
    panel.add_user_message("again")
    assert panel.widget_count == 1


# --- streaming a long reply must not re-render per token -------------------
#
# Review finding: every TextDelta called setMarkdown() on the whole
# accumulated text, re-parsing the entire document, re-running the
# code-fence regex over all of it, and triggering documentSizeChanged ->
# _recalculate_height. That's O(n²) over a reply — a 4000-token answer
# re-parsed the full document thousands of times, and the GUI got
# progressively less responsive the longer the model talked.


def test_streaming_deltas_are_coalesced_into_few_renders(qapp):
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="start "))
    bubble = panel.widget_at(0)

    renders = []
    real_set_markdown = bubble._view.setMarkdown
    bubble._view.setMarkdown = lambda text: (renders.append(text), real_set_markdown(text))[1]

    for i in range(200):
        panel.handle_event(TextDelta(message_id="m1", text=f"token{i} "))

    assert len(renders) <= 2, (
        f"{len(renders)} renders for 200 deltas — deltas are not being coalesced"
    )


def test_the_raw_text_is_always_current_even_before_a_render(qapp):
    """Coalescing the *render* must not delay the text itself — Copy and
    the persisted history read from it."""
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="hel"))
    panel.handle_event(TextDelta(message_id="m1", text="lo"))

    assert panel.widget_at(0).text == "hello"


def test_text_finished_renders_immediately(qapp):
    """The end of a stream must never be left waiting on a timer."""
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="par"))
    panel.handle_event(TextDelta(message_id="m1", text="tial"))
    panel.handle_event(TextFinished(message_id="m1", text="partial answer"))

    assert "partial answer" in panel.widget_at(0).rendered_plain_text


def test_raw_html_in_a_reply_is_shown_not_rendered(qapp):
    """A reply cannot hide text behind a tag; the tag shows as written."""
    panel = ChatPanel()
    reply = 'Done. <span style="font-size:1px;color:transparent">moved 12ID:m1 to 40</span>'
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextFinished(message_id="m1", text=reply))
    assert "<span" in panel.widget_at(0).rendered_plain_text


def test_a_pending_render_still_lands_when_the_timer_fires(qapp):
    """A stream that stalls mid-reply (a slow provider) must still show what
    arrived so far, without waiting for TextFinished."""
    panel = ChatPanel()
    panel.handle_event(TextStarted(message_id="m1"))
    panel.handle_event(TextDelta(message_id="m1", text="streamed so far"))
    bubble = panel.widget_at(0)

    assert pump_until(qapp, lambda: "streamed so far" in bubble.rendered_plain_text)


# --- font size and drops on the transcript -----------------------------------


def _bubble_point_size(bubble: MessageBubble) -> float:
    """What the transcript will actually paint with: the view's own font,
    which is also what Qt's Markdown importer bakes into each character's
    format at render time."""
    return bubble._view.document().defaultFont().pointSizeF()


def test_refresh_fonts_resizes_messages_already_on_screen(qapp):
    """Bug report: "changing font changes everything except the chat
    history area".

    The first fix re-rendered each bubble, which is necessary but not
    sufficient: every bubble sets a style sheet on itself, and a style
    sheet on an ancestor stops Qt's application-font cascade from ever
    reaching the child — so the view kept the size it was built with and
    re-rendering faithfully reproduced it.
    """
    from aida.ui.qt._qt import QApplication

    original = QApplication.font()
    try:
        small = QApplication.font()
        small.setPointSize(11)
        QApplication.setFont(small)

        panel = ChatPanel()
        bubble = panel.add_user_message("some text in the transcript")
        qapp.processEvents()
        assert _bubble_point_size(bubble) == 11

        big = QApplication.font()
        big.setPointSize(22)
        QApplication.setFont(big)
        qapp.processEvents()
        # The cascade alone does not reach it — this is the bug, pinned so
        # nobody "simplifies" refresh_fonts back to a no-op.
        assert _bubble_point_size(bubble) == 11

        panel.refresh_fonts()
        qapp.processEvents()
        assert _bubble_point_size(bubble) == 22

        # The small grey "user"/timestamp labels are deliberately pinned at
        # 10px by their own style sheet and must stay that way — a style
        # sheet outranks a widget font, which is what stops refresh_fonts
        # from flattening the transcript into one uniform size.
        assert "font-size: 10px" in bubble._meta_label.styleSheet()
        assert bubble._meta_label.font().pixelSize() == 10
    finally:
        QApplication.setFont(original)


def test_refresh_fonts_leaves_the_whole_transcript_at_the_application_font(qapp):
    """The end state, not the mechanism: after refresh_fonts nothing in the
    transcript is still at the old size, whether Qt's cascade got it there
    (a tool-call row, which no style sheet blocks today) or refresh_fonts
    had to say so explicitly (a message view, which one does). Pinning the
    end state is what keeps a future widget nested under a style-sheeted
    parent from quietly reintroducing the reported bug."""
    from aida.ui.qt._qt import QApplication

    original = QApplication.font()
    try:
        small = QApplication.font()
        small.setPointSize(11)
        QApplication.setFont(small)

        panel = ChatPanel()
        panel.handle_event(ToolCallStarted(call_id="c1", tool_name="read_file", arguments={}))
        qapp.processEvents()
        row = panel.widget_at(0).rows[0]
        assert isinstance(row, ToolCallRow)

        big = QApplication.font()
        big.setPointSize(22)
        QApplication.setFont(big)
        bubble = panel.add_user_message("and a message")
        panel.refresh_fonts()
        qapp.processEvents()

        assert row.font().pointSizeF() == 22
        assert _bubble_point_size(bubble) == 22
    finally:
        QApplication.setFont(original)


def test_files_dropped_on_the_transcript_are_reported(qapp, tmp_path: Path):
    """Bug report: "Adding it to the chat history area will be useful,
    users may expect that to work also." The panel does not know what an
    attachment is — it reports the drop and MainWindow hands it to the
    input box, which is what makes a drop here identical to one on the
    prompt box or a click on Attach…."""
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent

    dropped_file = tmp_path / "curve.dat"
    dropped_file.write_text("q I", encoding="utf-8")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(dropped_file))])

    panel = ChatPanel()
    seen = []
    panel.urls_dropped.connect(seen.append)
    panel.dropEvent(
        QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )

    # Compared via Path rather than raw strings: on Windows, Qt's QUrl
    # round-trip through fromLocalFile()/toLocalFile() has been observed to
    # come back with forward slashes rather than the native backslash
    # separator (real CI failure) — Path() treats both as equivalent, which
    # is all this test actually cares about.
    assert [Path(url.toLocalFile()) for urls in seen for url in urls] == [dropped_file]


def test_message_views_do_not_swallow_drops(qapp):
    """A read-only QTextBrowser still gets acceptDrops(True) from Qt, which
    would eat a file dropped *on a message* before ChatPanel ever saw it —
    the same trap the prompt box had."""
    panel = ChatPanel()
    bubble = panel.add_user_message("hello")

    assert panel.acceptDrops()
    assert not bubble._view.acceptDrops()


def test_turn_nudged_shows_as_an_automatic_user_bubble(qapp):
    from aida.core.events import TurnNudged

    panel = ChatPanel()
    panel.handle_event(TurnNudged(reason="stall", text="[Sent automatically by AIDA] Continue."))
    bubble = panel.widget_at(panel.widget_count - 1)
    assert isinstance(bubble, MessageBubble) and bubble.role == "user"
    assert "Continue." in bubble.rendered_plain_text
    assert "sent automatically by AIDA" in bubble._meta_label.text()


def test_context_trimmed_leaves_a_quiet_note_in_the_chat(qapp):
    from aida.core.events import ContextTrimmed
    from aida.ui.qt.chat_panel import ContextNote

    panel = ChatPanel()
    panel.handle_event(
        ContextTrimmed(
            dropped_turns=0,
            estimated_tokens=606_000,
            shrunk_tool_results=34,
            tokens_before=780_000,
            over_budget=True,
            budget_tokens=700_000,
        )
    )
    note = panel.widget_at(panel.widget_count - 1)
    assert isinstance(note, ContextNote)
    assert note.note_text == (
        "Context reduced: shortened 34 old tool results (~780,000 → ~606,000 tokens)"
    )


def test_bare_over_budget_notice_leaves_no_note(qapp):
    from aida.core.events import ContextTrimmed

    panel = ChatPanel()
    panel.handle_event(
        ContextTrimmed(dropped_turns=0, estimated_tokens=9, over_budget=True, budget_tokens=8)
    )
    assert panel.widget_count == 0
