"""``ChatPanel`` (PLAN.md Phase 5): "Conversation view: user/assistant
turns, streamed text appended live, Markdown rendering (Qt rich text)... /
Tool-call indicators... / Error display distinguishes layer".

This is the widget ``aida.ui.qt.bridge.ChatBridge.event_received`` is meant
to be connected to — one ``handle_event(event)`` call per
``aida.core.events.AgentEvent``, dispatching exactly like
``aida.cli.chat.print_event`` does for the CLI, just building/updating
widgets instead of printing lines. Nothing here knows about ``ChatBridge``
or asyncio at all — it only consumes plain ``AgentEvent`` values, so it can
be driven directly in tests without a real bridge/session.
"""

from __future__ import annotations

import html
import itertools
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from aida.persistence.store import ArtifactRecord
from aida.providers.base import Message
from aida.ui.qt._qt import (
    QApplication,
    QFrame,
    QGuiApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    Qt,
    QTextBrowser,
    QTextCursor,
    QTimer,
    QVBoxLayout,
    QWidget,
    Signal,
)
from aida.ui.qt.artifact_widgets import FileArtifactCard, InlineImageWidget
from aida.ui.qt.retrieval_widget import RetrievalRow
from aida.ui.qt.rich_text import set_markdown_without_html
from aida.ui.qt.tool_call_group import DEFAULT_TOOL_CALL_DISPLAY, ToolCallGroup
from aida.ui.qt.tool_call_widget import ToolCallRow


def _now_str() -> str:
    return datetime.now().strftime("%H:%M:%S")


_CODE_FENCE_RE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)

#: Why AIDA sent a message of its own (``TurnNudged.reason``), as shown
#: under that message in the chat.
NUDGE_REASONS = {
    "length": "reply cut off at the output limit",
    "stall": "agent stopped mid-task",
    "leaked_call": "tool call written as text, not sent",
    "loop": "agent repeating itself without progress",
}

#: How often a streaming reply is re-rendered, at most.
#:
#: Every ``TextDelta`` used to call ``setMarkdown`` on the *whole*
#: accumulated text, which re-parses the entire document, re-runs the
#: code-fence regex over all of it, and fires ``documentSizeChanged`` ->
#: ``_recalculate_height``. That is O(n²) over a reply: a 4000-token answer
#: re-parsed the full document thousands of times, and the visible symptom
#: is the GUI getting progressively less responsive the longer the model
#: talks. Coalescing deltas onto one timer keeps the render cost
#: proportional to elapsed time rather than to token count, while still
#: looking live. ``set_text`` (``TextFinished``) always renders immediately,
#: so the finished message is never left waiting on a timer.
_STREAM_RENDER_INTERVAL_MS = 100


def _unwrap_preformatted_blocks(document: object) -> int:
    """Let fenced code blocks wrap at the widget width like everything else.

    Qt's Markdown importer marks a ``<pre>`` block's ``QTextBlockFormat``
    with ``nonBreakableLines``, which overrides every widget-level wrap
    setting there is — ``setWordWrapMode``, ``setLineWrapMode``,
    ``document().setDefaultTextOption(...)`` and a
    ``pre { white-space: pre-wrap }`` default stylesheet all leave it laid
    out at its natural width (measured: 701px of content in a 400px
    viewport, unchanged by any of them). With
    ``_AutoHeightTextBrowser``'s horizontal scrollbar forced off, that
    overflow is silently *clipped* — the tail of a long code line is
    unreachable. Clearing the flag per block is the only thing that
    actually rewraps it; ``toPlainText()`` is unaffected, so Copy and
    ``first_code_block`` still see the original source.

    Returns the number of blocks changed (mainly for tests)."""
    cursor = QTextCursor(document)
    cursor.beginEditBlock()  # one relayout + one undo step for the whole pass
    block = document.begin()
    changed = 0
    while block.isValid():
        block_format = block.blockFormat()
        if block_format.nonBreakableLines():
            block_format.setNonBreakableLines(False)
            QTextCursor(block).setBlockFormat(block_format)
            changed += 1
        block = block.next()
    cursor.endEditBlock()
    return changed


class _ConversationScrollArea(QScrollArea):
    """A ``QScrollArea`` whose content widget can never grow wider than the
    viewport.

    Bug report: "all text is not wrapped to current width of the chat
    window... there is a horizontal scroll control to let me move left and
    right." ``setWidgetResizable(True)`` grows the content widget to the
    viewport but never *shrinks* it below the content's
    ``minimumSizeHint()``. One over-wide row anywhere in the transcript —
    a tool-call summary whose longest token can't be broken, an artifact
    card's unwrapped filename — therefore widens the whole content widget,
    and since every ``MessageBubble`` is laid out at that inflated width,
    *every* message then wraps at it instead of at the visible width. The
    measured effect of a single bad row: content width 2006px in an 898px
    viewport, so each reply's text wrapped at 1984px and had to be scrolled
    to.

    Capping the content to the viewport fixes the whole class of problem at
    once, rather than chasing each widget that forgets ``setWordWrap(True)``
    — a word-wrapping child re-wraps to fit, and only a genuinely
    unbreakable child (a wide image) is clipped. Note that turning the
    horizontal scrollbar off alone does *not* work: it hides the scrollbar
    but leaves the content 2006px wide, so the text stays unwrapped and is
    now unreachable as well."""

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._clamp_content_width()

    def setWidget(self, widget: QWidget) -> None:  # noqa: N802 - Qt override
        super().setWidget(widget)
        self._clamp_content_width()

    def _clamp_content_width(self) -> None:
        content = self.widget()
        if content is not None:
            content.setMaximumWidth(self.viewport().width())


