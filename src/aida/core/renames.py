"""Rename a provider profile, an MCP server or an MCP group everywhere it is
named, and find what names one (so Remove can say what still uses it).

A name is an identity that other config points at:

- a provider profile: a workspace's and a workflow's ``profile``, and
  ``last_profile_name`` and ``ocr_profile`` in config.yaml;
- an MCP server: pre-approved tool names of workflows and schedules and the
  keys of ``tool_result_char_caps``, all of which start with the server's
  tool-name prefix (``tool_name_prefix``: ``pyirena__fit_unified``);
- an MCP group: the servers' ``groups`` lists, and a workspace's and a
  workflow's ``mcp_group``.

Conversations keep the names they were recorded with: they are history.
Embedding profiles have no rename here: a knowledge base's index records
the profile it was built with, and a changed name there reads as changed
settings and rebuilds the index.

Each file is written through the ``ConfigStore`` (merged with what another
window saved, this rename winning a clash); the definition first, then the
references. Workflows are separate files, saved with ``save_workflow``. A
file that cannot be written is reported, not raised, so the rest still
happens and the caller can say what was left.
"""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field
from pathlib import Path

from aida.config.settings import (
    ConfigFileError,
    WorkflowConfig,
    list_workflow_names,
    load_workflow,
    save_workflow,
)
from aida.config.store import ConfigStore
from aida.core.proc_lock import ConfigLockTimeoutError
from aida.mcp.groups import NO_GROUP, known_group_names, rename_group, resolve_group
from aida.mcp.manager import tool_name_prefix

_logger = logging.getLogger(__name__)

_WRITE_ERRORS = (ConfigFileError, ConfigLockTimeoutError, OSError)


class RenameError(ValueError):
    """A rename that cannot be done: an unknown old name, or a new name that
    is empty, the same, reserved or taken. The message says which."""


@dataclass(frozen=True)
class Reference:
    """One place a name is used: ``place`` (``workspace saxs``) and what
    there names it (``profile``)."""

    place: str
    what: str

    def __str__(self) -> str:
        return f"{self.place} ({self.what})"


@dataclass
class RenameResult:
    """The references a rename rewrote, and the files it could not write."""

    references: list[Reference] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def load_workflows(directory: Path | None = None) -> dict[str, WorkflowConfig]:
    """Every saved workflow that can be read, by name."""
    workflows: dict[str, WorkflowConfig] = {}
    for name in list_workflow_names(directory):
        try:
            workflows[name] = load_workflow(name, directory)
        except (ConfigFileError, OSError, KeyError, ValueError) as exc:
            _logger.warning("could not read workflow %r: %s", name, exc)
    return workflows


# --- finding references -----------------------------------------------------


def profile_references(
    store: ConfigStore, name: str, *, workflows_dir: Path | None = None
) -> list[Reference]:
    """Where provider profile ``name`` is used (Settings: config.yaml)."""
    settings = store.settings
    refs = [
        Reference(f"workspace {w.name}", "profile")
        for w in settings.workspaces.workspaces.values()
        if w.profile == name
    ]
    refs += [
        Reference(f"workflow {w.name}", "profile")
        for w in load_workflows(workflows_dir).values()
        if w.profile == name
    ]
    if settings.app.ocr_profile == name:
        refs.append(Reference("Settings", "page conversion profile"))
    return refs


def server_references(
    store: ConfigStore, name: str, *, workflows_dir: Path | None = None
) -> list[Reference]:
    """Where MCP server ``name`` is used: pre-approved tools, tool result
    limits, and workspaces or workflows whose MCP group only this server is
    in (removing it leaves them with no tools)."""
    settings = store.settings
    prefix = tool_name_prefix(name)
    workflows = load_workflows(workflows_dir)
    refs: list[Reference] = []
    for entry in settings.schedules.schedules.values():
        refs += [
            Reference(f"schedule {entry.name}", f"pre-approved tool {tool}")
            for tool in entry.preapproved_tools
            if tool.startswith(prefix)
        ]
    for workflow in workflows.values():
        refs += [
            Reference(f"workflow {workflow.name}", f"pre-approved tool {tool}")
            for tool in workflow.preapproved_tools
            if tool.startswith(prefix)
        ]
    refs += [
        Reference("Settings", f"tool result limit {pattern}")
        for pattern in settings.app.tool_result_char_caps
        if pattern.startswith(prefix)
    ]
    server = settings.mcp.servers.get(name)
    for group in server.groups if server else []:
        members = [s.name for s in resolve_group(settings.mcp, group)]
        if members != [name]:
            continue
        refs += [
            Reference(f"workspace {w.name}", f"MCP group {group}, only this server")
            for w in settings.workspaces.workspaces.values()
            if w.mcp_group == group
        ]
        refs += [
            Reference(f"workflow {w.name}", f"MCP group {group}, only this server")
            for w in workflows.values()
            if w.mcp_group == group
        ]
    return refs


