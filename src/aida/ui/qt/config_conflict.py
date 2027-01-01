"""Shared GUI handling for ``aida.config.settings.ConfigConflictError``
(PLAN.md's "two AIDA instances sharing ``~/.aida``" gap): a dialog that
holds a config file open in memory for a while — the real collision window,
unlike a CLI command's short load-mutate-save-exit — should tell the user
another AIDA window changed the file instead of silently overwriting their
edit. Kept out of ``aida.config.settings`` itself since that module is core
config and must stay Qt-free (PLAN.md §3 layering)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from aida.config.settings import ConfigConflictError, ConfigFileError, Settings
from aida.config.store import describe_conflict, store_for
from aida.core.proc_lock import ConfigLockTimeoutError
from aida.ui.qt._qt import QMessageBox, Qt, QWidget
from aida.ui.qt.rich_text import plain_text_html

T = TypeVar("T")


def save_or_warn_conflict(parent: QWidget, save: Callable[[], T]) -> T | None:
    """Runs ``save`` (a zero-arg closure over the real ``save_*_config``
    call); on ``ConfigConflictError`` shows an explanatory message instead of
    letting the exception propagate, and returns ``None`` so the caller can
    tell "conflict, don't proceed" apart from a real result (e.g. the
    ``Path`` every ``save_*_config`` returns, which is always truthy)."""
    try:
        return save()
    except ConfigConflictError:
        QMessageBox.warning(
            parent,
            "Changed by Another AIDA Window",
            "This file was changed by another AIDA window since this dialog "
            "was opened. Close and reopen the dialog to see the latest "
            "version, then reapply your change.",
        )
        return None


def save_config(parent: QWidget, settings: Settings, key: str) -> bool:
    """Save ``settings.<key>``, as edited in a dialog, through its
    ``ConfigStore``: merged with what other AIDA windows saved since it was
    loaded. A field changed both here and elsewhere is asked about (keep
    mine, keep theirs, or cancel, which drops this dialog's unsaved edit).
    Returns whether the change was saved; a dialog redraws its list either
    way, from ``settings.<key>``."""
    store = store_for(settings)
    try:
        result = store.save(key)
        if not result.saved:
            prefer = _ask_which_to_keep(parent, result.conflicts)
            if prefer is None:
                store.revert(key)
                return False
            result = store.save(key, prefer=prefer)
    except (ConfigFileError, ConfigLockTimeoutError, OSError) as exc:
        QMessageBox.warning(
            parent, "Not Saved", plain_text_html(f"The change could not be saved:\n\n{exc}")
        )
        return False
    return result.saved


def _ask_which_to_keep(parent: QWidget, conflicts: list[str]) -> str | None:
    """``"mine"``, ``"theirs"``, or None to cancel."""
    shown = [describe_conflict(path) for path in conflicts[:10]]
    more = f"\n  … and {len(conflicts) - 10} more" if len(conflicts) > 10 else ""
    box = QMessageBox(parent)
    box.setWindowTitle("Changed in Another Window")
    box.setIcon(QMessageBox.Icon.Question)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(
        "Another AIDA window saved a different value for:\n\n"
        + "\n".join(f"  {line}" for line in shown)
        + more
        + "\n\nEverything else from both windows is kept. Which value do you want here?"
    )
    mine = box.addButton("Keep Mine", QMessageBox.ButtonRole.AcceptRole)
    theirs = box.addButton("Keep the Other Window's", QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(mine)
    box.exec()
    clicked = box.clickedButton()
    if clicked is mine:
        return "mine"
    if clicked is theirs:
        return "theirs"
    return None


def used_by_text(references: list) -> str:
    """For a Remove question: what still names the thing, or ``""``."""
    if not references:
        return ""
    shown = [f"  {ref}" for ref in references[:12]]
    if len(references) > 12:
        shown.append(f"  … and {len(references) - 12} more")
    return "\n\nStill used by:\n" + "\n".join(shown) + "\n\nThey will need another one."


def show_rename_result(parent: QWidget, title: str, old: str, new: str, result) -> None:
    """After a rename (``aida.core.renames.RenameResult``): a warning naming
    any file that could not be updated, else a note of the references that
    were, when there were any."""
    if result.failed:
        QMessageBox.warning(
            parent,
            title,
            plain_text_html(
                f"Renamed {old!r} to {new!r}, but these could not be updated and still use "
                "the old name:\n\n" + "\n".join(f"  {line}" for line in result.failed)
            ),
        )
    elif result.references:
        shown = [f"  {ref}" for ref in result.references[:12]]
        if len(result.references) > 12:
            shown.append(f"  … and {len(result.references) - 12} more")
        QMessageBox.information(
            parent,
            title,
            plain_text_html(f"Renamed {old!r} to {new!r}. Also updated:\n\n" + "\n".join(shown)),
        )