class _AutoHeightTextBrowser(QTextBrowser):
    """A ``QTextBrowser`` that grows to fit its content instead of
    scrolling internally — bug report: "the box has a fixed height and if
    the reply is larger, it is impossible to read without scrolling; make
    the box automatically adjust the height." ``ChatPanel``'s own
    ``QScrollArea`` already scrolls the whole conversation; a second,
    internally-scrolling viewport per message just hides most of a long
    reply behind a tiny fixed-size window and adds a confusing second
    scrollbar. Also borderless/transparent by default (see ``MessageBubble``
    below for why) — a plain ``QTextBrowser`` paints its own sunken-panel
    frame and opaque background, which is the actual source of each
    message looking like its own separate "box"."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # A read-only view has nothing to do with a dropped file, but Qt
        # gives every text widget acceptDrops(True) regardless — which
        # would make it swallow a file dropped on a message instead of
        # letting it reach ChatPanel below. This is the same trap the
        # prompt box had (see aida.ui.qt.input_box._InputTextEdit).
        self.setAcceptDrops(False)
        self.setStyleSheet("QTextBrowser { background: transparent; border: none; }")
        self.document().documentLayout().documentSizeChanged.connect(self._recalculate_height)
        self._recalculate_height()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        # Word-wrapped text's height depends on the available width, so a
        # width change (e.g. the user resizing the window/splitter) needs
        # the same recalculation a content change does.
        super().resizeEvent(event)
        self._recalculate_height()

    def _recalculate_height(self, *_args: object) -> None:
        height = self.document().size().height()
        margins = self.contentsMargins()
        self.setFixedHeight(int(height) + margins.top() + margins.bottom() + 4)


class MessageBubble(QFrame):
    """One user/assistant turn. Assistant turns are built incrementally
    (``append_delta`` per ``TextDelta``, ``set_text`` with the final full
    text on ``TextFinished``); a user turn or a resumed history message is
    just ``set_text`` once.

    Styling (bug report: "the box with agent reply... did not have borders
    and was invisible to user. Just have user question/prompt to be
    visibly different style, agent replies should look like continuous
    flow of replies"): only the user's own turns get a background box;
    assistant turns are fully transparent/borderless so consecutive
    replies (interleaved with tool-call rows, images, etc.) read as one
    continuous flow rather than a stack of separate panels. Uses Qt's
    dynamic ``palette(...)`` roles rather than a hardcoded color so it
    still looks right in both light and dark system themes."""

    #: Phase 9: "Code blocks in chat get 'Open in editor'". Carries the
    #: *first* fenced code block's content — same "v1 whole-message scope"
    #: simplification the Copy button already uses, not multi-block
    #: selection.
    code_editor_requested = Signal(str)

    def __init__(
        self, role: str, parent: QWidget | None = None, *, timestamp: str | None = None
    ) -> None:
        super().__init__(parent)
        self.role = role
        self._raw_text = ""
        self.setFrameShape(QFrame.Shape.NoFrame)

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        role_label = QLabel(role.capitalize(), self)
        role_label.setStyleSheet("font-weight: bold; color: gray; font-size: 10px;")
        header.addWidget(role_label)
        # Bug report: "Add time stamps to each message, may be tok/sec if
        # available and wallclock time." Live messages (add_user_message,
        # streamed assistant replies) pass a wall-clock HH:MM:SS at
        # creation; resumed history (load_history) passes nothing, since no
        # per-message timestamp is persisted yet (Message, the
        # provider-facing wire type, deliberately doesn't carry a GUI
        # display concern) — a blank label there rather than a misleading
        # "now". append_meta adds the tok/sec + duration suffix once a
        # UsageInfo event lands for this bubble (see ChatPanel.handle_event).
        self._meta_label = QLabel(timestamp or "", self)
        self._meta_label.setStyleSheet("color: gray; font-size: 10px;")
        header.addWidget(self._meta_label)
        header.addStretch(1)
        # "code blocks monospaced with copy button" (PLAN.md), plus "is
        # there a way to add that nice 'copy content' button" (bug
        # report): a flat, borderless, low-visual-weight button — closer
        # to the small icon-style copy affordance other chat UIs use than
        # a boxy toolbar button — so it doesn't fight the "continuous
        # flow, no boxes" styling above. Copies the raw Markdown source
        # (code fences included), same v1 whole-message scope as before.
        self._copy_button = QPushButton("⧉ Copy", self)
        self._copy_button.setFlat(True)
        self._copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_button.setStyleSheet(
            "QPushButton { border: none; background: transparent; color: gray; font-size: 10px; }"
            "QPushButton:hover { color: palette(text); text-decoration: underline; }"
        )
        self._copy_button.clicked.connect(self.copy_to_clipboard)
        header.addWidget(self._copy_button)
        # Phase 9: "Code blocks in chat get 'Open in editor'" — same flat/
        # borderless styling as Copy, hidden until the message actually
        # contains a fenced code block (see _update_open_in_editor_visibility).
        self._open_in_editor_button = QPushButton("</> Open in Editor", self)
        self._open_in_editor_button.setFlat(True)
        self._open_in_editor_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_in_editor_button.setStyleSheet(
            "QPushButton { border: none; background: transparent; color: gray; font-size: 10px; }"
            "QPushButton:hover { color: palette(text); text-decoration: underline; }"
        )
        self._open_in_editor_button.setVisible(False)
        self._open_in_editor_button.clicked.connect(self._on_open_in_editor_clicked)
        header.addWidget(self._open_in_editor_button)
        layout.addLayout(header)

        self._view = _AutoHeightTextBrowser(self)
        self._view.setReadOnly(True)
        self._view.setOpenExternalLinks(True)
        layout.addWidget(self._view)

        # Coalesces streamed deltas into at most one render per
        # _STREAM_RENDER_INTERVAL_MS — see that constant.
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(_STREAM_RENDER_INTERVAL_MS)
        self._render_timer.timeout.connect(self._render_now)

        if role == "user":
            self.setStyleSheet(
                "MessageBubble { background-color: palette(alternate-base); border-radius: 8px; }"
            )
            layout.setContentsMargins(10, 6, 10, 8)
        else:
            self.setStyleSheet("MessageBubble { background: transparent; border: none; }")
            layout.setContentsMargins(2, 4, 2, 4)

    def copy_to_clipboard(self) -> None:
        QGuiApplication.clipboard().setText(self._raw_text)

    def first_code_block(self) -> str | None:
        match = _CODE_FENCE_RE.search(self._raw_text)
        return match.group(1) if match else None

    def _on_open_in_editor_clicked(self) -> None:
        code = self.first_code_block()
        if code is not None:
            self.code_editor_requested.emit(code)

    def _update_open_in_editor_visibility(self) -> None:
        self._open_in_editor_button.setVisible(self.first_code_block() is not None)

    def set_text(self, text: str) -> None:
        """Set the message's full text and render it right away — the
        end-of-stream path, and the one resumed history/user messages use."""
        self._raw_text = text
        self._render_now()

    def append_delta(self, text: str) -> None:
        """Append one streamed delta. The text is recorded immediately (so
        ``text``/``copy_to_clipboard`` are always current); the *render* is
        coalesced onto ``_render_timer`` — see ``_STREAM_RENDER_INTERVAL_MS``."""
        self._raw_text += text
        if not self._render_timer.isActive():
            self._render_timer.start()

    def _render_now(self) -> None:
        self._render_timer.stop()
        # Raw HTML in a reply shows as text: rendered, a tag could hide or
        # restyle what the reply says.
        set_markdown_without_html(self._view, self._raw_text)
        _unwrap_preformatted_blocks(self._view.document())
        self._update_open_in_editor_visibility()

    def refresh_font(self) -> None:
        """Bug report: "font change in settings dialog does not change for
        the chat window... it does change the other widgets' fonts (left
        and right panel)".

        Two separate things have to happen, and the first attempt at this
        fix only did the second:

        1. **The view's font has to be set explicitly.** A widget whose
           *parent* carries a style sheet stops receiving the application
           font cascade — Qt's style-sheet machinery resolves the child's
           font when it polishes the tree, and a later
           ``QApplication.setFont`` no longer reaches it. Every bubble
           sets a style sheet on itself (the rounded user-message
           background), so ``self._view`` inside it was pinned to
           whatever the font was when the bubble was built. Setting it on
           the *parent* does not help either — only the widget itself.
        2. **The text has to be re-rendered.** Qt's Markdown importer
           resolves relative sizes into absolute ones against the
           document's default font at parse time and bakes them into each
           character's format, so text already in the document keeps its
           old size even once the default font changes.

        Together: point the view at the current application font, then run
        the same render again so the new size is baked in.
        """
        app_font = QApplication.font()
        self.setFont(app_font)
        self._view.setFont(app_font)
        self._view.document().setDefaultFont(app_font)
        self._render_now()

    def stop_pending_render(self) -> None:
        """Stop the coalescing timer before this bubble is torn down.

        ``QTimer(self)`` being parented normally means Qt's own destructor
        chain unregisters it safely, but that only holds for deletion that
        actually goes through Qt (``deleteLater()`` or synchronous C++
        teardown at a safe point). This bubble can also be reclaimed by
        Python's cyclic GC at an arbitrary later point (see
        ``tests/ui/conftest.py``'s ``_drain_qt_garbage_after_each_test``
        for the full story on why that's dangerous with a still-active
        timer) — calling this explicitly wherever a bubble is deliberately
        being retired removes one more way to reach that race, on top of
        the test-side mitigation."""
        if self._render_timer.isActive():
            self._render_timer.stop()

    def append_meta(self, text: str) -> None:
        """Adds a " · "-separated suffix to the header's timestamp label —
        used to attach the tok/sec + duration line once a UsageInfo event
        lands for this bubble."""
        current = self._meta_label.text()
        self._meta_label.setText(f"{current} · {text}" if current else text)

    @property
    def text(self) -> str:
        return self._raw_text

    @property
    def meta_text(self) -> str:
        """The header's timestamp (+ tok/sec suffix, once appended) —
        mainly for tests."""
        return self._meta_label.text()

    @property
    def rendered_plain_text(self) -> str:
        return self._view.toPlainText()


class ErrorBanner(QFrame):
    """One ``AgentError``, tagged with which layer failed — "diagnostics
    are a feature" (PLAN.md): the layer name is always visible, never just
    a bare message.

    Bug report: "I attach picture, I cannot copy text from the error
    message. It is making debugging problematic." The message ``QLabel``
    had no text-interaction flags set, so it behaved like a static image as
    far as the mouse was concerned — Qt labels default to
    ``Qt.TextInteractionFlag.NoTextInteraction``, unlike a text edit/browser.
    Full provider error text (a 400 body with the exact array-length numbers
    in it, say) is exactly the kind of detail worth pasting into a bug
    report or a search, so this now matches ``MessageBubble``'s existing
    "selectable text + a Copy button" pattern instead of being a dead end.
    """

    #: planning/completed/improvement_plan_2026-09.md §2: a turn ended by the
    #: iteration cap is almost always one the user wants resumed, exactly
    #: like ``TruncationNotice`` below. Only offered when ``continuable``
    #: (set by ``ChatPanel.handle_event`` for that one specific error, not
    #: every ``AgentError`` — "cancelled" or a real provider failure are not
    #: things a bare retry fixes).
    continue_requested = Signal()

    def __init__(
        self,
        *,
        layer: str,
        message: str,
        detail: str | None = None,
        continuable: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.layer = layer
        self.message = message
        self.detail = detail
        self.setFrameShape(QFrame.Shape.StyledPanel)
        # Background is a fixed pale pink regardless of theme, so the text
        # color must be fixed too — leaving it to the palette renders
        # near-white-on-pink in dark mode. #7a1f1f is a dark red readable on
        # #ffe5e5 in both light and dark themes; "color" is inherited by the
        # child QLabel via Qt's stylesheet cascade.
        self.setStyleSheet("background-color: #ffe5e5; color: #7a1f1f;")

        layout = QVBoxLayout(self)
        text = f"[{layer}] {message}"
        if detail:
            text += f" — {detail}"
        self._raw_text = text

        header = QHBoxLayout()
        header.addStretch(1)
        if continuable:
            continue_button = QPushButton("▶ Continue", self)
            continue_button.setFlat(True)
            continue_button.setCursor(Qt.CursorShape.PointingHandCursor)
            continue_button.setStyleSheet(
                "QPushButton { border: none; background: transparent; color: #7a1f1f; "
                "font-size: 10px; font-weight: bold; }"
                "QPushButton:hover { text-decoration: underline; }"
            )
            continue_button.clicked.connect(self.continue_requested.emit)
            header.addWidget(continue_button)
        copy_button = QPushButton("⧉ Copy", self)
        copy_button.setFlat(True)
        copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_button.setStyleSheet(
            "QPushButton { border: none; background: transparent; color: #7a1f1f; font-size: 10px; }"
            "QPushButton:hover { text-decoration: underline; }"
        )
        copy_button.clicked.connect(lambda: QGuiApplication.clipboard().setText(self._raw_text))
        header.addWidget(copy_button)
        layout.addLayout(header)

        label = QLabel(text, self)
        label.setTextFormat(Qt.TextFormat.PlainText)  # provider and server messages
        label.setWordWrap(True)
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        label.setCursor(Qt.CursorShape.IBeamCursor)
        layout.addWidget(label)


class StartupNoticeBanner(QFrame):
    """The warnings ``start_session`` collected for this chat (a knowledge
    base skipped, an MCP server that failed to start, too many tools for
    the provider), shown once at the top of the chat. They used to be
    printed to a console that a GUI user never sees, so a missing tool or
    knowledge base just looked like the agent ignoring it.

    Amber rather than ``ErrorBanner``'s pink: the chat works, something in
    it is missing. Selectable, with a Copy button, for the same reason as
    ``ErrorBanner``. ``title`` replaces the startup heading when the banner
    is reused for a warning raised later in the chat."""

    def __init__(
        self, lines: list[str], parent: QWidget | None = None, *, title: str | None = None
    ) -> None:
        super().__init__(parent)
        self.lines = list(lines)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        # Fixed colours readable in light and dark themes (see ErrorBanner).
        self.setStyleSheet("background-color: #fff4d6; color: #6b4a00;")
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        count = len(self.lines)
        if title is None:
            title = f"This chat started with {count} warning{'s' if count != 1 else ''}"
        header.addWidget(QLabel(f"<b>{html.escape(title)}</b>", self))
        header.addStretch(1)
        self._raw_text = "\n".join(self.lines)
        copy_button = QPushButton("⧉ Copy", self)
        copy_button.setFlat(True)
        copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_button.setStyleSheet(
            "QPushButton { border: none; background: transparent; color: #6b4a00; font-size: 10px; }"
            "QPushButton:hover { text-decoration: underline; }"
        )
        copy_button.clicked.connect(lambda: QGuiApplication.clipboard().setText(self._raw_text))
        header.addWidget(copy_button)
        layout.addLayout(header)
        label = QLabel(self._raw_text, self)
        label.setTextFormat(Qt.TextFormat.PlainText)  # server and file names, errors
        label.setWordWrap(True)
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        layout.addWidget(label)


class ContextNote(QLabel):
    """One quiet grey line marking where the context was compacted, so
    the scrollback shows when the model stopped seeing old results in full.
    Live only: not part of the conversation record or of what the model
    sees. Over-budget warnings get a ``StartupNoticeBanner`` instead."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(f"──── {text} ────", parent)
        self.note_text = text
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setStyleSheet("color: gray; font-size: 10px; font-style: italic; padding: 2px;")


