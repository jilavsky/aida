"""Check whether folders can be reached, off the GUI thread.

``Path.is_dir()`` on a network share that has stopped answering can block
for a long time, or until the share comes back. Called on the GUI thread
(the Folders section refreshes after every turn), that froze the window.
``FolderReachability`` runs each check on a daemon thread of its own and
reports the answer back on the GUI thread through ``checked``; until then a
caller shows what was last known.

At most one check per folder runs at a time: a hung share ties up one
thread, not one more per refresh, and a daemon thread never keeps AIDA from
quitting.
"""

from __future__ import annotations

import contextlib
import threading
from pathlib import Path

from aida.ui.qt._qt import QObject, Signal


def folder_is_unreachable(path: str) -> bool:
    """True when ``path`` names no folder that can be opened now (an
    unmounted share, a typo). A path with a ``{user}`` placeholder names a
    different folder per user and is never marked. Blocks for as long as
    the filesystem takes: call it through ``FolderReachability`` on the GUI
    thread."""
    if not path or "{" in path:
        return False
    try:
        return not Path(path).expanduser().is_dir()
    except OSError:
        return True


class FolderReachability(QObject):
    """Last known reachability of folders, refreshed in the background.

    ``request(path)`` starts a check unless one is already running for that
    path; ``checked(path, unreachable)`` is emitted on the GUI thread with
    each answer; ``known(path)`` is the last answer, or ``None`` before the
    first.
    """

    checked = Signal(str, bool)
    #: Emitted from the checking thread; Qt delivers it on the GUI thread,
    #: where this object lives (a queued connection).
    _answered = Signal(str, bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._known: dict[str, bool] = {}
        self._running: set[str] = set()
        self._answered.connect(self._on_answered)

    def known(self, path: str) -> bool | None:
        """Whether ``path`` was unreachable at its last check; ``None`` if it
        has not been checked, and ``False`` for a path that is never
        checked (empty, or with a ``{user}`` placeholder)."""
        if not path or "{" in path:
            return False
        return self._known.get(path)

    def request(self, path: str) -> None:
        """Check ``path`` in the background, unless a check of it is still
        running (a share that has stopped answering)."""
        if not path or "{" in path or path in self._running:
            return
        self._running.add(path)
        threading.Thread(
            target=self._check, args=(path,), name="aida-folder-check", daemon=True
        ).start()

    def _check(self, path: str) -> None:
        unreachable = folder_is_unreachable(path)
        # The panel may have closed while a share kept this thread waiting;
        # its answer then has nowhere to go.
        with contextlib.suppress(RuntimeError):
            self._answered.emit(path, unreachable)

    def _on_answered(self, path: str, unreachable: bool) -> None:
        self._running.discard(path)
        self._known[path] = unreachable
        self.checked.emit(path, unreachable)


__all__ = ["FolderReachability", "folder_is_unreachable"]