def group_references(
    store: ConfigStore, name: str, *, workflows_dir: Path | None = None
) -> list[Reference]:
    """The workspaces and workflows whose MCP group ``name`` is."""
    refs = [
        Reference(f"workspace {w.name}", "MCP group")
        for w in store.settings.workspaces.workspaces.values()
        if w.mcp_group == name
    ]
    refs += [
        Reference(f"workflow {w.name}", "MCP group")
        for w in load_workflows(workflows_dir).values()
        if w.mcp_group == name
    ]
    return refs


# --- renaming ------------------------------------------------------------------


def _check_names(kind: str, old: str, new: str, existing: dict | list) -> str:
    new = new.strip()
    if old not in existing:
        raise RenameError(f"There is no {kind} named {old!r}.")
    if not new:
        raise RenameError(f"A {kind} needs a name.")
    if new == old:
        raise RenameError(f"The {kind} is already named {new!r}.")
    if new in existing:
        raise RenameError(f"A {kind} named {new!r} already exists.")
    return new


def _renamed_key(mapping: dict, old: str, new: str, value) -> dict:
    """``mapping`` with ``old`` replaced by ``new`` in the same position."""
    return {
        (new if key == old else key): (value if key == old else v) for key, v in mapping.items()
    }


def _save(store: ConfigStore, key: str, result: RenameResult) -> bool:
    try:
        store.save(key, prefer="mine")
        return True
    except _WRITE_ERRORS as exc:
        result.failed.append(f"{store.path(key).name}: {exc}")
        return False


def _save_workflows(
    workflows: list[WorkflowConfig], directory: Path | None, result: RenameResult
) -> None:
    for workflow in workflows:
        try:
            save_workflow(workflow, directory)
        except _WRITE_ERRORS as exc:
            result.failed.append(f"workflow {workflow.name}: {exc}")


def rename_profile(
    store: ConfigStore, old: str, new: str, *, workflows_dir: Path | None = None
) -> RenameResult:
    """Rename provider profile ``old`` to ``new`` and every reference to it.

    Raises:
        RenameError: ``old`` does not exist, or ``new`` is empty or taken.
    """
    for key in ("providers", "workspaces", "app"):
        store.refresh(key)
    settings = store.settings
    new = _check_names("provider profile", old, new, settings.providers.profiles)
    result = RenameResult()

    profile = copy.deepcopy(settings.providers.profiles[old])
    profile.name = new
    settings.providers.profiles = _renamed_key(settings.providers.profiles, old, new, profile)
    if not _save(store, "providers", result):
        return result

    using = [w for w in settings.workspaces.workspaces.values() if w.profile == old]
    for workspace in using:
        workspace.profile = new
        result.references.append(Reference(f"workspace {workspace.name}", "profile"))
    if using:
        _save(store, "workspaces", result)

    app_changes = {}
    if settings.app.ocr_profile == old:
        app_changes["ocr_profile"] = new
        result.references.append(Reference("Settings", "page conversion profile"))
    # The file's value, not this window's: it is what the next start uses,
    # and another window may have saved it.
    try:
        saved_last = store.read_file("app").last_profile_name
    except _WRITE_ERRORS:
        saved_last = settings.app.last_profile_name
    if old in (saved_last, settings.app.last_profile_name):
        app_changes["last_profile_name"] = new
    if app_changes:
        try:
            store.update_app(app_changes)
        except _WRITE_ERRORS as exc:
            result.failed.append(f"{store.path('app').name}: {exc}")

    workflows = [w for w in load_workflows(workflows_dir).values() if w.profile == old]
    for workflow in workflows:
        workflow.profile = new
        result.references.append(Reference(f"workflow {workflow.name}", "profile"))
    _save_workflows(workflows, workflows_dir, result)
    return result