class TruncationNotice(QFrame):
    """Shown when ``MessageFinished.stop_reason == "length"`` — the reply
    was cut off mid-sentence by ``max_tokens`` with no other indication why
    (bug report: truncated replies are silent). Styled as an unobtrusive
    warning rather than ``ErrorBanner``'s red, since this isn't a failure —
    the turn otherwise succeeded."""

    #: planning/completed/improvement_plan_2026-09.md §2: a cut-off reply is almost
    #: always one the user wants resumed — "Continue" sends the exact same
    #: text ``MainWindow`` would type by hand, one click instead of it.
    continue_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet("background-color: #fff3cd; color: #664d03;")
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        label = QLabel(
            "Reply hit the max-tokens limit and was cut off — raise max_tokens in the profile settings.",
            self,
        )
        label.setWordWrap(True)
        header.addWidget(label, stretch=1)
        continue_button = QPushButton("▶ Continue", self)
        continue_button.setFlat(True)
        continue_button.setCursor(Qt.CursorShape.PointingHandCursor)
        continue_button.setStyleSheet(
            "QPushButton { border: none; background: transparent; color: #664d03; "
            "font-size: 10px; font-weight: bold; }"
            "QPushButton:hover { text-decoration: underline; }"
        )
        continue_button.clicked.connect(self.continue_requested.emit)
        header.addWidget(continue_button, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)


