"""One owner for the configuration files a process has open.

Before this, every window kept a private copy of all settings, and each
place that saved had its own rule for combining that copy with the file: a
whole-file save refused when the file's time had changed, a field-level
write for the session column, last-save-wins for notes. ``ConfigStore``
does every read and write of the six ``~/.aida`` config files the same way:

- It holds the ``Settings`` the process works with, and for each file the
  copy last read or written (the *baseline*) and the file's signature.
- ``save(key, edited)`` merges ``edited`` with what the file holds now,
  three ways against the baseline (``merge3``), under the file's write
  lock. What another window saved is kept unless this side changed the
  same field too; only then is there a conflict, which is returned for the
  caller to ask about, or resolved by ``prefer``.
- ``update_workspace``/``update_app`` write single fields, for panels that
  save on their own.
- ``reload_changed()`` takes in files another process changed, so an open
  window can update itself. Each operation that finds changes made
  elsewhere reports them through ``on_external_change``.

Qt-free: the GUI polls ``reload_changed`` and does the redrawing.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from aida.config.paths import config_dir
from aida.config.settings import (
    AppConfig,
    ConfigFileError,
    Settings,
    WorkspaceConfig,
    _replace_file_text,
    load_app_config,
    load_knowledge_config,
    load_mcp_config,
    load_providers_config,
    load_schedules_config,
    load_workspaces_config,
    merge_list_edits,
)
from aida.core.proc_lock import config_write_lock

_logger = logging.getLogger(__name__)

#: Where a ``Settings`` object keeps the store that owns it.
_STORE_ATTRIBUTE = "_aida_config_store"

#: ``AppConfig`` fields that describe this window rather than the user's
#: settings: its size and place, what it last had open, whose it is, its
#: collapsed sections and column widths. Reloading ``config.yaml`` because
#: another window saved it keeps this window's values for these.
WINDOW_STATE_FIELDS = frozenset(
    {
        "window_width",
        "window_height",
        "window_x",
        "window_y",
        "last_workspace_name",
        "last_profile_name",
        "active_user",
        "collapsed_panels",
        "splitter_sizes",
    }
)


def _dump_yaml(data: dict[str, Any]) -> str:
    return yaml.safe_dump(data, sort_keys=False)


def _dump_json(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2) + "\n"


@dataclass(frozen=True)
class _ConfigFile:
    filename: str
    load: Callable[[Path | None], Any]
    dump: Callable[[dict[str, Any]], str]


#: The six files, by the name of their ``Settings`` attribute.
CONFIG_FILES: dict[str, _ConfigFile] = {
    "app": _ConfigFile("config.yaml", load_app_config, _dump_yaml),
    "providers": _ConfigFile("providers.yaml", load_providers_config, _dump_yaml),
    "workspaces": _ConfigFile("workspaces.yaml", load_workspaces_config, _dump_yaml),
    "mcp": _ConfigFile("mcp.json", load_mcp_config, _dump_json),
    "knowledge": _ConfigFile("knowledge.yaml", load_knowledge_config, _dump_yaml),
    "schedules": _ConfigFile("schedules.yaml", load_schedules_config, _dump_yaml),
}


# --- three-way merge ---------------------------------------------------------


class _Missing:
    """An absent mapping entry, on one side of a merge."""

    def __repr__(self) -> str:
        return "<missing>"

    # One marker, compared by identity: copying must not make another.
    def __copy__(self) -> _Missing:
        return self

    def __deepcopy__(self, _memo: dict) -> _Missing:
        return self


MISSING = _Missing()


def merge3(base: Any, mine: Any, theirs: Any, *, prefer: str = "theirs") -> tuple[Any, list[str]]:
    """Three-way merge of two edited copies of ``base``.

    A value changed on one side only takes that side's change; an entry
    added or removed on one side is added or removed. Both sides changing
    the same thing differently is resolved by going inside it:

    - a dataclass (a config file, a workspace, a server), field by field;
    - a mapping (the workspaces of a file, a server's ``env``), key by key,
      with ``MISSING`` for an absent key;
    - a list, with each side's additions and removals (``merge_list_edits``).

    Anything else changed differently on both sides is a conflict. Its
    path (``workspaces/saxs/notes``) is returned, and the merged value
    takes ``prefer``'s side (``"theirs"`` or ``"mine"``) there.

    Returns:
        ``(merged, conflict paths)``; the merged value shares no mutable
        parts with the inputs.
    """
    if prefer not in ("theirs", "mine"):
        raise ValueError(f"prefer must be 'theirs' or 'mine', not {prefer!r}")
    conflicts: list[str] = []
    merged = _merge(base, mine, theirs, prefer, "", conflicts)
    return merged, conflicts


def _same(a: Any, b: Any) -> bool:
    if a is MISSING or b is MISSING:
        return a is b
    return type(a) is type(b) and a == b


def _merge(base: Any, mine: Any, theirs: Any, prefer: str, path: str, conflicts: list[str]) -> Any:
    if _same(mine, base):
        return copy.deepcopy(theirs)
    if _same(theirs, base) or _same(mine, theirs):
        return copy.deepcopy(mine)
    if dataclasses.is_dataclass(mine) and not isinstance(mine, type) and type(mine) is type(theirs):
        values = {}
        for spec in dataclasses.fields(mine):
            base_value = getattr(base, spec.name) if type(base) is type(mine) else MISSING
            values[spec.name] = _merge(
                base_value,
                getattr(mine, spec.name),
                getattr(theirs, spec.name),
                prefer,
                _join(path, spec.name),
                conflicts,
            )
        result = copy.copy(mine)
        for name, value in values.items():
            setattr(result, name, value)
        return result
    if isinstance(mine, dict) and isinstance(theirs, dict):
        base_map = base if isinstance(base, dict) else {}
        keys = list(dict.fromkeys([*theirs, *mine, *base_map]))
        result_map = {}
        for key in keys:
            value = _merge(
                base_map.get(key, MISSING),
                mine.get(key, MISSING),
                theirs.get(key, MISSING),
                prefer,
                _join(path, str(key)),
                conflicts,
            )
            if value is not MISSING:
                result_map[key] = value
        return result_map
    if isinstance(mine, list) and isinstance(theirs, list):
        base_list = base if isinstance(base, list) else []
        return copy.deepcopy(merge_list_edits(base_list, mine, theirs))
    conflicts.append(path)
    return copy.deepcopy(mine if prefer == "mine" else theirs)


def _join(path: str, part: str) -> str:
    return f"{path}/{part}" if path else part


# --- the store ---------------------------------------------------------------


@dataclass
class SaveResult:
    """What ``ConfigStore.save`` did: ``saved`` is False only when there
    were ``conflicts`` and no ``prefer`` to settle them."""

    saved: bool
    conflicts: list[str] = field(default_factory=list)


def _signature(path: Path) -> tuple[int, int] | None:
    """``(mtime in ns, size)``, or None when the file does not exist. The
    size catches two writes within one timestamp tick."""
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


class ConfigStore:
    """The config files of one process (or one dialog, when made on its own).

    Args:
        settings: The ``Settings`` to own; its sub-configs are replaced, as
            attributes, when a file is reloaded or saved. Loaded from
            ``base_dir`` when None.
        base_dir: The config folder; ``~/.aida`` when None.
        known: Whether ``settings`` is what the files hold now. When True
            (the default) their present signatures are recorded, so only
            later changes count as made elsewhere. A store made for a
            dialog from a window's possibly stale copy passes False: its
            first ``refresh`` then reads every file again.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        base_dir: Path | None = None,
        *,
        known: bool = True,
    ) -> None:
        self._base_dir = base_dir
        if settings is None:
            from aida.config.settings import load_settings

            settings = load_settings(base_dir)
            known = True
        self.settings = settings
        self._baselines: dict[str, Any] = {}
        self._signatures: dict[str, tuple[int, int] | None | str] = {}
        for key in CONFIG_FILES:
            # The baseline is the file, not ``settings``: whatever the copy
            # in memory holds beyond it counts as this side's unsaved edit.
            self._baselines[key] = copy.deepcopy(getattr(settings, key))
            self._signatures[key] = "unknown"
            if not known:
                continue
            signature = _signature(self.path(key))
            try:
                self._baselines[key] = CONFIG_FILES[key].load(base_dir)
            except (ConfigFileError, OSError) as exc:
                _logger.warning("could not read %s: %s", self.path(key), exc)
                continue
            self._signatures[key] = signature
        # The store lives as long as the Settings it owns, and is found
        # from them (``store_for``); not a dataclass field, so it is not
        # compared, printed or saved.
        object.__setattr__(settings, _STORE_ATTRIBUTE, self)
        #: Called with the keys of files whose changes made elsewhere an
        #: operation has just taken in (a reload, or a save that merged
        #: them). The GUI redraws what shows them.
        self.on_external_change: Callable[[set[str]], None] | None = None

    # --- reading -------------------------------------------------------------

    def path(self, key: str) -> Path:
        return (self._base_dir or config_dir()) / CONFIG_FILES[key].filename

    def baseline(self, key: str) -> Any:
        """A copy of the file as last read or written by this store."""
        return copy.deepcopy(self._baselines[key])

    def changed_on_disk(self, keys: Iterable[str] | None = None) -> list[str]:
        """The files whose signature differs from the one last seen."""
        return [
            key
            for key in (keys or CONFIG_FILES)
            if _signature(self.path(key)) != self._signatures[key]
        ]

    def refresh(self, key: str) -> bool:
        """Take in ``key``'s file if it changed on disk; True if it did.
        A file that cannot be read now is left as it was (and logged), so
        a half-edited file never wipes what the window shows."""
        signature = _signature(self.path(key))
        if signature == self._signatures[key]:
            return False
        try:
            loaded = CONFIG_FILES[key].load(self._base_dir)
        except (ConfigFileError, OSError) as exc:
            _logger.warning("could not reload %s, keeping the loaded copy: %s", self.path(key), exc)
            return False
        self._take(key, loaded, signature)
        return True

    def read_file(self, key: str) -> Any:
        """``key``'s file as it is now, without taking it in.

        Raises:
            ConfigFileError: The file exists but cannot be read.
        """
        return CONFIG_FILES[key].load(self._base_dir)

    def revert(self, key: str) -> None:
        """Drop this side's unsaved edits of ``key``: the copy becomes the
        file as it is now (a save the user cancelled)."""
        signature = _signature(self.path(key))
        try:
            loaded = CONFIG_FILES[key].load(self._base_dir)
        except (ConfigFileError, OSError) as exc:
            _logger.warning("could not reload %s: %s", self.path(key), exc)
            loaded = copy.deepcopy(self._baselines[key])
            signature = self._signatures[key]
        self._take(key, loaded, signature, replace_view=True)

    def reload_changed(self) -> set[str]:
        """Take in every file changed on disk; their keys. Also reported
        through ``on_external_change``."""
        changed = {key for key in CONFIG_FILES if self.refresh(key)}
        self._report(changed)
        return changed

    # --- writing -------------------------------------------------------------

    def save(self, key: str, edited: Any | None = None, *, prefer: str | None = None) -> SaveResult:
        """Write this side's edits of ``key``'s config, merged with what the
        file holds now (``merge3`` against the baseline).

        Args:
            key: Which file.
            edited: The edited config; ``settings.<key>`` when None (a dialog
                that edits the shared ``Settings`` in place).
            prefer: How a conflict is settled, ``"mine"`` or ``"theirs"``.
                None writes nothing when there is one, and returns it.

        Raises:
            ConfigFileError: The file exists but cannot be read.
            ConfigLockTimeoutError: Another process held the file's lock.
        """
        mine = getattr(self.settings, key) if edited is None else edited
        conflicts: list[str] = []

        def merge(theirs: Any) -> Any | None:
            merged, found = merge3(self._baselines[key], mine, theirs, prefer=prefer or "theirs")
            conflicts.extend(found)
            if found and prefer is None:
                return None
            return merged

        # What was written is this side's copy now: the save was of it.
        written = self._locked_write(key, merge, replace_view=True)
        return SaveResult(saved=written, conflicts=conflicts)

    def update_workspace(
        self,
        name: str,
        changes: dict[str, Any] | None = None,
        *,
        if_missing: WorkspaceConfig | None = None,
        mutate: Callable[[WorkspaceConfig], None] | None = None,
    ) -> WorkspaceConfig:
        """Write only ``changes`` (and ``mutate``) of workspace ``name`` over
        what the file holds now, and return the workspace as saved. Same
        contract as ``aida.config.settings.update_workspace_config``.

        Raises:
            KeyError: ``name`` is not saved and ``if_missing`` is None, or a
                key in ``changes`` is not a ``WorkspaceConfig`` field.
        """
        changes = changes or {}
        unknown = set(changes) - {f.name for f in dataclasses.fields(WorkspaceConfig)}
        if unknown:
            raise KeyError(f"not WorkspaceConfig fields: {sorted(unknown)}")

        def apply(cfg: Any) -> Any:
            workspace = cfg.workspaces.get(name)
            if workspace is None:
                if if_missing is None:
                    raise KeyError(f"workspace {name!r} is not saved")
                workspace = copy.deepcopy(if_missing)
                workspace.name = name
                cfg.workspaces[name] = workspace
            for field_name, value in changes.items():
                setattr(workspace, field_name, copy.deepcopy(value))
            if mutate is not None:
                mutate(workspace)
            return cfg

        def adopt(view: Any, saved: Any) -> None:
            view.workspaces[name] = copy.deepcopy(saved.workspaces[name])

        self._locked_write("workspaces", apply, adopt=adopt)
        return copy.deepcopy(self.settings.workspaces.workspaces[name])

    def delete_workspace(self, name: str) -> None:
        """Remove workspace ``name`` from the file as it is now."""

        def apply(cfg: Any) -> Any | None:
            return cfg if cfg.workspaces.pop(name, None) is not None else None

        self._locked_write("workspaces", apply)

    def update_app(
        self,
        changes: dict[str, Any] | None = None,
        *,
        dict_entries: dict[str, dict[str, Any]] | None = None,
        mutate: Callable[[AppConfig], None] | None = None,
    ) -> AppConfig:
        """Write only these ``AppConfig`` fields over what config.yaml
        holds now; same contract as ``aida.config.settings.update_app_config``.
        Returns the config as saved."""
        changes = changes or {}
        dict_entries = dict_entries or {}
        unknown = (set(changes) | set(dict_entries)) - {
            f.name for f in dataclasses.fields(AppConfig)
        }
        if unknown:
            raise KeyError(f"not AppConfig fields: {sorted(unknown)}")

        def apply(cfg: Any) -> Any:
            for name, value in changes.items():
                setattr(cfg, name, copy.deepcopy(value))
            for name, entries in dict_entries.items():
                setattr(cfg, name, {**getattr(cfg, name), **copy.deepcopy(entries)})
            if mutate is not None:
                mutate(cfg)
            return cfg

        def adopt(view: Any, saved: Any) -> None:
            for name in [*changes, *dict_entries]:
                setattr(view, name, copy.deepcopy(getattr(saved, name)))

        self._locked_write("app", apply, adopt=adopt)
        return copy.deepcopy(self._baselines["app"])

    # --- internals -----------------------------------------------------------

    def _locked_write(
        self,
        key: str,
        build: Callable[[Any], Any | None],
        *,
        replace_view: bool = False,
        adopt: Callable[[Any, Any], None] | None = None,
    ) -> bool:
        """Under the file's lock: read it, let ``build`` make the new
        config from it, write it, take it in. Returns whether anything was
        written. When ``build`` returns None nothing changes at all, not
        even this process's copy: a save refused for a conflict must leave
        the edits it was refused for in place. Changes made elsewhere that
        a write took in are reported once the lock is released."""
        path = self.path(key)
        with config_write_lock(path):
            external = _signature(path) != self._signatures[key]
            new = build(CONFIG_FILES[key].load(self._base_dir))
            if new is None:
                return False
            _replace_file_text(path, CONFIG_FILES[key].dump(new.to_dict()))
            self._take(key, new, _signature(path), replace_view=replace_view, adopt=adopt)
        if external:
            self._report({key})
        return True

    def _take(
        self,
        key: str,
        config: Any,
        signature: tuple[int, int] | None,
        *,
        replace_view: bool = False,
        adopt: Callable[[Any, Any], None] | None = None,
    ) -> None:
        """Make ``config`` (the file as it is now) the baseline, and bring
        this process's copy up to date with it.

        The copy keeps what it holds beyond the old baseline, as unsaved
        edits of this side (``merge3``, this side preferred); with
        ``replace_view`` (after ``save`` wrote it) it becomes ``config``.
        ``adopt(copy, config)`` then takes from ``config`` what a write just
        saved, which is this side's edit even where the copy differs.
        """
        old_baseline = self._baselines[key]
        self._baselines[key] = copy.deepcopy(config)
        self._signatures[key] = signature
        if replace_view:
            view = copy.deepcopy(config)
        else:
            view, _ = merge3(old_baseline, getattr(self.settings, key), config, prefer="mine")
        if key == "app":
            current = self.settings.app
            for name in WINDOW_STATE_FIELDS:
                setattr(view, name, copy.deepcopy(getattr(current, name)))
        # After the window's own state: a field this side just wrote is its
        # own value, window state included.
        if adopt is not None:
            adopt(view, config)
        setattr(self.settings, key, view)

    def _report(self, keys: set[str]) -> None:
        if keys and self.on_external_change is not None:
            try:
                self.on_external_change(set(keys))
            except Exception:  # a redraw hook must never break a save
                _logger.exception("config change handler failed")


def store_for(settings: Settings) -> ConfigStore:
    """The ``ConfigStore`` that owns ``settings`` — a window's, when the
    dialog editing them was opened from one — or else a new store for
    them, kept with them from then on, that reads each file again before
    using it (``known=False``)."""
    store = getattr(settings, _STORE_ATTRIBUTE, None)
    if isinstance(store, ConfigStore) and store.settings is settings:
        return store
    return ConfigStore(settings, known=False)


def describe_conflict(path: str) -> str:
    """A conflict path from ``merge3`` as a reader names it:
    ``"servers/pyirena/env/TOKEN"`` -> ``"pyirena: env TOKEN"``."""
    parts = path.split("/")
    if len(parts) < 2:
        return path.replace("_", " ")
    rest = " ".join(part.replace("_", " ") for part in parts[2:])
    return f"{parts[1]}: {rest}" if rest else parts[1]


__all__ = [
    "CONFIG_FILES",
    "MISSING",
    "WINDOW_STATE_FIELDS",
    "ConfigStore",
    "SaveResult",
    "describe_conflict",
    "merge3",
    "store_for",
]
