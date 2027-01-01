"""Moving things out of and into AIDA from the main window: a setup bundle
(File → Export/Import Setup…) and a conversation's transcript (Export
Conversation As…). The dialogs and the file writes live here; the window
decides what to redraw afterwards."""

from __future__ import annotations

from pathlib import Path

from aida.config.paths import ensure_records_dir
from aida.persistence.recorder import ConversationRecorder
from aida.persistence.store import ConversationStore
from aida.ui.qt._qt import QDialog, QMessageBox, QWidget
from aida.ui.qt.rich_text import plain_text_html


def export_setup(parent: QWidget) -> None:
    """Export Setup…: write a bundle of this machine's setup and report it."""
    from aida.portability import export_bundle, format_export
    from aida.ui.qt.portability_dialog import BundleReportDialog, ExportSetupDialog

    dialog = ExportSetupDialog(parent, default_dir=Path.home())
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    destination = dialog.destination()
    try:
        result = export_bundle(destination, include_personal=dialog.include_personal())
    except OSError as exc:
        QMessageBox.warning(
            parent, "Export Setup", plain_text_html(f"Could not write {destination}:\n{exc}")
        )
        return
    BundleReportDialog("Setup Exported", format_export(result), parent).exec()


def import_setup(parent: QWidget) -> str | None:
    """Import Setup…: apply a bundle. Returns the report to show once the
    window has taken in the rewritten config files, or None when nothing
    was imported (cancelled, or failed and said so)."""
    from aida.portability import BundleError, format_import, import_bundle
    from aida.ui.qt.portability_dialog import ImportSetupDialog

    dialog = ImportSetupDialog(parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    source = dialog.source()
    if not source.name:
        return None
    try:
        report = import_bundle(
            source,
            conflict=dialog.conflict(),
            apply_app_settings=dialog.apply_app_settings(),
            select=dialog.selection(),
            path_overrides=dialog.path_overrides(),
        )
    except (BundleError, OSError) as exc:
        QMessageBox.warning(parent, "Import Setup", plain_text_html(str(exc)))
        return None
    return format_import(report)


def prompt_export_destination(
    parent: QWidget, *, records_dir: str | None, tool_result_mode: str
) -> tuple[str, str] | None:
    """The dialog half of both Export Conversation entry points: returns
    ``(destination, tool_result_mode)``, or None if cancelled or no
    destination was given.

    Shared because only the write differs: the active conversation's
    recorder belongs to the bridge's loop thread, which owns its SQLite
    connection (``ChatBridge.export_conversation``), while a past one gets a
    recorder of its own (``export_past_conversation``).
    """
    from aida.ui.qt.export_conversation_dialog import ExportConversationDialog

    dialog = ExportConversationDialog(
        default_destination=str(ensure_records_dir(records_dir)),
        default_tool_result_mode=tool_result_mode,
        parent=parent,
    )
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    destination = dialog.destination()
    if not destination:
        QMessageBox.warning(parent, "Export Conversation", "Choose a destination folder.")
        return None
    return destination, dialog.tool_result_mode()


def export_past_conversation(
    parent: QWidget, conversation_id: str, *, records_dir: str | None, tool_result_mode: str
) -> None:
    """The sidebar's Export… for a conversation that is not open: a
    ``resume=True`` recorder built only to reach ``export_transcript_to``,
    as ``aida conversations export`` does. It never opens the chat, and its
    database connection is made and used here on the Qt thread only."""
    from aida.artifacts.store import ArtifactStore
    from aida.persistence.recorder import ConversationNotFoundError

    prompt = prompt_export_destination(
        parent, records_dir=records_dir, tool_result_mode=tool_result_mode
    )
    if prompt is None:
        return
    destination, mode = prompt
    with ConversationStore() as store:
        try:
            recorder = ConversationRecorder(
                store,
                ArtifactStore(),
                ensure_records_dir(records_dir),
                conversation_id=conversation_id,
                resume=True,
                transcript_tool_results=tool_result_mode,
            )
        except ConversationNotFoundError as exc:
            QMessageBox.warning(parent, "Export Conversation", plain_text_html(str(exc)))
            return
        try:
            path = recorder.export_transcript_to(Path(destination), tool_result_mode=mode)
        except OSError as exc:
            QMessageBox.warning(
                parent,
                "Export Conversation",
                plain_text_html(f"Could not write to {destination}:\n{exc}"),
            )
            return
    QMessageBox.information(
        parent, "Conversation Exported", plain_text_html(f"Exported transcript to:\n{path}")
    )


__all__ = [
    "export_past_conversation",
    "export_setup",
    "import_setup",
    "prompt_export_destination",
]
