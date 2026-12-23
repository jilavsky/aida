"""Persisted window geometry + font size (Phase 5).

The actual storage is ``aida.config.settings.AppConfig`` — read/written via
the same ``load_app_config``/``save_app_config`` every other config value
uses. This module is only the Qt-specific glue: apply a loaded
``AppConfig`` to a live window/application, and capture a live window's
current geometry back into one before saving.
"""

from __future__ import annotations

from collections.abc import Callable

from aida.config.settings import AppConfig
from aida.ui.qt._qt import QApplication, QDialog, QMainWindow, QPoint, QSize

DEFAULT_WINDOW_SIZE = QSize(1100, 800)

#: Fraction of the primary screen's usable area a --new-window instance
#: occupies. Below 1.0 so the window underneath stays visible: File ▸ New
#: Window exists so two conversations can be watched side by side.
NEW_WINDOW_FRACTION = 0.75

#: Offset, in pixels, of a --new-window instance from the top-left corner of
#: the screen's usable area.
NEW_WINDOW_OFFSET_PX = 80

#: Smallest size a --new-window instance is given on a small screen.
NEW_WINDOW_MIN_SIZE = QSize(640, 480)


def apply_window_state(window: QMainWindow, app_config: AppConfig) -> None:
    """Restore a previously-saved size/position, or fall back to a sane
    default size and let Qt/the window manager place the window (first run,
    or a saved position that no longer matches any connected monitor —
    nothing here validates that the saved position is still on-screen;
    every desktop window manager already handles an off-screen window
    reasonably, and guessing at "still visible" here would just be another
    way to get it wrong)."""
    width = app_config.window_width or DEFAULT_WINDOW_SIZE.width()
    height = app_config.window_height or DEFAULT_WINDOW_SIZE.height()
    window.resize(QSize(width, height))
    if app_config.window_x is not None and app_config.window_y is not None:
        window.move(QPoint(app_config.window_x, app_config.window_y))


def apply_new_window_geometry(window: QMainWindow) -> None:
    """Size and place a window opened via File ▸ New Window.

    The window is :data:`NEW_WINDOW_FRACTION` of the primary screen's usable
    area, :data:`NEW_WINDOW_OFFSET_PX` in from its top-left corner — never
    the saved geometry, which would land it exactly on top of the window
    that spawned it. Every new window opens in the same place.

    Placement only: nothing is written to ``AppConfig``, because the saved
    geometry belongs to the primary window.
    """
    screen = QApplication.primaryScreen()
    if screen is None:
        window.resize(DEFAULT_WINDOW_SIZE)
        return
    available = screen.availableGeometry()
    width = max(NEW_WINDOW_MIN_SIZE.width(), int(available.width() * NEW_WINDOW_FRACTION))
    height = max(NEW_WINDOW_MIN_SIZE.height(), int(available.height() * NEW_WINDOW_FRACTION))
    window.resize(width, height)
    window.move(
        QPoint(available.left() + NEW_WINDOW_OFFSET_PX, available.top() + NEW_WINDOW_OFFSET_PX)
    )


def capture_window_state(window: QMainWindow, app_config: AppConfig) -> AppConfig:
    """Mutate and return ``app_config`` with the window's current geometry —
    call right before ``save_app_config`` on close."""
    geometry = window.geometry()
    app_config.window_width = geometry.width()
    app_config.window_height = geometry.height()
    app_config.window_x = geometry.x()
    app_config.window_y = geometry.y()
    return app_config


def apply_font_size(app: QApplication, app_config: AppConfig) -> None:
    """Set the application-wide default font's point size from config. Any
    widget created after this reflects it immediately; widgets that
    override their own font explicitly are unaffected, same as any Qt app."""
    font = app.font()
    font.setPointSize(app_config.font_size)
    app.setFont(font)


#: Largest fraction of the screen's usable area a remembered dialog size is
#: allowed to fill, so a size saved on a big monitor still fits a laptop.
DIALOG_MAX_SCREEN_FRACTION = 0.95


class DialogSizeMemory:
    """Opens each configuration dialog at the size it last closed at.

    Dialogs call :func:`remember_dialog_size` at the end of ``__init__``;
    ``MainWindow`` connects the store with :meth:`attach`, so no dialog
    touches config itself. Keys are dialog class names. Until attached (in
    tests, or a dialog opened before the window exists) dialogs simply open
    at their default size and nothing is recorded.
    """

    def __init__(self) -> None:
        self._get_sizes: Callable[[], dict[str, list[int]]] | None = None
        self._on_change: Callable[[str, list[int]], None] | None = None

    def attach(
        self,
        get_sizes: Callable[[], dict[str, list[int]]],
        on_change: Callable[[str, list[int]], None],
    ) -> None:
        """Connect the store: ``get_sizes`` returns the live mapping (read on
        every use, so a reloaded config is honoured) and ``on_change(key,
        size)`` is called after a dialog closes at a new size, which is
        already in the mapping by then. It runs while the dialog is closing,
        before the code that opened it has saved anything, so it must not
        write config at once (``MainWindow`` defers the write)."""
        self._get_sizes = get_sizes
        self._on_change = on_change

    def detach(self) -> None:
        self._get_sizes = None
        self._on_change = None

    def apply(self, dialog: QDialog, default: QSize) -> None:
        key = type(dialog).__name__
        saved = self._get_sizes().get(key) if self._get_sizes is not None else None
        if saved and len(saved) == 2 and all(value > 0 for value in saved):
            size = QSize(saved[0], saved[1])
        else:
            size = default
        dialog.resize(_fit_to_screen(dialog, size))
        dialog.finished.connect(lambda _result, d=dialog, k=key: self._record(k, d))

    def _record(self, key: str, dialog: QDialog) -> None:
        if self._get_sizes is None:
            return
        sizes = self._get_sizes()
        size = [dialog.width(), dialog.height()]
        if sizes.get(key) == size:
            return
        sizes[key] = size
        if self._on_change is not None:
            self._on_change(key, size)


def _fit_to_screen(dialog: QDialog, size: QSize) -> QSize:
    screen = dialog.screen() or QApplication.primaryScreen()
    if screen is None:
        return size
    available = screen.availableGeometry()
    return QSize(
        min(size.width(), int(available.width() * DIALOG_MAX_SCREEN_FRACTION)),
        min(size.height(), int(available.height() * DIALOG_MAX_SCREEN_FRACTION)),
    )


#: The one store every dialog uses; ``MainWindow`` attaches it to config.
dialog_sizes = DialogSizeMemory()


def remember_dialog_size(dialog: QDialog, width: int, height: int | None = None) -> None:
    """Size ``dialog`` as it was last closed, or ``width`` x ``height`` the
    first time, and record its size when it closes.

    Call at the end of ``__init__``. ``height=None`` keeps the height the
    dialog's contents ask for, for forms that only need to be wider.
    """
    if height is None:
        height = dialog.sizeHint().height()
    dialog_sizes.apply(dialog, QSize(width, height))


__all__ = [
    "DEFAULT_WINDOW_SIZE",
    "DIALOG_MAX_SCREEN_FRACTION",
    "DialogSizeMemory",
    "NEW_WINDOW_FRACTION",
    "NEW_WINDOW_MIN_SIZE",
    "NEW_WINDOW_OFFSET_PX",
    "apply_font_size",
    "apply_new_window_geometry",
    "apply_window_state",
    "capture_window_state",
    "dialog_sizes",
    "remember_dialog_size",
]