class ChatPanel(QWidget):
    """A scrollable, append-only transcript of one conversation, built by
    feeding it ``AgentEvent``s (live) or ``Message``s (resumed history)."""

    #: Re-emitted from whichever MessageBubble's own "Open in Editor"
    #: button was clicked — MainWindow connects this to
    #: open_code_editor_dialog, one connection instead of one per bubble.
    code_editor_requested = Signal(str)

    #: Bug report: "code editor has no way in" for an agent-written .py
    #: file — re-emitted from whichever FileArtifactCard's own "Open in
    #: Code Editor" button was clicked. Carries the file's path (not its
    #: text), unlike code_editor_requested above, so MainWindow can open
    #: the dialog *at* that file rather than with a copy of its text.
    open_in_code_editor_requested = Signal(str)

    #: ``list[QUrl]`` for files dropped onto the transcript. Bug report:
    #: "Adding it to the chat history area will be useful, users may expect
    #: that to work also." The transcript itself has no idea what an
    #: attachment is — MainWindow hands these to
    #: ``InputBox.accept_dropped_urls``, the same call the prompt box and
    #: the Attach… button end at, so a drop behaves identically wherever
    #: in the window it lands.
    urls_dropped = Signal(list)

    #: Re-emitted from whichever ``TruncationNotice``/``ErrorBanner``'s own
    #: "Continue" button was clicked — MainWindow connects this once to
    #: sending "Please continue where you left off.", same one-connection-
    #: not-one-per-widget shape as code_editor_requested above.
    continue_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._scroll_area = _ConversationScrollArea(self)
        self._scroll_area.setWidgetResizable(True)
        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.addStretch(1)  # keeps turns pinned to the top as they grow downward
        self._scroll_area.setWidget(self._content)
        outer.addWidget(self._scroll_area)

        self._current_assistant_bubble: MessageBubble | None = None
        # Kept alive past TextFinished resetting _current_assistant_bubble
        # to None — a UsageInfo event for this round-trip arrives right
        # after TextFinished, and still needs a bubble to attach its
        # tok/sec + duration line to (see handle_event's UsageInfo branch).
        self._last_assistant_bubble: MessageBubble | None = None
        self._tool_rows: dict[str, ToolCallRow] = {}
        # A run of consecutive tool calls shares one collapsible group —
        # see ToolCallGroup's docstring for the bug report. None means "no
        # run is open": _append_widget clears it for any non-group widget,
        # so an assistant reply, an image or an error between two calls
        # ends the run and the next call starts a fresh group, which is
        # what makes a group correspond to one episode rather than to the
        # whole conversation.
        self._current_tool_group: ToolCallGroup | None = None
        # call_id -> the group holding that row, so ToolCallFinished can
        # tell the right header to recount without walking the layout.
        self._tool_groups: dict[str, ToolCallGroup] = {}
        self._tool_display_mode = DEFAULT_TOOL_CALL_DISPLAY

    # --- internal helpers --------------------------------------------------

    def _append_widget(self, widget: QWidget) -> None:
        if not isinstance(widget, ToolCallGroup):
            # Anything that is not the group itself ends the current run —
            # see _current_tool_group's comment in __init__.
            self._current_tool_group = None
        self._content_layout.insertWidget(self._content_layout.count() - 1, widget)
        self._scroll_to_bottom()

    def _ensure_tool_group(self) -> ToolCallGroup:
        """The group the next tool row belongs in, opening a new run if the
        previous widget was not a tool call."""
        if self._current_tool_group is None:
            group = ToolCallGroup(parent=self._content, mode=self._tool_display_mode)
            self._append_widget(group)  # clears _current_tool_group; set it after
            self._current_tool_group = group
        return self._current_tool_group

    def _relay_code_editor_requests(self, bubble: MessageBubble) -> None:
        bubble.code_editor_requested.connect(self.code_editor_requested.emit)

    def _relay_file_card_requests(self, card: FileArtifactCard) -> None:
        card.open_in_code_editor_requested.connect(self.open_in_code_editor_requested.emit)

    def _scroll_to_bottom(self) -> None:
        bar = self._scroll_area.verticalScrollBar()
        bar.setValue(bar.maximum())

    @property
    def widget_count(self) -> int:
        """Number of turn/row/artifact/error widgets currently shown (not
        counting the trailing layout stretch) — mainly for tests."""
        return self._content_layout.count() - 1

    def widget_at(self, index: int) -> QWidget:
        return self._content_layout.itemAt(index).widget()

    # --- drag and drop ------------------------------------------------------

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override
        urls = event.mimeData().urls()
        if not urls:
            super().dropEvent(event)
            return
        self.urls_dropped.emit(list(urls))
        event.acceptProposedAction()

    def refresh_fonts(self) -> None:
        """Bring the whole transcript to the current application font.
        Call right after ``aida.ui.qt.window_state.apply_font_size``.

        Not just the message bubbles: a tool-call row, an image caption, a
        retrieval row and a truncation notice are all built under widgets
        that carry style sheets, and a style sheet on an ancestor is
        exactly what stops the application font cascade from reaching a
        child (see ``MessageBubble.refresh_font``). So every descendant is
        told explicitly, then the bubbles additionally re-render, because
        their text has the old size baked into its character formats.

        Widgets whose style sheet names a font size of its own — the small
        grey "user"/"assistant" and timestamp labels, deliberately fixed
        at 10px — are unaffected: a style sheet wins over a widget font,
        which is what keeps this from flattening the transcript into one
        uniform size.
        """
        app_font = QApplication.font()
        self._content.setFont(app_font)
        for widget in self._content.findChildren(QWidget):
            widget.setFont(app_font)
        for i in range(self._content_layout.count() - 1):
            widget = self._content_layout.itemAt(i).widget()
            if isinstance(widget, MessageBubble):
                widget.refresh_font()

    # --- public API ----------------------------------------------------------

    def add_user_message(self, text: str) -> MessageBubble:
        bubble = MessageBubble("user", self._content, timestamp=_now_str())
        bubble.set_text(text)
        self._relay_code_editor_requests(bubble)
        self._append_widget(bubble)
        return bubble

    def set_tool_display_mode(self, mode: str) -> None:
        """Apply one of ``TOOL_CALL_DISPLAY_MODES`` to the whole transcript,
        including groups already on screen.

        Retroactive on purpose: the rows exist in every mode, so switching
        to "expanded" after a turn has already gone wrong shows that turn's
        calls in full — the inspection path the bug report calls critical.
        New groups created after this call inherit the mode too.
        """
        self._tool_display_mode = mode
        for i in range(self._content_layout.count() - 1):
            widget = self._content_layout.itemAt(i).widget()
            if isinstance(widget, ToolCallGroup):
                widget.set_mode(mode)

    @property
    def tool_display_mode(self) -> str:
        return self._tool_display_mode

    def add_startup_notices(self, lines: list[str]) -> StartupNoticeBanner | None:
        """Show this chat's startup warnings as one banner (nothing for an
        empty list)."""
        if not lines:
            return None
        banner = StartupNoticeBanner(lines, parent=self._content)
        self._append_widget(banner)
        return banner

    def add_warning_banner(self, title: str, lines: list[str]) -> StartupNoticeBanner:
        """Show a warning raised during the chat (for example, the history
        being too large to compact further) as an amber banner."""
        banner = StartupNoticeBanner(lines, parent=self._content, title=title)
        self._append_widget(banner)
        return banner

    def add_artifact_widget(self, widget: QWidget) -> None:
        """Append an already-built artifact widget (``InlineImageWidget``/
        ``FileArtifactCard``) directly — used by ``MainWindow`` when
        re-displaying a resumed conversation's artifacts from
        ``aida.persistence`` metadata rather than from a live
        ``ImageArtifactCreated``/``FileArtifactCreated`` event (see
        ``load_history``'s docstring)."""
        widget.setParent(self._content)
        self._append_widget(widget)

    def handle_event(self, event: object) -> None:
        """Dispatch one ``AgentEvent`` — mirrors
        ``aida.cli.chat.print_event``'s if/elif chain, one widget update per
        branch instead of one ``print()``."""
        name = type(event).__name__

        if name == "TextStarted":
            # Bug report: "if agent calls tools, I can see the call and
            # then empty box when agent keeps calling multiple tools... it
            # is impossible to follow." Real streaming providers always
            # emit TextStarted at the top of *every* assistant turn (e.g.
            # Anthropic's message_start), even a turn that's purely a tool
            # call with no text at all — TextFinished then arrives with
            # text="". Creating the bubble eagerly here meant a fresh empty
            # box appeared before every single tool call. Deferred to the
            # first TextDelta (or, failing that, TextFinished with actual
            # text) instead — a text-less turn now produces no bubble at
            # all, so multi-tool-call turns show only the tool rows.
            self._current_assistant_bubble = None
        elif name == "TextDelta":
            if self._current_assistant_bubble is None:
                self._current_assistant_bubble = MessageBubble(
                    "assistant", self._content, timestamp=_now_str()
                )
                self._relay_code_editor_requests(self._current_assistant_bubble)
                self._append_widget(self._current_assistant_bubble)
            self._current_assistant_bubble.append_delta(event.text)
            self._scroll_to_bottom()
        elif name == "TextFinished":
            if self._current_assistant_bubble is not None:
                self._current_assistant_bubble.set_text(event.text)
                self._last_assistant_bubble = self._current_assistant_bubble
            elif event.text:
                # No TextDelta arrived (a non-streaming provider path) but
                # there's real final text — still show it, just not an
                # empty bubble for a text-less tool-call turn.
                bubble = MessageBubble("assistant", self._content, timestamp=_now_str())
                bubble.set_text(event.text)
                self._relay_code_editor_requests(bubble)
                self._append_widget(bubble)
                self._last_assistant_bubble = bubble
            self._current_assistant_bubble = None
        elif name == "ToolCallStarted":
            row = ToolCallRow(
                call_id=event.call_id,
                tool_name=event.tool_name,
                arguments=event.arguments,
                parent=self._content,
            )
            self._tool_rows[event.call_id] = row
            group = self._ensure_tool_group()
            group.add_row(row)
            self._tool_groups[event.call_id] = group
            self._scroll_to_bottom()
        elif name == "ToolCallFinished":
            row = self._tool_rows.get(event.call_id)
            if row is not None:
                row.mark_finished(result=event.result, is_error=event.is_error)
            group = self._tool_groups.get(event.call_id)
            if group is not None:
                group.row_finished()
        elif name == "ImageArtifactCreated":
            if event.path:
                widget = InlineImageWidget(
                    path=event.path,
                    artifact_id=event.artifact_id,
                    mime_type=event.mime_type,
                    parent=self._content,
                )
                self._append_widget(widget)
        elif name == "FileArtifactCreated":
            widget = FileArtifactCard(
                path=event.path,
                artifact_id=event.artifact_id,
                mime_type=event.mime_type,
                parent=self._content,
            )
            self._relay_file_card_requests(widget)
            self._append_widget(widget)
        elif name == "RetrievalPerformed":
            row = RetrievalRow(passages_by_kb=event.passages_by_kb, parent=self._content)
            self._append_widget(row)
        elif name == "MessageFinished":
            if event.stop_reason == "length":
                notice = TruncationNotice(parent=self._content)
                notice.continue_requested.connect(self.continue_requested.emit)
                self._append_widget(notice)
        elif name == "UsageInfo":
            # Bug report: "Add time stamps to each message, may be tok/sec
            # if available and wallclock time." Attaches to the bubble that
            # just finished (TextFinished, right before this, already reset
            # _current_assistant_bubble to None — see _last_assistant_bubble's
            # docstring). A tool-call-only round has no bubble to attach to;
            # its tokens still count toward MainWindow's running-total label.
            if (
                self._last_assistant_bubble is not None
                and event.output_tokens
                and event.duration_seconds
            ):
                rate = event.output_tokens / event.duration_seconds
                meta = (
                    f"{event.output_tokens} tok · {event.duration_seconds:.1f}s · {rate:.1f} tok/s"
                )
                # B3: cache_read_input_tokens is "the savings are visible"
                # — only ever nonzero for a caching provider (Anthropic)
                # with caching actually hitting, so a non-caching turn's
                # meta line is unchanged from before.
                if event.cache_read_input_tokens:
                    meta += f" · {event.cache_read_input_tokens} cached"
                self._last_assistant_bubble.append_meta(meta)
        elif name == "SteeringMessageDelivered":
            # Rendered here, not when the user pressed Enter: the text sat
            # in a queue until the agent loop reached its next round trip,
            # and the transcript should show where it actually landed —
            # after the tool calls it did not influence, before the ones it
            # did. A plain user bubble, because that is exactly what it
            # became in the conversation.
            bubble = self.add_user_message(event.text)
            bubble.append_meta("sent while the agent was working")
        elif name == "ContextTrimmed":
            # Only when something was actually removed; a bare "still over
            # budget" notice is shown as a banner by MainWindow.
            if event.dropped_turns or event.shrunk_tool_results:
                prefix = "Context compacted" if event.summarized else "Context reduced"
                note = f"{prefix}: {event.describe(include_warning=False)}"
                self._append_widget(ContextNote(note, parent=self._content))
        elif name == "TurnNudged":
            # A user bubble, because the text is now part of the
            # conversation, marked so nobody thinks they typed it.
            bubble = self.add_user_message(event.text)
            why = NUDGE_REASONS.get(event.reason, "agent stopped mid-task")
            bubble.append_meta(f"sent automatically by AIDA — {why}")
        elif name == "AgentError":
            # "Continue" only for the one AgentError a resend actually
            # fixes — the iteration cap (aida.core.agent.AgentLoop's exact
            # message, "iteration cap reached (N)"). Every other AgentError
            # (a real provider failure, "cancelled") has no reason to
            # believe a bare retry does anything different.
            banner = ErrorBanner(
                layer=event.layer,
                message=event.message,
                detail=event.detail,
                continuable=event.message.startswith("iteration cap reached"),
                parent=self._content,
            )
            banner.continue_requested.connect(self.continue_requested.emit)
            self._append_widget(banner)

    def load_history(
        self,
        messages: Iterable[Message],
        *,
        seqs: Iterable[int | None] | None = None,
        artifacts_by_seq: dict[int, list[ArtifactRecord]] | None = None,
    ) -> None:
        """Render already-persisted messages (resume path) directly, since
        the individual streaming/tool events that originally produced them
        aren't replayed — one row per user/assistant/tool message, in
        order.

        U6: a resumed ``role="tool"`` message used to render as a full text
        bubble, which for a real analysis session (many tool calls, each
        with a sizeable JSON/text result) "replays as a wall of raw tool
        output" (bug report). It's now rendered as the same collapsed
        ``ToolCallRow`` the live path uses, just built from the persisted
        message instead of a ``ToolCallStarted``/``ToolCallFinished`` pair
        (see ``ToolCallRow.mark_historic``); the matching call's original
        arguments are recovered from the assistant message that requested
        it. A tool-call-only assistant turn (no text, only ``tool_calls``)
        produces no bubble, mirroring the live path's ``TextStarted``
        handling.

        ``seqs``/``artifacts_by_seq`` (both optional, and only ever passed
        together by ``aida.ui.qt.main_window``) let artifacts interleave
        at their original position instead of being appended after the
        whole transcript: pass each message's DB ``seq`` (same order/length
        as ``messages``, ``None`` for one AIDA never recorded) and a
        ``{seq: [ArtifactRecord, ...]}`` map: right after the message with
        a given seq is rendered, any artifacts recorded at that seq are
        appended too."""
        messages = list(messages)
        artifacts_by_seq = artifacts_by_seq or {}
        seq_iter = iter(seqs) if seqs is not None else itertools.repeat(None)

        call_arguments: dict[str, dict] = {}
        for message in messages:
            for tool_call in message.tool_calls:
                call_arguments[tool_call.id] = tool_call.arguments

        for message, seq in zip(messages, seq_iter, strict=False):
            if message.role == "system":
                continue
            if message.role == "tool":
                row = ToolCallRow(
                    call_id=message.tool_call_id or "",
                    tool_name=message.name or "tool",
                    arguments=call_arguments.get(message.tool_call_id, {}),
                    parent=self._content,
                )
                row.mark_historic(result=message.content)
                # Consecutive tool messages land in one group for free:
                # every other branch of this loop goes through
                # _append_widget, which ends the run.
                self._ensure_tool_group().add_row(row)
            elif message.role == "assistant" and not message.content and message.tool_calls:
                pass  # tool-call-only turn — nothing to show, see docstring
            else:
                bubble = MessageBubble(message.role, self._content)
                bubble.set_text(message.content or "")
                self._relay_code_editor_requests(bubble)
                self._append_widget(bubble)
            if seq is not None:
                for record in artifacts_by_seq.get(seq, []):
                    widget = self.artifact_widget_for(record)
                    if widget is not None:
                        self.add_artifact_widget(widget)

    def artifact_widget_for(self, record: ArtifactRecord) -> QWidget | None:
        """Build the widget a persisted ``ArtifactRecord`` renders as
        (``None`` for an unknown kind, or a sidecar file that's since been
        moved/deleted) — shared by ``load_history``'s interleaving above
        and ``aida.ui.qt.main_window``'s fallback for artifacts recorded
        before U6(b) added ``seq`` (those have nothing to interleave by and
        are appended after the whole transcript, same as v1)."""
        if not record.path or not Path(record.path).exists():
            return None
        if record.kind == "ImageArtifact":
            return InlineImageWidget(
                path=record.path,
                artifact_id=record.id,
                mime_type=record.mime_type or "image/png",
                parent=self._content,
            )
        if record.kind == "FileArtifact":
            card = FileArtifactCard(
                path=record.path,
                artifact_id=record.id,
                mime_type=record.mime_type,
                parent=self._content,
            )
            self._relay_file_card_requests(card)
            return card
        return None

    def clear(self) -> None:
        while self._content_layout.count() > 1:
            item = self._content_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                if isinstance(widget, MessageBubble):
                    widget.stop_pending_render()
                widget.deleteLater()
        self._current_assistant_bubble = None
        self._last_assistant_bubble = None
        self._tool_rows.clear()
        self._current_tool_group = None
        self._tool_groups.clear()


__all__ = ["ChatPanel", "ErrorBanner", "MessageBubble"]
