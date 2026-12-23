"""File ▸ New Window: launch a second, independent AIDA GUI process.

- **Normal case (every platform, including a macOS venv or conda env)**:
  ``sys.executable -P -c "from aida.cli.__main__ import main_gui; raise
  SystemExit(main_gui())" --new-window`` — the same interpreter and
  environment this process already runs in, so a ``pip install -e .``
  checkout spawns correctly. The ``-c`` form routes through ``main_gui`` so
  a missing or broken PySide6 still produces its friendly diagnosis.
  ``-P`` keeps the current folder off the import path: ``-c`` would put it
  first, and a ``yaml.py`` in a data folder would replace the real module.
- **Inside an AIDA ``.app`` bundle on macOS**: Launch Services folds a
  second launch of a bundle into the running instance, so the bundle is
  started with ``open -n -a <bundle> --args --new-window`` instead. Only a
  bundle whose name starts with ``aida`` counts: ``sys.executable`` can sit
  inside an unrelated bundle (conda's ``python.app``, a framework
  ``Python.app``), and ``open -n`` on that would start a bare Python.

The child is always told ``--new-window``: it places itself at 75% of the
screen instead of the saved geometry (which would land it exactly on top of
this window) and never writes geometry back to ``config.yaml`` — see
``aida.ui.qt.window_state.apply_new_window_geometry``. Shared state
(``~/.aida``) needs no special handling: the SQLite database is WAL-mode and
config writes go through ``aida.core.proc_lock``.

Kept free of Qt so it is unit-testable without a display.
"""

from __future__ import annotations

import os
import subprocess
import sys

#: The flag the spawned process is started with (hidden from ``--help``;
#: see aida.ui.qt.app._build_parser).
NEW_WINDOW_FLAG = "--new-window"


def find_app_bundle(start: str | None = None) -> str | None:
    """The AIDA ``.app`` bundle directory containing ``start`` (default
    ``sys.executable``), or ``None`` when not running inside one.

    Walks up to the first path component ending in ``.app`` and accepts it
    only if its name starts with ``aida`` (case-insensitive); any other
    bundle (``python.app``, ``Python.app``) returns ``None``.
    """
    path = os.path.abspath(start or sys.executable)
    while path and path != os.path.dirname(path):
        name = os.path.basename(path)
        if name.lower().endswith(".app"):
            return path if name.lower().startswith("aida") else None
        path = os.path.dirname(path)
    return None


def new_window_command() -> list[str]:
    """The command line that starts one extra AIDA GUI instance."""
    if sys.platform == "darwin":
        bundle = find_app_bundle()
        if bundle is not None:
            # -n: launch even though an instance of this bundle is running.
            return ["open", "-n", "-a", bundle, "--args", NEW_WINDOW_FLAG]
    return [
        sys.executable,
        "-P",
        "-c",
        "from aida.cli.__main__ import main_gui; raise SystemExit(main_gui())",
        NEW_WINDOW_FLAG,
    ]


def spawn_new_window() -> str | None:
    """Start a second AIDA GUI window; returns ``None`` on success or an
    error message for the caller to show the user. Never raises."""
    command = new_window_command()
    kwargs = {}
    if sys.platform != "win32":
        # Own session: closing the terminal that started this AIDA (dev
        # runs) does not take the new window with it.
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen(command, **kwargs)
    except OSError as exc:
        return f"Could not start a new AIDA window: {exc}"
    return None


__all__ = ["NEW_WINDOW_FLAG", "find_app_bundle", "new_window_command", "spawn_new_window"]
