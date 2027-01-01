"""This window's working copy of the active workspace (no Qt).

The Folders and Security panels edit the active workspace for the running
chat at once, and keep those edits for future chats only after **Save to
Workspace**. Other panels (notes, quick tasks, skills, Always Allow…) save
their own field straight away. Meanwhile the workspace editor, another
window or another AIDA process may save the same workspace. ``WorkspaceDraft``
holds the two copies this needs and does every merge and save:

- ``draft``: the workspace as saved, plus this window's unsaved panel edits;
- ``baseline``: the workspace as saved when it was loaded or last saved here,
  which tells an edit made here from one made elsewhere.

Every write goes through the window's ``ConfigStore``. Questions (which
value to keep) are asked through callbacks, so the GUI decides how to ask
and this class can be tested without a window.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from aida.config.settings import (
    ConfigFileError,
    QuickTask,
    WorkspaceConfig,
    merge_list_edits,
    merge_workspace_fields,
)
from aida.config.store import ConfigStore

#: The workspace fields the Folders and Security panels edit, and Save to
#: Workspace writes. Every other field belongs to the workspace editor or
#: to a panel that saves on its own (notes, quick tasks, skills).
PANEL_WORKSPACE_FIELDS = (
    "source_folders",
    "target_folder",
    "safety",
    "scripting_enabled",
    "command_allowlist",
    "python_interpreter",
)

#: How a question names each of ``PANEL_WORKSPACE_FIELDS``.
PANEL_FIELD_LABELS = {
    "source_folders": "source folders",
    "target_folder": "target folder",
    "safety": "safety mode",
    "scripting_enabled": "scripts on or off",
    "command_allowlist": "allowed commands",
    "python_interpreter": "Python interpreter",
}


def panel_field_labels(field_names: list[str]) -> str:
    return ", ".join(PANEL_FIELD_LABELS.get(name, name) for name in field_names)


def panel_fields_differ(a: WorkspaceConfig, b: WorkspaceConfig) -> bool:
    return any(getattr(a, name) != getattr(b, name) for name in PANEL_WORKSPACE_FIELDS)


@dataclass(frozen=True)
class SessionUpdates:
    """Which parts of the running chat a change of the workspace reaches."""

    folders: bool = False
    coding: bool = False
    safety: bool = False

    @classmethod
    def between(cls, previous: WorkspaceConfig, current: WorkspaceConfig) -> SessionUpdates:
        return cls(
            folders=(
                previous.source_folders != current.source_folders
                or previous.target_folder != current.target_folder
            ),
            coding=(
                previous.command_allowlist != current.command_allowlist
                or previous.python_interpreter != current.python_interpreter
                or previous.scripting_enabled != current.scripting_enabled
            ),
            safety=previous.safety != current.safety,
        )


class WorkspaceGoneError(LookupError):
    """The active workspace is no longer saved (removed in the workspace
    editor or another window), so a save that must not recreate it wrote
    nothing."""


@dataclass
class TakeIn:
    """What ``take_in_saved`` changed: the draft before and after, and
    whether panel edits remain unsaved."""

    previous: WorkspaceConfig
    current: WorkspaceConfig
    unsaved: bool


@dataclass
class PanelSave:
    """What ``save_panel_fields`` did: the draft before the save, and the
    panel fields whose saved value differed from this window's (taken in
    from a save made elsewhere)."""

    previous: WorkspaceConfig
    taken_in: list[str] = field(default_factory=list)


class WorkspaceDraft:
    """The active workspace's draft and baseline for one window."""

    def __init__(self, store: ConfigStore) -> None:
        self._store = store
        self.draft: WorkspaceConfig | None = None
        self.baseline: WorkspaceConfig | None = None

    # --- reading -----------------------------------------------------------

    @property
    def name(self) -> str | None:
        return self.draft.name if self.draft is not None else None

    def saved(self) -> WorkspaceConfig | None:
        """The active workspace as this window last saw it saved."""
        name = self.name
        return self._store.settings.workspaces.workspaces.get(name) if name else None

    def saved_on_disk(self) -> WorkspaceConfig | None:
        """The active workspace as workspaces.yaml holds it now; None when
        it is not there or the file cannot be read (the save that follows
        reports that)."""
        if self.name is None:
            return None
        try:
            return self._store.read_file("workspaces").workspaces.get(self.name)
        except (ConfigFileError, OSError):
            return None

    def folders_used_elsewhere(self) -> list[str]:
        """Source and target folders of the other workspaces. Paths with a
        ``{user}`` placeholder are left out: they name a different folder
        for each user."""
        folders: dict[str, None] = {}
        for name, workspace in self._store.settings.workspaces.workspaces.items():
            if name == self.name:
                continue
            for folder in [*workspace.source_folders, workspace.target_folder]:
                if folder and "{user}" not in folder:
                    folders[folder] = None
        return sorted(folders, key=str.casefold)

    # --- loading -----------------------------------------------------------

    def load(self, saved: WorkspaceConfig | None) -> None:
        """Start over from ``saved`` (None: no active workspace)."""
        self.draft = copy.deepcopy(saved)
        self.baseline = copy.deepcopy(saved)

    # --- saving one panel's fields -------------------------------------------

    def save_fields(
        self,
        changes: dict[str, Any],
        *,
        mutate: Callable[[WorkspaceConfig], None] | None = None,
        create_if_missing: bool = True,
        also_takes: tuple[str, ...] = (),
    ) -> WorkspaceConfig:
        """Save these fields of the active workspace over what the file
        holds now (``ConfigStore.update_workspace``), and update the draft to
        match. Unsaved edits of other fields stay unsaved.

        ``mutate`` edits the workspace as saved now (a merge); ``also_takes``
        names the fields it writes, so the draft takes their saved value
        too. ``create_if_missing`` saves the workspace again, from its last
        known saved copy, when the file no longer has it.

        Raises:
            WorkspaceGoneError: No active workspace, or this window has no
                saved copy of it.
            KeyError: The workspace is not in the file and
                ``create_if_missing`` is False.
            ConfigFileError, ConfigLockTimeoutError, OSError: The write failed.
        """
        draft = self.draft
        saved = self.saved()
        if draft is None or saved is None:
            raise WorkspaceGoneError(self.name or "")
        written = self._store.update_workspace(
            draft.name, changes, if_missing=saved if create_if_missing else None, mutate=mutate
        )
        for field_name in dict.fromkeys([*changes, *also_takes]):
            setattr(draft, field_name, copy.deepcopy(getattr(written, field_name)))
            if field_name in PANEL_WORKSPACE_FIELDS and self.baseline is not None:
                setattr(self.baseline, field_name, copy.deepcopy(getattr(written, field_name)))
        return written

    def save_quick_tasks(self, tasks: list[QuickTask]) -> list[QuickTask]:
        """Save the quick tasks as edited here, merged with the list as saved
        now: tasks another window added or removed since this one loaded
        them stay added or removed. Returns the list as saved."""
        base = list(self.draft.quick_tasks) if self.draft else []

        def merge(saved: WorkspaceConfig) -> None:
            saved.quick_tasks = merge_list_edits(base, tasks, saved.quick_tasks)

        self.save_fields({}, mutate=merge, also_takes=("quick_tasks",))
        return list(self.draft.quick_tasks)

    def save_skills(self, skills: list[str]) -> list[str]:
        """Save the skills ticked here, merged like ``save_quick_tasks``.
        Returns the skills kept that another window added."""
        base = list(self.draft.skills) if self.draft else []

        def merge(saved: WorkspaceConfig) -> None:
            saved.skills = merge_list_edits(base, skills, saved.skills)

        self.save_fields({}, mutate=merge, also_takes=("skills",))
        return [name for name in self.draft.skills if name not in skills]

    def save_notes(self, text: str) -> str | None:
        """Save the notes as typed here, unless another window changed them
        since this one loaded them: free text cannot be merged, so then
        nothing is saved and the other window's text is returned, for the
        caller to ask about (``keep_notes``)."""
        base = self.draft.notes if self.draft else ""
        elsewhere: list[str] = []

        def merge(saved: WorkspaceConfig) -> None:
            if saved.notes in (base, text):
                saved.notes = text
            else:
                elsewhere.append(saved.notes)

        self.save_fields({}, mutate=merge)
        if elsewhere:
            return elsewhere[0]
        self.draft.notes = text
        return None

    def keep_notes(self, text: str) -> None:
        """Settle a notes conflict for this window: save ``text`` over the
        other window's notes."""
        if self.draft is not None:
            self.save_fields({"notes": text})

    def accept_notes(self, text: str) -> None:
        """Settle a notes conflict by taking the other window's text."""
        if self.draft is not None:
            self.draft.notes = text

    def add_allowed_command(self, pattern: str) -> bool:
        """Add ``pattern`` to the draft's allowed commands and to the saved
        list at once (Always Allow…). Other unsaved edits, including to this
        list, stay unsaved. Returns whether it was saved; a workspace not
        saved any more is only changed in the draft."""
        draft = self.draft
        if draft is None or not pattern:
            return False
        if pattern not in draft.command_allowlist:
            draft.command_allowlist = [*draft.command_allowlist, pattern]

        def add(saved: WorkspaceConfig) -> None:
            if pattern not in saved.command_allowlist:
                saved.command_allowlist = [*saved.command_allowlist, pattern]

        try:
            self.save_fields({}, mutate=add, create_if_missing=False)
        except (WorkspaceGoneError, KeyError):
            return False
        if self.baseline is not None and pattern not in self.baseline.command_allowlist:
            self.baseline.command_allowlist = [*self.baseline.command_allowlist, pattern]
        return True

    # --- the panels' fields ----------------------------------------------------

    def save_panel_fields(self, ask: Callable[[list[str]], bool | None]) -> PanelSave | None:
        """Save to Workspace: write the panel fields edited here, over what
        the file holds now.

        Only fields edited here are written; what another window or the
        workspace editor saved since is kept (``merge_workspace_fields``).
        A field both changed to different values is put to ``ask(fields)``
        first: True keeps this window's value, False the saved one, None
        cancels (returns None). A conflict that appears after the question,
        while the file is locked, is settled for this window's value.

        Raises:
            WorkspaceGoneError, ConfigFileError, ConfigLockTimeoutError,
            OSError: as ``save_fields``.
        """
        draft = self.draft
        if draft is None:
            raise WorkspaceGoneError("")
        baseline = self.baseline or copy.deepcopy(draft)
        asked: set[str] = set()
        keep_mine: set[str] = set()
        on_disk = self.saved_on_disk()
        if on_disk is not None:
            _, conflicts = merge_workspace_fields(baseline, draft, on_disk, PANEL_WORKSPACE_FIELDS)
            if conflicts:
                choice = ask(conflicts)
                if choice is None:
                    return None
                asked = set(conflicts)
                if choice:
                    keep_mine = set(conflicts)

        def apply_edits(saved: WorkspaceConfig) -> None:
            # Runs under the config lock on the workspace as saved now.
            merged, late_conflicts = merge_workspace_fields(
                baseline, draft, saved, PANEL_WORKSPACE_FIELDS
            )
            for field_name in keep_mine | (set(late_conflicts) - asked):
                merged[field_name] = copy.deepcopy(getattr(draft, field_name))
            for field_name, value in merged.items():
                setattr(saved, field_name, value)

        written = self.save_fields({}, mutate=apply_edits)
        previous = copy.deepcopy(draft)
        taken_in = [
            name
            for name in PANEL_WORKSPACE_FIELDS
            if getattr(written, name) != getattr(draft, name)
        ]
        for name in PANEL_WORKSPACE_FIELDS:
            setattr(draft, name, copy.deepcopy(getattr(written, name)))
        self.baseline = copy.deepcopy(written)
        return PanelSave(previous=previous, taken_in=taken_in)

    def take_in_saved(self, keep_mine: Callable[[list[str]], bool]) -> TakeIn | None:
        """Take in the active workspace as saved now (after the workspace
        editor, another window or another process saved it).

        Each panel field edited here keeps the edit when the save left that
        field alone; a list both changed keeps both sides' additions and
        removals; a field both set to different values is put to
        ``keep_mine(fields)`` (True keeps this window's values). Every other
        field takes the saved value. Returns None when there is no active
        workspace or it is no longer saved (the chat keeps running as it
        is)."""
        draft = self.draft
        saved = self.saved()
        if draft is None or saved is None:
            return None
        baseline = self.baseline or draft
        merged, conflicts = merge_workspace_fields(baseline, draft, saved, PANEL_WORKSPACE_FIELDS)
        if conflicts and keep_mine(conflicts):
            for name in conflicts:
                merged[name] = copy.deepcopy(getattr(draft, name))
        current = copy.deepcopy(saved)
        for name, value in merged.items():
            setattr(current, name, value)
        self.draft = current
        self.baseline = copy.deepcopy(saved)
        return TakeIn(previous=draft, current=current, unsaved=panel_fields_differ(current, saved))


__all__ = [
    "PANEL_FIELD_LABELS",
    "PANEL_WORKSPACE_FIELDS",
    "PanelSave",
    "SessionUpdates",
    "TakeIn",
    "WorkspaceDraft",
    "WorkspaceGoneError",
    "panel_field_labels",
    "panel_fields_differ",
]