def rename_server(
    store: ConfigStore, old: str, new: str, *, workflows_dir: Path | None = None
) -> RenameResult:
    """Rename MCP server ``old`` to ``new``, with every pre-approved tool and
    tool result limit that names its tools. The server's groups, skills and
    tool permissions move with it.

    Raises:
        RenameError: ``old`` does not exist, or ``new`` is empty or taken.
    """
    for key in ("mcp", "schedules", "app"):
        store.refresh(key)
    settings = store.settings
    new = _check_names("MCP server", old, new, settings.mcp.servers)
    result = RenameResult()

    server = copy.deepcopy(settings.mcp.servers[old])
    server.name = new
    settings.mcp.servers = _renamed_key(settings.mcp.servers, old, new, server)
    if not _save(store, "mcp", result):
        return result

    old_prefix, new_prefix = tool_name_prefix(old), tool_name_prefix(new)
    if old_prefix == new_prefix:
        return result  # the tools keep their names: nothing else names the server

    def renamed(tools: list[str]) -> list[str]:
        return [new_prefix + t[len(old_prefix) :] if t.startswith(old_prefix) else t for t in tools]

    touched = False
    for entry in settings.schedules.schedules.values():
        for tool in entry.preapproved_tools:
            if tool.startswith(old_prefix):
                result.references.append(
                    Reference(f"schedule {entry.name}", f"pre-approved tool {tool}")
                )
                touched = True
        entry.preapproved_tools = renamed(entry.preapproved_tools)
    if touched:
        _save(store, "schedules", result)

    caps = settings.app.tool_result_char_caps
    if any(pattern.startswith(old_prefix) for pattern in caps):
        result.references += [
            Reference("Settings", f"tool result limit {pattern}")
            for pattern in caps
            if pattern.startswith(old_prefix)
        ]

        def rekey(app) -> None:
            app.tool_result_char_caps = {
                (new_prefix + k[len(old_prefix) :] if k.startswith(old_prefix) else k): v
                for k, v in app.tool_result_char_caps.items()
            }

        try:
            store.update_app(mutate=rekey)
        except _WRITE_ERRORS as exc:
            result.failed.append(f"{store.path('app').name}: {exc}")

    workflows = []
    for workflow in load_workflows(workflows_dir).values():
        tools = [t for t in workflow.preapproved_tools if t.startswith(old_prefix)]
        if tools:
            result.references += [
                Reference(f"workflow {workflow.name}", f"pre-approved tool {t}") for t in tools
            ]
            workflow.preapproved_tools = renamed(workflow.preapproved_tools)
            workflows.append(workflow)
    _save_workflows(workflows, workflows_dir, result)
    return result


def rename_mcp_group(
    store: ConfigStore, old: str, new: str, *, workflows_dir: Path | None = None
) -> RenameResult:
    """Rename MCP group ``old`` to ``new`` on every server, and in every
    workspace and workflow that uses it. Renaming onto a group that already
    exists merges the two, which is what fixing a typo means.

    Raises:
        RenameError: ``old`` is not a group, or ``new`` is empty, the same
            or ``"none"`` (the "MCP off" setting, not a group).
    """
    for key in ("mcp", "workspaces"):
        store.refresh(key)
    settings = store.settings
    new = new.strip()
    if old not in known_group_names(settings.mcp):
        raise RenameError(f"There is no MCP group named {old!r}.")
    if not new:
        raise RenameError("An MCP group needs a name.")
    if new == old:
        raise RenameError(f"The MCP group is already named {new!r}.")
    if new == NO_GROUP:
        raise RenameError(f"{NO_GROUP!r} means no MCP servers; it cannot be a group's name.")
    result = RenameResult()

    rename_group(settings.mcp, old, new)
    if not _save(store, "mcp", result):
        return result

    using = [w for w in settings.workspaces.workspaces.values() if w.mcp_group == old]
    for workspace in using:
        workspace.mcp_group = new
        result.references.append(Reference(f"workspace {workspace.name}", "MCP group"))
    if using:
        _save(store, "workspaces", result)

    workflows = [w for w in load_workflows(workflows_dir).values() if w.mcp_group == old]
    for workflow in workflows:
        workflow.mcp_group = new
        result.references.append(Reference(f"workflow {workflow.name}", "MCP group"))
    _save_workflows(workflows, workflows_dir, result)
    return result


__all__ = [
    "Reference",
    "RenameError",
    "RenameResult",
    "group_references",
    "load_workflows",
    "profile_references",
    "rename_mcp_group",
    "rename_profile",
    "rename_server",
    "server_references",
]
