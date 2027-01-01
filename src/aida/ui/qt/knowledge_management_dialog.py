"""``KnowledgeManagementDialog`` (Phase 8, planning/completed/phase08_rag.md): add/
edit/remove RAG knowledge bases and rebuild/update their indexes, entirely
from the GUI, no manual ``knowledge.yaml`` editing.

Structural precedent: mirrors ``aida.ui.qt.mcp_management_dialog``'s split
between config CRUD (persisted here, directly, the moment it happens — same
"no deferred Save to Workspace step" reasoning) and live actions (build/
update) that go through ``ChatBridge`` so a real embedding pass never blocks
the Qt thread. ``KnowledgeBaseFormDialog`` mirrors ``ServerFormDialog``'s
self-contained ``QFormLayout`` + ``QDialogButtonBox`` shape; source folders
use a one-per-line ``QPlainTextEdit`` (``ServerFormDialog``'s own
convention for its ``args`` field) rather than reusing
``aida.ui.qt.selectors.FolderDisplay`` — that widget is tightly coupled to
the *active chat session's* workspace state (its Remove/Change buttons
mutate live session folders and its own "Save to Workspace" signal), not a
generic reusable folder-list editor for arbitrary config.
"""

from __future__ import annotations

import contextlib

from aida.config.paths import knowledge_config_path, knowledge_db_path
from aida.config.settings import (
    KnowledgeBaseConfig,
    Settings,
    config_mtime,
    load_knowledge_config,
    reload_for_editing,
    save_knowledge_config,
)
from aida.knowledge.rag import index as kb_index
from aida.knowledge.rag.ingest import IngestResult, normalize_source_folder
from aida.ui.qt._qt import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    Qt,
    QVBoxLayout,
    QWidget,
)
from aida.ui.qt.config_conflict import save_or_warn_conflict
from aida.ui.qt.forms import form_layout
from aida.ui.qt.path_list import PathListEdit
from aida.ui.qt.rich_text import plain_text_html
from aida.ui.qt.window_state import remember_dialog_size


def chunk_count_for(name: str) -> int:
    """Chunks in knowledge base ``name``'s index (0 before its first build)."""
    conn = kb_index.connect(knowledge_db_path(name))
    try:
        return kb_index.chunk_count(conn)
    finally:
        conn.close()


def ingest_embedding_profile(settings: Settings, kb: KnowledgeBaseConfig):
    """The embedding profile to build ``kb`` with, or why it can't be built.

    Returns:
        ``(profile, None)``, or ``(None, (title, message))`` for a knowledge
        base with no or an unknown embedding profile.
    """
    if not kb.embedding_profile:
        return None, (
            "No Embedding Profile",
            f"Knowledge base {kb.name!r} has no embedding_profile configured.",
        )
    profile = settings.providers.embedding_profiles.get(kb.embedding_profile)
    if profile is None:
        return None, (
            "Unknown Embedding Profile",
            f"Knowledge base {kb.name!r} references unknown embedding profile "
            f"{kb.embedding_profile!r}.",
        )
    return profile, None


def ingest_summary(name: str, result: IngestResult) -> str:
    """One line saying what a build or update pass did."""
    return (
        f"{name}: added {len(result.added_files)}, updated {len(result.updated_files)}, "
        f"removed {len(result.removed_files)}, skipped {len(result.skipped_files)} "
        f"({result.chunk_count} chunk(s) written this pass)"
    )


def ingest_warnings(name: str, result: IngestResult) -> list[tuple[str, str]]:
    """``(title, message)`` for each thing about a pass the user must hear.

    Files kept without a re-check are still indexed and searchable: their
    source folder could not be enumerated, so nothing confirmed whether they
    still exist, and ingest keeps them rather than pruning (an unplugged
    drive used to erase a whole source's cache). A missing source folder
    used to fail with nothing but "added 0".
    """
    warnings: list[tuple[str, str]] = []
    if result.unverified_files:
        warnings.append(
            (
                "Some Indexed Files Could Not Be Re-checked",
                f"{name}: {len(result.unverified_files)} indexed file(s) were kept without "
                "being re-checked because their source folder was unavailable during this "
                "pass. They are still searchable, but may be out of date:\n\n"
                + "\n".join(result.unverified_files[:20])
                + ("\n…" if len(result.unverified_files) > 20 else ""),
            )
        )
    if result.missing_folders:
        warnings.append(
            (
                "Source Folder Not Found",
                f"{name}: the following source folder(s) don't exist — nothing was indexed "
                "from them:\n\n" + "\n".join(result.missing_folders),
            )
        )
    if result.unreadable_folders:
        warnings.append(
            (
                "Some Folders Could Not Be Read",
                f"{name}: AIDA may not list these folders (check their permissions). Files "
                "already indexed from them were kept; new files in them were not found:\n\n"
                + "\n".join(result.unreadable_folders[:20])
                + ("\n…" if len(result.unreadable_folders) > 20 else ""),
            )
        )
    if result.index_rebuilt:
        warnings.append(
            (
                "Knowledge Base Index Rebuilt",
                f"{name}: the index had been built with a different embedding profile, model "
                "or chunk settings, so a new one was built from the files that could be read "
                "and replaced the old one once it was complete.",
            )
        )
    return warnings


