"""The confirmation AIDA shows before an action the safety rules gate:
a file write or delete, a script, a shell command, a page fetch, an MCP
tool marked "confirm before run".

A shell command shows the command in fixed-width text with its folder and
why it asks; in a workspace chat it also offers Always Allow…, which adds
an editable pattern to the workspace's allowed commands (cancelling that
shows the confirmation again). Not for a command run outside the
workspace's folders, or one naming a path outside them: no pattern stops
those from asking. The remember button appears only for a request that
can be remembered (``REMEMBERABLE_ACTIONS``; never ``fetch_url``). An MCP
tool call with its arguments gets ``ToolCallConfirmDialog``.
"""

from __future__ import annotations

import html
from collections.abc import Callable

from aida.core.confirmation import REMEMBERABLE_ACTIONS, ConfirmAnswer, ConfirmationRequest
from aida.ui.qt._qt import QInputDialog, QMessageBox, Qt, QWidget
from aida.ui.qt.rich_text import plain_text_html
from aida.ui.qt.tool_confirm_dialog import ToolCallConfirmDialog
from aida.workspace.command_allowlist import suggest_pattern, wildcard_pattern_warning

#: Why a shell command asks, by ``ConfirmationRequest.reason``.
COMMAND_REASON_TEXT = {
    "outside_folders": "The folder is outside the workspace's folders, so this always asks.",
    "not_allowed": "The command is not on the workspace's allowed commands.",
    "path_outside": (
        "The command is allowed, but it names a path outside the workspace's folders, so "
        "this always asks. To stop it asking, add that folder to the workspace's folders."
    ),
}


def command_confirmation_html(request) -> str:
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


def ask_confirmation(
    parent: QWidget,
    request: ConfirmationRequest,
    *,
    workspace_name: str | None,
    always_allow: Callable[[str], None],
) -> ConfirmAnswer:
    """Ask about ``request`` and return the answer.

    Args:
        parent: The window the dialog belongs to.
        request: What is asked about.
        workspace_name: The chat's workspace; None (no workspace) offers no
            Always Allow….
        always_allow: Adds a pattern to the workspace's allowed commands,
            after Always Allow… (the command then runs this once).
    """
    if request.action == "tool_call" and request.arguments is not None:
        # A tool marked "confirm before run": its arguments, one per row.
        return ToolCallConfirmDialog(
            request,
            rememberable=request.remember_scope is not None
            and request.action in REMEMBERABLE_ACTIONS,
            parent=parent,
        ).ask()
    is_command = request.action == "execute"
    while True:
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Question)
        if is_command:
            box.setWindowTitle("Run Command?")
            box.setTextFormat(Qt.TextFormat.RichText)
            box.setText(command_confirmation_html(request))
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
            and workspace_name is not None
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
            pattern = ask_always_allow_pattern(parent, request.path, workspace_name or "")
            if pattern is None:
                continue  # cancelled: ask the original question again
            always_allow(pattern)
            return ConfirmAnswer.ALLOW_ONCE
        if remember_button is not None and clicked is remember_button:
            return ConfirmAnswer.ALLOW_FOR_CHAT
        if clicked is allow_button:
            return ConfirmAnswer.ALLOW_ONCE
        return ConfirmAnswer.DENY


def ask_always_allow_pattern(parent: QWidget, command: str, workspace_name: str) -> str | None:
    """The pattern to add for ``command``, edited by the user, or None when
    they cancel. A broad pattern (``python *``) is warned about first."""
    pattern = suggest_pattern(command)
    while True:
        pattern, ok = QInputDialog.getText(
            parent,
            "Always Allow Command",
            f"Add this pattern to the allowed commands of workspace {workspace_name}.\n"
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
            parent,
            "Broad Command Pattern",
            plain_text_html(f"{warning}\n\nAllow it anyway?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            return pattern
        # No: back to the pattern box, to narrow it.


__all__ = [
    "COMMAND_REASON_TEXT",
    "ask_always_allow_pattern",
    "ask_confirmation",
    "command_confirmation_html",
]
