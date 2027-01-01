"""Allowed-folders safety model (PLAN.md Phase 6): every native file
operation goes through a ``SafetyGuard`` before it touches disk.

Allowed folders are the union of a workspace's ``source_folders`` +
``target_folder`` (implicitly allowed — that's the whole point of
configuring them) and any globally-allowed folders in
``AppConfig.allowed_folders``. A path outside that union always requires
confirmation, regardless of the workspace's ``safety`` mode ("Always-confirm
regardless of mode: paths outside allowed folders" — PLAN.md). Inside the
allowed set, ``relaxed`` mode proceeds without asking; ``confirm`` mode asks
before every write/delete (reads inside allowed folders are never gated —
the per-mutating-action confirmation PLAN.md describes is about writes and
deletes, not about looking at files the workspace was already configured to
read).

Confirmation flow — a deliberate design choice, not a shortcut: rather than
adding a new bidirectional request/reply protocol to ``aida.core.events``
(today's event stream is a strictly one-directional async generator — core
yields, frontend consumes, with no "pause and wait for a reply" support to
build on without a larger generator-protocol refactor), a ``SafetyGuard`` is
handed a plain ``async def confirm(ConfirmationRequest) -> bool`` callback
at construction time — the same "closure captured at tool-build time"
pattern ``aida.mcp.manager`` already uses for its own tool closures. The
CLI's callback (``aida.cli.chat``) blocks on a real terminal prompt; the
GUI's (``aida.ui.qt.bridge``/``main_window``) shows a real modal
``QMessageBox`` on the Qt thread and bridges the answer back to the
background asyncio loop thread via ``asyncio.wrap_future``. Both reach the
user in the exact interface they're already looking at, which is the actual
goal "flows through the event stream (GUI dialog / CLI prompt)" is after.

Delete = move into a ``_trash`` folder at the root of whichever allowed
folder contains the file, not a hard delete (``SafetyGuard.trash_enabled``
turns this off).
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from aida.config.logging_setup import get_logger
from aida.config.paths import unique_destination
from aida.core.confirmation import (
    ConfirmationDenied,
    ConfirmationRequest,
    ConfirmCallback,
    deny_all,
)
from aida.workspace.command_allowlist import CommandAllowlist

logger = get_logger("safety")

# ConfirmationDenied/ConfirmationRequest/ConfirmCallback/deny_all are
# imported above and re-exported here (still in this module's __all__) so
# existing importers — aida.workspace.files, aida.documents.tools,
# aida.cli.chat, aida.ui.qt.bridge/main_window, tests — keep working
# unchanged. The definitions moved to the dependency-free
# aida.core.confirmation so aida.mcp.manager can share them too, for a
# per-tool "confirm before run" flag, without an import cycle; see that
# module's docstring for why the cycle is real, not hypothetical.


def _path_parts(argument: str) -> list[str]:
    """What in one command argument could name a path (see
    ``SafetyGuard.paths_outside``)."""
    if not argument.startswith("-"):
        return [argument] if argument else []
    if "=" in argument:
        value = argument.split("=", 1)[1]
        return [value] if value else []
    if len(argument) > 2 and argument[1] != "-":
        for marker in ("~/", "/", "\\"):
            index = argument.find(marker, 2)
            if index != -1:
                return [argument[index:]]
    return []


def normalize_path(path: str | Path) -> Path:
    """Resolves symlinks and collapses ``..`` (PLAN.md: "path normalization
    incl. network mounts & symlinks") so containment checks can't be
    defeated by either. ``strict=False`` so a not-yet-existing target folder
    ("created on first write") or a not-yet-existing new file still
    normalizes instead of raising ``FileNotFoundError``.

    Falls back to syntactic normalization (``os.path.normpath``, no
    symlink/reparse-point dereferencing) if ``resolve()`` itself raises.
    On Windows, ``resolve()`` asks the OS to fully dereference the path via
    ``GetFinalPathNameByHandle``; some non-NTFS network mounts — reported
    for a drive letter mapped to an SSHFS/WinFsp share — can't answer that
    query and raise ``OSError: [WinError 1005] The volume does not contain
    a recognized file system``. That message is the OS's stock wording for
    the error code, not a real finding: the volume isn't corrupt (it browses
    fine in Explorer, which uses different, more tolerant APIs), the FUSE-
    backed driver just doesn't implement the volume-information query this
    one call depends on. CPython's own internal fallback for ``resolve()``
    (``ntpath._getfinalpathname_nonstrict``) only swallows a fixed allowlist
    of WinErrors, and 1005 isn't in it, so the exception would otherwise
    propagate out of every ``authorize_read``/``authorize_write`` call
    against such a mount. The cost of the fallback is not seeing through a
    symlink placed on that mount — acceptable next to a workspace that
    cannot read its own source folder at all.
    """
    expanded = Path(path).expanduser()
    try:
        return expanded.resolve(strict=False)
    except OSError:
        return Path(os.path.normpath(str(expanded)))


# ``unique_destination`` is imported above and re-exported here (it stays in
# this module's __all__) so existing importers — aida.documents.writers.*,
# the safety tests — keep working unchanged. The definition moved to the
# dependency-free aida.config.paths so aida.artifacts.store can use it too
# without an import cycle; see its docstring there.


#: The only two modes that mean anything to ``SafetyGuard``. Kept here (not
#: in ``aida.config.settings``) so the guard itself — the thing that
#: actually enforces the policy — owns the vocabulary, and config-layer
#: validation imports it rather than repeating the literals.
SAFETY_MODES = ("relaxed", "confirm")

#: What the GUI calls each mode. Longer than the config words, which say
#: little to someone who has not read the docs; the config word stays in
#: brackets so the docs and ``workspaces.yaml`` can still be matched up.
SAFETY_MODE_LABELS = {
    "confirm": "Ask before changes (confirm)",
    "relaxed": "Work without asking (relaxed)",
}

#: One sentence per mode, for tooltips.
SAFETY_MODE_DESCRIPTIONS = {
    "confirm": "Ask before every write, delete or script run, even inside the workspace's "
    "folders. Allowed commands run without asking.",
    "relaxed": "Write, delete and run scripts inside the workspace's folders without asking; "
    "anything outside them still asks.",
}


def normalize_safety_mode(mode: object) -> str:
    """Any value that isn't the explicit ``"relaxed"`` opt-out becomes
    ``"confirm"``.

    This exists because every gate in ``SafetyGuard`` is written as
    ``self.mode == "confirm"``. A value that is neither literal therefore
    used to match *neither* branch, which is not a neutral outcome: it
    skipped the confirmation prompt entirely and behaved exactly like the
    weakest mode. A typo in ``workspaces.yaml`` (``confrim``), a
    capitalization (``Confirm``), or a ``None`` from a half-written config
    could silently disable confirmation for in-bounds writes, deletes, and
    allowlisted commands, with nothing worse than a validation *warning*
    somewhere else to hint at it.

    Case and surrounding whitespace are forgiving because those are typing
    slips with an unambiguous intent; anything else fails closed.
    """
    if isinstance(mode, str) and mode.strip().lower() == "relaxed":
        return "relaxed"
    return "confirm"


@dataclass
class SafetyGuard:
    """Owns one session's allowed-folders set + confirmation policy. Native
    file tools (``aida.workspace.files``) call ``authorize_read`` /
    ``authorize_write`` / ``delete`` before touching disk; nothing in this
    class does I/O itself beyond ``delete``'s trash-move (reads/writes stay
    the tool's own job — this class only decides whether they're allowed)."""

    allowed_roots: list[Path]
    mode: str = "confirm"  # "relaxed" | "confirm"
    trash_enabled: bool = True
    trash_dirname: str = "_trash"
    confirm_callback: ConfirmCallback = field(default=deny_all)
    #: Phase 9: gates authorize_execute together with allowed_roots — a
    #: command inside an allowed folder *and* allowlisted runs without
    #: asking in either mode, anything else always asks; see
    #: authorize_execute's docstring for the exact rule (DESIGN.md §5).
    command_allowlist: CommandAllowlist = field(default_factory=CommandAllowlist.empty)
    #: Folders the agent may read, and run scripts from, without being
    #: asked, but not write to or delete in (``~/.aida/skills``: a skill's
    #: own scripts and reference files). Writes and deletes there are
    #: treated as outside the allowed folders and always confirmed, so the
    #: agent cannot quietly rewrite its own instructions or code.
    read_only_roots: list[Path] = field(default_factory=list)
    #: Folders the agent may only *read* without being asked: the current
    #: conversation's attachments folder, holding copies of files the person
    #: attached. Unlike ``read_only_roots``, running a script from here is
    #: treated as outside the allowed folders, so an attached script is never
    #: run without the usual confirmation.
    readable_roots: list[Path] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.allowed_roots = [normalize_path(p) for p in self.allowed_roots]
        self.read_only_roots = [normalize_path(p) for p in self.read_only_roots]
        self.readable_roots = [normalize_path(p) for p in self.readable_roots]
        # Second line of defense behind config-load validation: whatever
        # reaches the guard is coerced to a mode it actually understands,
        # so no code path can reach an authorize_* call with a value that
        # matches neither branch. See ``normalize_safety_mode``.
        raw_mode = self.mode
        self.mode = normalize_safety_mode(raw_mode)
        if self.mode != raw_mode:
            logger.warning(
                "unknown safety mode %r — falling back to 'confirm' (expected one of %s)",
                raw_mode,
                ", ".join(repr(m) for m in SAFETY_MODES),
            )

    @classmethod
    def for_workspace(
        cls,
        *,
        source_folders: list[str] | None = None,
        target_folder: str | None = None,
        global_allowed_folders: list[str] | None = None,
        mode: str = "confirm",
        confirm_callback: ConfirmCallback | None = None,
        trash_enabled: bool = True,
        command_allowlist: list[str] | None = None,
        read_only_folders: list[str] | None = None,
    ) -> SafetyGuard:
        """Builds the allowed-roots union PLAN.md describes: a workspace's
        own source/target folders plus whatever's globally allowed —
        convenience constructor over the raw dataclass for the common case
        (``start_session`` uses this directly). ``command_allowlist`` is the
        same kind of union (global ``AppConfig.command_allowlist`` +
        workspace's own), already merged by the caller before this is
        called — mirrors how the folder lists are pre-merged by the caller
        of ``source_folders``/``global_allowed_folders`` too."""
        roots: list[str] = list(source_folders or [])
        if target_folder:
            roots.append(target_folder)
        roots.extend(global_allowed_folders or [])
        return cls(
            allowed_roots=[Path(r) for r in roots],
            mode=mode,
            trash_enabled=trash_enabled,
            confirm_callback=confirm_callback or deny_all,
            command_allowlist=CommandAllowlist(patterns=list(command_allowlist or [])),
            read_only_roots=[Path(r) for r in read_only_folders or []],
        )

    def _containing_root(self, candidate: Path) -> Path | None:
        for root in self.allowed_roots:
            if candidate == root or root in candidate.parents:
                return root
        return None

    def is_read_only(self, path: str | Path) -> bool:
        """Whether ``path`` is inside a read-only root (and not also inside
        an ordinary allowed folder, which would grant more)."""
        candidate = normalize_path(path)
        if self._containing_root(candidate) is not None:
            return False
        return any(candidate == root or root in candidate.parents for root in self.read_only_roots)

    def is_allowed(self, path: str | Path) -> bool:
        return self._containing_root(normalize_path(path)) is not None

    def allow_reading(self, folder: str | Path) -> None:
        """Let the agent read inside ``folder`` without being asked (see
        ``readable_roots``). Idempotent."""
        root = normalize_path(folder)
        if root not in self.readable_roots:
            self.readable_roots.append(root)

    def _is_readable(self, candidate: Path) -> bool:
        return self.is_read_only(candidate) or any(
            candidate == root or root in candidate.parents for root in self.readable_roots
        )

    async def _authorize(
        self,
        action: str,
        path: str | Path,
        *,
        always_confirm_in_bounds: bool,
        detail_verb: str | None = None,
        read_only_counts_as_inside: bool = False,
    ) -> Path:
        candidate = normalize_path(path)
        inside = self._containing_root(candidate) is not None or (
            read_only_counts_as_inside and self.is_read_only(candidate)
        )
        # "Allow for this chat" (RememberingConfirm) remembers per (action,
        # folder) — the containing folder, not the exact file, so approving
        # one write into a folder covers the next differently-named file
        # written there too. `candidate` itself is used when it's a
        # directory (e.g. a delete/write target that is itself a folder).
        remember_scope = str(candidate if candidate.is_dir() else candidate.parent)
        phrase = detail_verb or action
        logger.debug(
            "authorize %s %s (inside_allowed_roots=%s mode=%s allowed_roots=%s)",
            action,
            candidate,
            inside,
            self.mode,
            [str(r) for r in self.allowed_roots],
        )

        if not inside:
            logger.info(
                "%s outside allowed folders, requesting confirmation: %s", action, candidate
            )
            approved = await self.confirm_callback(
                ConfirmationRequest(
                    action=action,
                    path=str(candidate),
                    detail=f"{phrase} outside the allowed folders: {candidate}",
                    in_allowed_roots=False,
                    remember_scope=remember_scope,
                )
            )
            logger.info(
                "%s outside allowed folders %s: %s",
                action,
                "approved" if approved else "denied",
                candidate,
            )
            if not approved:
                raise ConfirmationDenied(f"{action} outside allowed folders declined: {candidate}")
            return candidate

        if always_confirm_in_bounds or self.mode == "confirm":
            approved = await self.confirm_callback(
                ConfirmationRequest(
                    action=action,
                    path=str(candidate),
                    detail=f"{phrase.capitalize()} {candidate}?",
                    in_allowed_roots=True,
                    remember_scope=remember_scope,
                )
            )
            logger.debug(
                "%s inside allowed folders %s: %s",
                action,
                "approved" if approved else "denied",
                candidate,
            )
            if not approved:
                raise ConfirmationDenied(f"{action} declined: {candidate}")

        return candidate

    async def authorize_read(self, path: str | Path) -> Path:
        """Reads inside allowed folders are never gated, in either mode —
        only reads *outside* the allowed set need confirmation (handled by
        ``_authorize``'s inside/outside branch)."""
        candidate = normalize_path(path)
        if self._containing_root(candidate) is None and not self._is_readable(candidate):
            return await self._authorize("read", candidate, always_confirm_in_bounds=False)
        return candidate

    async def authorize_write(self, path: str | Path) -> Path:
        return await self._authorize("write", path, always_confirm_in_bounds=False)

    async def authorize_delete(self, path: str | Path) -> Path:
        return await self._authorize("delete", path, always_confirm_in_bounds=False)

    async def authorize_run_script(self, path: str | Path) -> Path:
        """Gates running a script that already lives in an allowed folder
        (Phase 9: ``run_python_script``) — same rule as ``authorize_write``/
        ``authorize_delete``: the workspace's relaxed/confirm mode governs
        inside allowed folders, always confirm outside. Deliberately
        *not* allowlist-gated: PLAN.md §5's allowlist rule names "shell
        commands", not scripts already sitting in a folder the workspace
        already trusts (the same trust ``write_file``/``delete_file``
        already extend there) — that's what ``authorize_execute`` (below)
        is for.

        Uses its own ``"run_script"`` action string, distinct from
        ``authorize_execute``'s ``"execute"`` — both scope "Allow for this
        chat" by folder (this one: the script's containing folder;
        ``authorize_execute``: the command's cwd), and sharing one action
        string would let an approval for one silently cover the other
        whenever those two folders happen to coincide.

        A script inside a read-only root (a skill's own ``scripts/``) is
        treated like one inside an allowed folder: the workspace's mode
        decides, so relaxed runs it and confirm asks."""
        return await self._authorize(
            "run_script",
            path,
            always_confirm_in_bounds=False,
            detail_verb="run script",
            read_only_counts_as_inside=True,
        )

    async def authorize_execute(self, command: str, cwd: str | Path) -> Path:
        """Gates a raw shell command (Phase 9: ``run_command``).

        A command runs without asking, in either safety mode, when all
        hold: ``cwd`` is inside ``allowed_roots``, ``command`` matches
        ``command_allowlist``, and no argument the pattern's ``*`` accepted
        names a path outside ``allowed_roots`` (``paths_outside``).
        Listing a command is the user's explicit consent, the same in
        ``confirm`` as in ``relaxed`` mode (DESIGN.md §5, 2026-12-23), but
        only for the allowed folders: ``cat *`` does not consent to
        ``cat ~/.ssh/id_rsa``. Anything else always asks — DESIGN.md §5
        groups "shell commands not on the command allowlist" with "paths
        outside allowed folders" as the always-confirm cases. A path outside
        is asked about every time, never remembered for the chat. Returns
        the resolved ``cwd`` (the caller launches the subprocess there),
        same "authorize returns the path to actually use" shape as
        ``authorize_read``/``authorize_write``."""
        candidate = normalize_path(cwd)
        inside = self._containing_root(candidate) is not None
        accepted = self.command_allowlist.match(command)
        allowlisted = accepted is not None
        outside = self.paths_outside(accepted, candidate) if inside and accepted else []
        logger.debug(
            "authorize execute %r cwd=%s (inside_allowed_roots=%s allowlisted=%s mode=%s)",
            command,
            candidate,
            inside,
            allowlisted,
            self.mode,
        )

        # "Allow for this chat" scopes a shell-command approval by cwd, not
        # by the exact command text — a deliberately bigger grant than the
        # file-safety gates above (accepted tradeoff: approving one command
        # from a directory also silences *different* future commands run
        # from that same directory for the rest of the chat).
        remember_scope = str(candidate)

        if inside and allowlisted and outside:
            shown = ", ".join(str(path) for path in outside[:3])
            logger.info(
                "execute names a path outside the allowed folders, requesting confirmation: "
                "%r (cwd=%s, paths=%s)",
                command,
                candidate,
                shown,
            )
            approved = await self.confirm_callback(
                ConfirmationRequest(
                    action="execute",
                    path=command,
                    detail=(
                        f"Run {command!r} (cwd={candidate})? It names a path outside the "
                        f"allowed folders: {shown}"
                    ),
                    in_allowed_roots=False,
                    remember_scope=None,
                    cwd=str(candidate),
                    reason="path_outside",
                    outside_paths=tuple(str(path) for path in outside),
                )
            )
            if not approved:
                raise ConfirmationDenied(f"execute declined: {command!r} (cwd={candidate})")
            return candidate

        if not inside or not allowlisted:
            reason = "outside the allowed folders" if not inside else "not on the command allowlist"
            logger.info(
                "execute %s, requesting confirmation: %r (cwd=%s)", reason, command, candidate
            )
            approved = await self.confirm_callback(
                ConfirmationRequest(
                    action="execute",
                    path=command,
                    detail=f"Run {reason}: {command!r} (cwd={candidate})",
                    in_allowed_roots=False,
                    remember_scope=remember_scope,
                    cwd=str(candidate),
                    reason="outside_folders" if not inside else "not_allowed",
                )
            )
            if not approved:
                raise ConfirmationDenied(f"execute declined: {command!r} (cwd={candidate})")
        return candidate

    def paths_outside(self, arguments: list[str], cwd: Path) -> list[Path]:
        """The paths named in ``arguments`` that lie outside ``allowed_roots``.

        Every argument is read as a path relative to ``cwd``, so a plain
        word (``status``, ``-la``, ``HEAD~1``, ``*.log``) lands inside the
        folder the command runs in and passes; what is caught is an
        absolute path, a ``~`` path, a ``..`` climb out, and a symlink that
        resolves outside. For an option, the value after ``=`` is checked
        (``--file=/etc/passwd``), and so is an absolute or home path glued
        to a short option (``-I/usr/include``). Read-only and readable
        roots do not count as inside: an allowed command might write.
        """
        outside: list[Path] = []
        for argument in arguments:
            for part in _path_parts(argument):
                path = Path(part).expanduser()
                resolved = normalize_path(path if path.is_absolute() else cwd / path)
                if self._containing_root(resolved) is None and resolved not in outside:
                    outside.append(resolved)
        return outside

    async def delete(self, path: str | Path) -> Path:
        """Authorizes, then moves to ``_trash`` (or hard-deletes if
        ``trash_enabled`` is ``False``). Returns the file's final path: the
        trash destination, or the (now-gone) original path if hard-deleted."""
        candidate = await self.authorize_delete(path)
        if not candidate.exists():
            raise FileNotFoundError(str(candidate))

        if not self.trash_enabled:
            if candidate.is_dir():
                shutil.rmtree(candidate)
            else:
                candidate.unlink()
            return candidate

        root = self._containing_root(candidate) or candidate.parent
        trash_root = root / self.trash_dirname
        trash_root.mkdir(parents=True, exist_ok=True)
        destination = unique_destination(trash_root / candidate.name)
        shutil.move(str(candidate), str(destination))
        return destination


RELAXED_MODE_WARNING = (
    "Relaxed mode: the agent may create, modify, move, or delete files in this "
    "workspace's allowed folders without asking first. Make sure those folders "
    "are backed up (deletions still go to a recoverable '_trash' folder unless "
    "that's disabled, but overwrites are not undo-able)."
)


def relaxed_mode_warning_if_newly_enabled(
    previous_safety: str | None, new_safety: str
) -> str | None:
    """The "one-time clear warning when enabling relaxed mode" task item:
    returns the warning text the moment a workspace's mode actually
    *changes* to ``"relaxed"`` (including first creation with
    ``safety="relaxed"``, where ``previous_safety`` is ``None``) — ``None``
    otherwise, so a caller (CLI/GUI) only shows it at that transition, not
    on every subsequent load of an already-relaxed workspace."""
    if new_safety == "relaxed" and previous_safety != "relaxed":
        return RELAXED_MODE_WARNING
    return None


__all__ = [
    "RELAXED_MODE_WARNING",
    "ConfirmCallback",
    "ConfirmationDenied",
    "ConfirmationRequest",
    "SafetyGuard",
    "deny_all",
    "normalize_path",
    "relaxed_mode_warning_if_newly_enabled",
    "unique_destination",
]