# --- Add/Edit knowledge base sub-dialog --------------------------------------


class KnowledgeBaseFormDialog(QDialog):
    """Add (``kb=None``) or edit (``kb`` given) one knowledge base."""

    def __init__(
        self,
        *,
        kb: KnowledgeBaseConfig | None = None,
        embedding_profile_names: list[str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._is_edit = kb is not None
        self.setWindowTitle("Edit Knowledge Base" if self._is_edit else "Add Knowledge Base")

        layout = QVBoxLayout(self)
        form = form_layout()

        self._name_edit = QLineEdit(kb.name if kb else "", self)
        self._name_edit.setReadOnly(self._is_edit)  # name is the identity; not renameable in-place
        form.addRow("Name:", self._name_edit)

        self._folders_edit = PathListEdit(
            list(kb.source_folders) if kb else [], allow_files=True, parent=self
        )
        self._folders_edit.setToolTip(
            "Folders or individual files to index — an Obsidian vault is just a folder of .md files."
        )
        form.addRow("Source folders:", self._folders_edit)

        self._profile_combo = QComboBox(self)
        self._profile_combo.addItems(embedding_profile_names)
        if kb and kb.embedding_profile:
            index = self._profile_combo.findText(kb.embedding_profile)
            if index >= 0:
                self._profile_combo.setCurrentIndex(index)
        form.addRow("Embedding profile:", self._profile_combo)

        self._chunk_size_spin = QSpinBox(self)
        self._chunk_size_spin.setRange(100, 100_000)
        self._chunk_size_spin.setValue(kb.chunk_size if kb else 1000)
        form.addRow("Chunk size:", self._chunk_size_spin)

        # Overlap must stay strictly below chunk size: chunking advances by
        # (chunk_size - overlap) characters per piece, so an equal-or-larger
        # overlap never advances and spins forever, eating memory — and
        # since ingest runs on the shared AsyncLoopThread, it takes the chat
        # session down with it. These two spin boxes were independently
        # ranged before (size down to 100, overlap up to 100,000), so that
        # state was two clicks away. Capping overlap against the current
        # chunk size makes it unreachable from this dialog rather than
        # merely warned about on OK.
        self._chunk_overlap_spin = QSpinBox(self)
        self._chunk_overlap_spin.setRange(0, self._chunk_size_spin.value() - 1)
        self._chunk_overlap_spin.setValue(kb.chunk_overlap if kb else 150)
        self._chunk_size_spin.valueChanged.connect(self._on_chunk_size_changed)
        form.addRow("Chunk overlap:", self._chunk_overlap_spin)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        remember_dialog_size(self, 680)

    def _on_chunk_size_changed(self, value: int) -> None:
        """Keep the overlap cap in step with the chunk size — see where the
        two spin boxes are built for why the relationship is enforced
        rather than validated."""
        self._chunk_overlap_spin.setMaximum(max(0, value - 1))

    def _on_accept(self) -> None:
        if not self._name_edit.text().strip():
            QMessageBox.warning(self, "Name Required", "A knowledge base needs a name.")
            return
        if not self._profile_combo.currentText():
            QMessageBox.warning(
                self,
                "Embedding Profile Required",
                "Configure an embedding profile first (Providers… dialog).",
            )
            return
        self.accept()

    def result_config(self) -> KnowledgeBaseConfig:
        # Bug report: a folder path pasted from a file manager's "Copy as
        # URI" action (e.g. Obsidian) comes through as `file:///...`, which
        # silently failed to resolve as a directory at ingest time with no
        # error anywhere. Normalizing here means a saved config always
        # holds a plain path — the "Details" panel and knowledge.yaml both
        # show something a user recognizes, not a raw URI.
        source_folders = [normalize_source_folder(path) for path in self._folders_edit.paths()]
        return KnowledgeBaseConfig(
            name=self._name_edit.text().strip(),
            source_folders=source_folders,
            embedding_profile=self._profile_combo.currentText() or None,
            chunk_size=self._chunk_size_spin.value(),
            chunk_overlap=self._chunk_overlap_spin.value(),
        )


# --- Main dialog ---------------------------------------------------------


class KnowledgeManagementDialog(QDialog):
    def __init__(self, settings: Settings, bridge, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Knowledge Bases")
        remember_dialog_size(self, 820, 540)
        self._settings = settings
        # Starts from knowledge.yaml as saved now, not this window's copy.
        self._settings.knowledge, self._knowledge_mtime = reload_for_editing(
            knowledge_config_path(), load_knowledge_config, settings.knowledge
        )
        self._bridge = bridge

        outer = QHBoxLayout(self)

        left = QVBoxLayout()
        self._kb_list = QListWidget(self)
        self._kb_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._kb_list.currentItemChanged.connect(lambda *_: self._refresh_detail())
        left.addWidget(self._kb_list)

        buttons_col = QVBoxLayout()
        for label, handler in [
            ("Add…", self._on_add),
            ("Edit…", self._on_edit),
            ("Remove…", self._on_remove),
            ("Rebuild", self._on_rebuild),
            ("Update", self._on_update),
        ]:
            button = QPushButton(label, self)
            button.clicked.connect(handler)
            buttons_col.addWidget(button)
        buttons_col.addStretch(1)
        left.addLayout(buttons_col)
        outer.addLayout(left, stretch=1)

        right = QVBoxLayout()
        details_box = QGroupBox("Details", self)
        details_layout = QVBoxLayout(details_box)
        self._details_label = QLabel(self)
        self._details_label.setWordWrap(True)
        self._details_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details_layout.addWidget(self._details_label)
        details_layout.addStretch(1)
        right.addWidget(details_box, stretch=1)

        status_row = QHBoxLayout()
        self._status_label = QLabel(self)
        self._status_label.setWordWrap(True)
        self._status_label.setTextFormat(Qt.TextFormat.PlainText)  # file names, errors
        status_row.addWidget(self._status_label, stretch=1)
        self._cancel_button = QPushButton("Cancel", self)
        self._cancel_button.setToolTip(
            "Stop the build. Files already indexed stay indexed; Update carries on from there."
        )
        self._cancel_button.clicked.connect(self._on_cancel)
        self._cancel_button.setVisible(False)
        status_row.addWidget(self._cancel_button)
        right.addLayout(status_row)

        outer.addLayout(right, stretch=2)

        #: The knowledge base this dialog is building, and what the status
        #: line says about it. A build of another knowledge base (started
        #: from the main window's panel) is reported there, not here.
        self._building: str | None = None
        self._busy_text = ""
        if self._bridge is not None:
            for signal, slot in self._bridge_connections():
                signal.connect(slot)

        self._refresh_kb_list()

    def _bridge_connections(self) -> list:
        """The bridge signals this dialog listens to. Progress and cancel
        are optional, so a bridge without them (a test double) still works."""
        connections = [
            (self._bridge.kb_ingest_finished, self._on_ingest_finished),
            (self._bridge.kb_ingest_failed, self._on_ingest_failed),
        ]
        progress = getattr(self._bridge, "kb_ingest_progress", None)
        if progress is not None:
            connections.append((progress, self._on_ingest_progress))
        cancelled = getattr(self._bridge, "kb_ingest_cancelled", None)
        if cancelled is not None:
            connections.append((cancelled, self._on_ingest_cancelled))
        return connections

    def done(self, result: int) -> None:
        """Disconnect from ``self._bridge`` before closing — same leaked-
        connection fix as ``McpManagementDialog.done`` (see its docstring):
        without this, reopening this dialog N times and then rebuilding
        once would pop N status updates from N still-connected, already-
        closed instances."""
        if self._bridge is not None:
            for signal, slot in self._bridge_connections():
                with contextlib.suppress(TypeError, RuntimeError):
                    signal.disconnect(slot)
        super().done(result)

    # --- rendering -----------------------------------------------------------

    def _configs(self) -> dict[str, KnowledgeBaseConfig]:
        return self._settings.knowledge.knowledge_bases

    def _save_knowledge_config(self) -> bool:
        """Saves ``self._settings.knowledge``, warning (rather than
        silently overwriting) if another AIDA window changed
        ``knowledge.yaml`` since this dialog opened. On conflict, the
        pending in-memory edit is discarded and replaced with what's
        actually on disk. Returns whether the save actually happened;
        ``_refresh_kb_list()`` is always safe to call afterward."""
        result = save_or_warn_conflict(
            self,
            lambda: save_knowledge_config(
                self._settings.knowledge, expected_mtime=self._knowledge_mtime
            ),
        )
        if result is None:
            self._settings.knowledge = load_knowledge_config()
            self._knowledge_mtime = config_mtime(knowledge_config_path())
            return False
        self._knowledge_mtime = config_mtime(knowledge_config_path())
        return True

    def _selected_name(self) -> str | None:
        item = self._kb_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _refresh_kb_list(self) -> None:
        previous = self._selected_name()
        self._kb_list.clear()
        for name in sorted(self._configs(), key=str.casefold):
            count = chunk_count_for(name)
            item = QListWidgetItem(f"{name}  ({count} chunk(s))", self._kb_list)
            item.setData(Qt.ItemDataRole.UserRole, name)
            if name == previous:
                self._kb_list.setCurrentItem(item)
        if self._kb_list.currentItem() is None and self._kb_list.count():
            self._kb_list.setCurrentRow(0)
        self._refresh_detail()

    def _refresh_detail(self) -> None:
        name = self._selected_name()
        kb = self._configs().get(name) if name else None
        if kb is None:
            self._details_label.setText("(no knowledge base selected)")
            return
        detail_lines = [
            f"name: {kb.name}",
            f"source_folders: {', '.join(kb.source_folders) or '(none)'}",
            f"embedding_profile: {kb.embedding_profile or '(none)'}",
            f"chunk_size: {kb.chunk_size}",
            f"chunk_overlap: {kb.chunk_overlap}",
            f"indexed chunks: {chunk_count_for(kb.name)}",
        ]
        self._details_label.setText("\n".join(detail_lines))

    # --- add/edit/remove ---------------------------------------------------

    def _embedding_profile_names(self) -> list[str]:
        return sorted(self._settings.providers.embedding_profiles, key=str.casefold)

    def _on_add(self) -> None:
        if not self._embedding_profile_names():
            # U2 fixed the actual dead end this used to be ("Configure an
            # embedding profile in providers.yaml first" — with no GUI path
            # to do that): offer to open the new Providers… dialog right
            # here instead of sending the user to a text editor.
            answer = QMessageBox.question(
                self,
                "No Embedding Profiles",
                "No embedding profiles are configured yet. Open the Providers… dialog to add one now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                from aida.ui.qt.profiles_dialog import ProfilesDialog

                ProfilesDialog(self._settings, self._bridge, self).exec()
            if not self._embedding_profile_names():
                return
        dialog = KnowledgeBaseFormDialog(
            embedding_profile_names=self._embedding_profile_names(), parent=self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        config = dialog.result_config()
        if config.name in self._configs():
            QMessageBox.warning(
                self,
                "Already Exists",
                plain_text_html(f"A knowledge base named {config.name!r} already exists."),
            )
            return
        self._settings.knowledge.knowledge_bases[config.name] = config
        self._save_knowledge_config()
        self._refresh_kb_list()

    def _on_edit(self) -> None:
        name = self._selected_name()
        kb = self._configs().get(name) if name else None
        if kb is None:
            return
        dialog = KnowledgeBaseFormDialog(
            kb=kb, embedding_profile_names=self._embedding_profile_names(), parent=self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dialog.result_config()
        self._settings.knowledge.knowledge_bases[name] = updated
        self._save_knowledge_config()
        self._refresh_kb_list()

    def _on_remove(self) -> None:
        # Bug report: "when I delete source, is its data removed? Warning
        # states that 'its index file is left on disk' which is ambiguous
        # and not clear when and how will disk be cleaned up." Three-way
        # choice makes cleanup an explicit, opt-in action instead of a
        # permanent, unexplained leftover file.
        name = self._selected_name()
        if not name:
            return
        answer = QMessageBox.question(
            self,
            "Remove Knowledge Base",
            plain_text_html(
                f"Remove knowledge base {name!r}?\n\n"
                "Yes — remove it and delete its index file from disk.\n"
                "No — remove it from configuration but keep the index file "
                f"({knowledge_db_path(name)}) in case you re-add it later."
            ),
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return
        del self._settings.knowledge.knowledge_bases[name]
        saved = self._save_knowledge_config()
        # Only unlink the index file once its config entry is actually
        # gone — on a conflict, _save_knowledge_config() just reloaded
        # self._settings.knowledge from disk, where this knowledge base
        # still exists, so deleting its index file here would orphan a
        # config entry that's still pointing at it.
        if saved and answer == QMessageBox.StandardButton.Yes:
            knowledge_db_path(name).unlink(missing_ok=True)
            kb_index.build_file_for(knowledge_db_path(name)).unlink(missing_ok=True)
        self._refresh_kb_list()

    # --- build/update --------------------------------------------------------

    def _run_ingest(self, *, rebuild: bool) -> None:
        name = self._selected_name()
        kb = self._configs().get(name) if name else None
        if kb is None or self._bridge is None:
            return
        if self._building is not None:
            self._status_label.setText(
                f"{self._building!r} is already being built — wait for it to finish or cancel it"
            )
            return
        profile, problem = ingest_embedding_profile(self._settings, kb)
        if problem is not None:
            QMessageBox.warning(self, *problem)
            return
        start = (
            self._bridge.rebuild_knowledge_base if rebuild else self._bridge.update_knowledge_base
        )
        # Set first: a bridge may report the end of the build at once.
        self._building = kb.name
        self._busy_text = f"{'Rebuilding' if rebuild else 'Updating'} {kb.name!r}…"
        self._status_label.setText(self._busy_text)
        self._cancel_button.setEnabled(True)
        self._cancel_button.setVisible(hasattr(self._bridge, "cancel_knowledge_build"))
        # The bridge refuses a second build of one knowledge base (a double
        # click, or one started from the main window's panel).
        if start(kb, profile) is False:
            self._end_build(kb.name)
            self._status_label.setText(
                f"{kb.name!r} is already being built — wait for it to finish"
            )

    def _on_cancel(self) -> None:
        if self._building is None or self._bridge is None:
            return
        self._cancel_button.setEnabled(False)
        self._status_label.setText(f"Cancelling {self._building!r}…")
        self._bridge.cancel_knowledge_build(self._building)

    def _end_build(self, name: str) -> bool:
        """Whether ``name`` is the build this dialog started; if so it has
        ended and the status line is free again."""
        if name != self._building:
            return False
        self._building = None
        self._busy_text = ""
        self._cancel_button.setVisible(False)
        return True

    def _on_rebuild(self) -> None:
        self._run_ingest(rebuild=True)

    def _on_update(self) -> None:
        self._run_ingest(rebuild=False)

    # --- bridge signal handlers --------------------------------------------

    def _on_ingest_finished(self, name: str, result: IngestResult) -> None:
        if self._end_build(name):
            self._status_label.setText(ingest_summary(name, result))
            for title, message in ingest_warnings(name, result):
                QMessageBox.warning(self, title, plain_text_html(message))
        self._refresh_kb_list()  # any build changes the chunk counts shown

    def _on_ingest_progress(self, name: str, done: int, total: int) -> None:
        if name == self._building and self._cancel_button.isEnabled():
            self._status_label.setText(f"{self._busy_text} {done:,} of {total:,} files")

    def _on_ingest_cancelled(self, name: str, done: int, total: int) -> None:
        if self._end_build(name):
            self._status_label.setText(
                f"{name}: cancelled after {done:,} of {total:,} files. "
                "Those stay indexed; Update carries on from there."
            )
        self._refresh_kb_list()

    def _on_ingest_failed(self, name: str, error: str) -> None:
        if not self._end_build(name):
            return
        self._status_label.setText(f"{name}: FAILED — {error}")
        QMessageBox.warning(
            self, "Knowledge Base Ingest Failed", plain_text_html(f"{name}: {error}")
        )


__all__ = [
    "KnowledgeBaseFormDialog",
    "KnowledgeManagementDialog",
    "chunk_count_for",
    "ingest_embedding_profile",
    "ingest_summary",
    "ingest_warnings",
]
