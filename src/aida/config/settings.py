"""Load, validate, and default AIDA's YAML/JSON config files.

Pattern (pyIrena rule, PLAN.md §10.3 / Phase 1 tasks): **old configs must
always load.** Every field has a default; a config file that predates a new
field simply gets that field's default rather than failing to load. Config
schema versioning (``config_version``) is present from day one so future
migrations have something to key off of.

No secret value is ever read from or written to these files — see
``aida.config.secrets``.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import json
import logging
import os
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import yaml

from aida.config.paths import config_dir
from aida.config.paths import workflows_dir as _workflows_dir
from aida.core.proc_lock import config_write_lock

CURRENT_CONFIG_VERSION = 1

#: Session-column sections collapsed on a new install (``AppConfig.collapsed_panels``).
DEFAULT_COLLAPSED_PANELS = ("Security", "Skills", "Workspace Notes")

T = TypeVar("T")

_logger = logging.getLogger("aida.config")


class ConfigFileError(ValueError):
    """A config file exists but cannot be used: a YAML/JSON syntax error,
    or a structure the loader cannot read (a list where a mapping belongs,
    a ``null`` entry). The message names the file and, for syntax errors,
    the line, so ``aida doctor``, the CLI and the GUI can show something a
    user can act on instead of a parser traceback. Wrong *values* inside a
    well-formed file are not this error; those fall back to defaults with a
    warning, as before."""

    def __init__(self, path: Path, problem: str, *, line: int | None = None) -> None:
        where = f"{path} line {line}" if line is not None else str(path)
        super().__init__(f"{where}: {problem}")
        self.path = path
        self.line = line
        self.problem = problem


class ConfigConflictError(RuntimeError):
    """Raised by a ``save_*_config`` call when the caller's ``expected_mtime``
    no longer matches the file on disk — another AIDA process (or another
    dialog in this one) saved a change since the caller loaded its copy.
    The file is left untouched; the caller should reload and let the user
    reapply their edit rather than silently overwriting someone else's."""

    def __init__(self, path: Path) -> None:
        super().__init__(
            f"{path} was changed by another AIDA process since it was loaded — reload before saving"
        )
        self.path = path


def config_mtime(path: Path) -> float | None:
    """The file's current modification time, or ``None`` if it doesn't
    exist yet. Callers capture this right after a ``load_*_config()`` call
    and pass it back as ``expected_mtime`` on the matching save, to detect
    (not silently lose) a concurrent edit from another AIDA instance."""
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return None


def reload_for_editing(path: Path, load: Callable[[], T], current: T) -> tuple[T, float | None]:
    """The file as saved now, and the modification time to pass back as
    ``expected_mtime`` when saving it.

    A dialog that edits one config file calls this when it opens, so it
    starts from what every AIDA window has saved, not from the copy this
    window loaded at startup; its save then only conflicts with a change
    made while it is open. The time is read before the file, so a save
    landing between the two is reported as a conflict, never lost.

    Args:
        path: The config file.
        load: Reads and parses it (a ``load_*_config`` call).
        current: Returned instead when the file cannot be read.

    Returns:
        ``(config, mtime)``.
    """
    mtime = config_mtime(path)
    try:
        return load(), mtime
    except (ConfigFileError, OSError) as exc:
        _logger.warning("could not reload %s, editing the loaded copy: %s", path, exc)
        return current, mtime


def _coerce(kind: str, value: Any) -> Any:
    """Coerce one config value to the type its field is declared with.

    ``from_dict`` filtered *unknown* keys from day one but never checked the
    *types* of known ones, so a hand-edited ``config.yaml`` with
    ``max_agent_iterations: "20"`` (a string, because it was quoted) loaded
    happily and only blew up much later, deep inside the agent loop at
    comparison time, with an error naming neither the file nor the field.
    Raises ``ValueError``/``TypeError`` for a value that can't be coerced;
    the caller falls back to the field's default and warns, because "old
    configs must always load" (this module's docstring) applies just as much
    to a *wrong* config as to an out-of-date one.
    """
    optional = kind.endswith("?")
    base = kind.removesuffix("?")
    if value is None:
        if optional:
            return None
        raise ValueError("null is not allowed for this field")
    if base == "int":
        if isinstance(value, bool):  # bool is an int subclass; almost never intended here
            raise ValueError("expected a number, got a boolean")
        return int(value)
    if base == "bool":
        return _strict_bool(value)
    if base == "list[str]":
        if isinstance(value, str):
            # `allowed_folders: /one/path` means a one-item list, the same
            # reading _coerce_str_list gives a workspace's source_folders;
            # it used to fall back to an empty list without a word.
            _logger.warning("expected a list, got the single string %r; using [%r]", value, value)
            return [value]
        if not isinstance(value, (list, tuple)):
            raise ValueError("expected a list")
        return [str(item) for item in value]
    if base == "list[int]":
        if isinstance(value, str) or not isinstance(value, (list, tuple)):
            raise ValueError("expected a list")
        if any(isinstance(item, bool) for item in value):
            raise ValueError("expected numbers, got a boolean")
        return [int(item) for item in value]
    if base == "dict[str,int]":
        if not isinstance(value, dict):
            raise ValueError("expected a mapping")
        if any(isinstance(v, bool) for v in value.values()):
            raise ValueError("expected numbers, got a boolean")
        return {str(k): int(v) for k, v in value.items()}
    if base == "dict[str,list[int]]":
        if not isinstance(value, dict):
            raise ValueError("expected a mapping")
        result: dict[str, list[int]] = {}
        for key, item in value.items():
            if isinstance(item, str) or not isinstance(item, (list, tuple)):
                raise ValueError(f"expected a list of numbers for {key!r}")
            if any(isinstance(number, bool) for number in item):
                raise ValueError("expected numbers, got a boolean")
            result[str(key)] = [int(number) for number in item]
        return result
    if base == "dict[str,str]":
        if not isinstance(value, dict):
            raise ValueError("expected a mapping")
        return {str(k): str(v) for k, v in value.items()}
    if base == "str":
        if isinstance(value, (dict, list, tuple)):
            raise ValueError("expected a string")
        return str(value)
    raise ValueError(f"unsupported field kind {kind!r}")


#: Spellings a hand-edited YAML file may plausibly use for a boolean, on
#: top of the real ``True``/``False`` PyYAML already produces. These matter
#: because *quoting* is the common accident: YAML ``scripting_enabled:
#: "false"`` is the string ``"false"``, not the boolean, and PyYAML is right
#: to hand it over as one.
_TRUE_STRINGS = frozenset({"true", "yes", "on", "1"})
_FALSE_STRINGS = frozenset({"false", "no", "off", "0"})


def _strict_bool(value: Any) -> bool:
    """Parse a config value that must be a boolean, rejecting anything
    ambiguous.

    ``bool(value)`` is the wrong tool here and was actively dangerous: every
    non-empty string is truthy, so a quoted ``"false"`` — the single most
    likely way a user writes a boolean wrong in YAML — evaluated to
    ``True``. For ``scripting_enabled`` that turned an attempt to *disable*
    script execution into leaving it on; for ``supports_vision`` it made a
    profile claim a capability its model does not have.

    Accepts real booleans, the usual textual spellings (case-insensitive,
    whitespace-trimmed), and the integers ``0``/``1``. Everything else
    raises, so the caller warns with the file and field name and falls back
    to the field's own default rather than guessing.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):  # after the bool check: bool is an int subclass
        if value in (0, 1):
            return bool(value)
        raise ValueError(f"expected a boolean, got {value!r}")
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _TRUE_STRINGS:
            return True
        if text in _FALSE_STRINGS:
            return False
    raise ValueError(f"expected a boolean, got {value!r}")


def _coerce_bool(source: str, field_name: str, value: Any, *, default: bool) -> bool:
    """``_strict_bool`` with the standard "warn, name the field, fall back to
    the default" handling every other coercer in this module uses — for
    call sites that read a single field out of a ``dict`` rather than going
    through ``_coerced_fields``' kind table."""
    if value is None:
        return default
    try:
        return _strict_bool(value)
    except (TypeError, ValueError) as exc:
        _logger.warning(
            "%s: %s=%r ignored (%s); using %r instead", source, field_name, value, exc, default
        )
        return default


def _coerce_positive_number(
    source: str, field_name: str, value: Any, *, default: float, kind: type = float
) -> Any:
    """Coerce a numeric config field that must be strictly positive.

    Two failures used to be possible here at once. A quoted
    ``script_timeout_seconds: "30"`` stayed a *string* all the way to
    ``aida.coding.tools._effective_timeout``, where comparing it against a
    number raised a ``TypeError`` mid tool call — far from the config file
    that caused it. And a zero or negative value coerced cleanly but means
    "kill the process before it starts", which is never what someone
    editing a timeout intends.
    """
    if value is None:
        return default
    if isinstance(value, bool):  # bool is an int subclass; never a timeout
        _logger.warning(
            "%s: %s=%r is not a number; using %r instead", source, field_name, value, default
        )
        return default
    try:
        coerced = kind(value)
    except (TypeError, ValueError):
        _logger.warning(
            "%s: %s=%r is not a number; using %r instead", source, field_name, value, default
        )
        return default
    if coerced <= 0:
        _logger.warning(
            "%s: %s=%r must be greater than 0; using %r instead", source, field_name, value, default
        )
        return default
    return coerced


def _coerce_safety_mode(source: str, value: Any) -> str:
    """Coerce a ``safety:`` field, failing closed on anything unrecognized.

    An unknown value used to be stored verbatim and handed to
    ``SafetyGuard``, where it matched neither the ``"relaxed"`` nor the
    ``"confirm"`` branch and therefore skipped confirmation entirely — so a
    typo produced the *weakest* setting rather than the safest one. Fixing
    it here (as well as in the guard itself) is what lets the warning name
    the file and the workspace.
    """
    # Imported inside the function, not at module scope: importing anything
    # from `aida.workspace` runs that package's __init__, which imports
    # `aida.workspace.workspaces`, which imports this module — a real cycle.
    from aida.workspace.safety import SAFETY_MODES

    if value is None:
        return "confirm"
    if isinstance(value, str) and value.strip().lower() in SAFETY_MODES:
        return value.strip().lower()
    _logger.warning(
        "%s: unknown safety=%r (expected %s); using 'confirm' instead",
        source,
        value,
        " or ".join(repr(m) for m in SAFETY_MODES),
    )
    return "confirm"


def _coerce_str_list(
    source: str, field_name: str, value: Any, *, default: list[str] | None = None
) -> list[str]:
    """Coerce a YAML value that should be a list of strings — the guard for
    the scalar-vs-list footgun: a hand-edited ``source_folders: /some/path``
    (scalar instead of list) fed straight to ``list(data.get(...))`` used to
    silently become a list of single characters (``['/', 's', 'o', …]``),
    producing a nonsense allowed-roots list with no warning at all. A bare
    string is almost always "the user meant a one-item list", so it's
    wrapped in one (with a warning telling them to write ``[...]``) rather
    than rejected outright; anything else that isn't a list/tuple (a dict,
    a number, ...) falls back to ``default`` — also warned, same as
    ``_coerce``'s "old/wrong configs must still load" rule."""
    default = list(default) if default is not None else []
    if value is None:
        return default
    if isinstance(value, str):
        _logger.warning(
            "%s: %s=%r is a single string, not a list — treating it as a one-item list "
            "(write it as [%r] in the YAML to make this intentional and silence this warning)",
            source,
            field_name,
            value,
            value,
        )
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    _logger.warning(
        "%s: ignoring %s=%r — expected a list of strings; using the default instead",
        source,
        field_name,
        value,
    )
    return default


def _coerce_optional_number(source: str, field_name: str, value: Any, *, kind: type) -> Any | None:
    """Coerce a YAML value that should be an optional ``int``/``float`` —
    ``None``/missing passes through as ``None`` (the field's "not set, use
    the built-in default" state); a value of the wrong type is dropped
    (warned, same "old/wrong configs must still load" rule as ``_coerce``)
    rather than crashing later, deep inside a provider request, on
    something like a hand-quoted ``max_tokens: "4096"``."""
    if value is None:
        return None
    if (
        isinstance(kind, type) and kind is int and isinstance(value, bool)
    ):  # bool is an int subclass
        _logger.warning(
            "%s: ignoring %s=%r — expected a number, got a boolean", source, field_name, value
        )
        return None
    try:
        return kind(value)
    except (TypeError, ValueError):
        _logger.warning("%s: ignoring %s=%r — expected a number", source, field_name, value)
        return None


def _coerce_optional_positive_number(source: str, field_name: str, value: Any) -> float | None:
    """Like ``_coerce_optional_number`` but also rejects non-positive values
    — a timeout of 0 or negative means "fail before the call even starts",
    never what a config author intends (same reasoning as
    ``_coerce_positive_number``). Unlike that helper, "not set" stays
    ``None`` rather than falling back to some other numeric default: for a
    per-server ``timeout_seconds`` override, ``None`` means "leave whatever
    built-in default the caller already has in effect," which may itself
    change over time — baking a copy of that default in here would drift.
    """
    coerced = _coerce_optional_number(source, field_name, value, kind=float)
    if coerced is not None and coerced <= 0:
        _logger.warning(
            "%s: %s=%r must be greater than 0; ignoring override", source, field_name, value
        )
        return None
    return coerced


def _coerced_fields(
    data: dict[str, Any], field_kinds: dict[str, str], *, source: str
) -> dict[str, Any]:
    """Filter ``data`` down to known keys and coerce each to its declared
    type, dropping (with a warning) anything that can't be coerced so the
    dataclass default applies instead."""
    coerced: dict[str, Any] = {}
    for key, value in (data or {}).items():
        kind = field_kinds.get(key)
        if kind is None:
            continue  # unknown key: forward-compatible by design, silently ignored
        try:
            coerced[key] = _coerce(kind, value)
        except (TypeError, ValueError) as exc:
            _logger.warning(
                "%s: ignoring %s=%r — %s; using the default instead", source, key, value, exc
            )
    return coerced


# --------------------------------------------------------------------------
# config.yaml
# --------------------------------------------------------------------------


#: Allowed values of ``AppConfig.ocr_backend``.
OCR_BACKENDS = ("auto", "off")


@dataclass
class AppConfig:
    """General settings: paths, safety default, UI prefs, log level.

    ``window_*``/``font_size`` (Phase 5): the Qt GUI's persisted window
    state — ``None`` for any ``window_*`` field means "let Qt pick" (first
    run, or a monitor arrangement that no longer fits), so the GUI never
    fails to launch on a stale/foreign geometry.

    U3 (2026-08-22): a ``theme`` field ("system"/"light"/"dark") used to
    live here — stored and round-tripped, but nothing anywhere ever read it
    (a dead, GUI-only setting that was actively confusing to hand-edit).
    Removed rather than wired up: real Qt light/dark theming is a
    meaningfully larger change (a palette/stylesheet pass across every
    widget) than this settings-completeness pass warrants, and every
    consumer already reads the platform's own light/dark mode automatically
    via Qt's native styling. An old ``config.yaml`` with ``theme: ...`` in
    it still loads fine — ``_coerced_fields`` silently ignores unknown
    keys, the same "old configs must always load" rule every other removed/
    renamed field already relies on.
    """

    config_version: int = CURRENT_CONFIG_VERSION
    records_dir: str | None = None  # None -> aida.config.paths.default_records_dir()
    # Bug report: agents/MCP servers were writing temporary files (scripts,
    # downloads, intermediate output) to whatever directory happened to be
    # AIDA's own process cwd, or to the OS temp dir, scattered and hard to
    # find or clean up. One well-known, globally-allowed scratch folder every
    # MCP server subprocess is launched *in* (and told is its TMPDIR/TEMP/
    # TMP), plus a File-menu button to open it. None -> paths.default_scratch_dir().
    scratch_dir: str | None = None
    log_level: str = "INFO"
    default_safety_mode: str = "confirm"  # "relaxed" | "confirm"
    # Phase 6: folders implicitly allowed for every workspace/session, on
    # top of that workspace's own source_folders/target_folder — e.g. a
    # shared reference library the user wants every workspace to be able
    # to read without configuring it per-workspace. Empty by default (no
    # implicit access beyond what each workspace already grants itself).
    # Editable via this config file for v1, same as everything else in
    # Settings dialog v1 that doesn't have its own editor yet.
    allowed_folders: list[str] = field(default_factory=list)
    window_width: int | None = None
    window_height: int | None = None
    window_x: int | None = None
    window_y: int | None = None
    font_size: int = 11
    # GUI session-restore (bug report: "app does not seem to open with last
    # set of settings"): the most recently active workspace/profile, updated
    # every time a session actually starts successfully (MainWindow's
    # _on_session_ready). aida-gui falls back to these when launched with no
    # --workspace/--profile flag, so the app reopens where the user left off
    # instead of landing on "No profile given". Either can be None (no
    # workspace was active, or no session has ever started yet).
    last_workspace_name: str | None = None
    last_profile_name: str | None = None
    # Bug report: a long multi-step analysis (many files, each needing
    # several tool calls) hit AgentLoop's iteration cap mid-task with no
    # way to raise it short of editing code. Mirrors
    # aida.core.agent.DEFAULT_MAX_ITERATIONS's value as this field's
    # default, but is a plain literal here rather than an import — settings
    # must not import core (core.agent already imports
    # aida.config.logging_setup, so the reverse would cycle).
    max_agent_iterations: int = 50
    # Soft budget for how much conversation history is sent to the provider
    # (estimated tokens — aida.core.context.estimate_tokens, ~4 chars each).
    # Nothing used to manage context size at all: self.messages grew for the
    # whole session until the provider rejected the request for length,
    # mid-analysis, with no way back. aida.cli.chat.ChatSession.send now
    # trims whole turns down to this budget before each turn (see
    # aida.core.context.trim_history). 0 disables trimming entirely.
    max_context_tokens: int = 120_000
    # Phase 9: a short, user-editable list of safe shell/python invocations
    # (PLAN.md §5) — union'd with each workspace's own command_allowlist by
    # SafetyGuard.for_workspace, same "global + per-workspace, additive"
    # pattern allowed_folders/source_folders already use. Empty by default
    # (no command is allowlisted anywhere until the user adds one).
    command_allowlist: list[str] = field(default_factory=list)
    # B15: the model was never actually told its own name or anything about
    # the person it's talking to — nothing in the system context ever said
    # "Aida" or the user's name/role, so the model couldn't be addressed
    # naturally or tailor answers to who's asking without the user re-typing
    # it into every workspace's own system_prompt. Global (not per-workspace)
    # since it's the same fact/person regardless of which workspace is
    # active. assistant_name is always injected, even if the user never
    # touches Settings; user_context is empty by default and purely opt-in —
    # a fresh install says nothing about the user until they fill it in.
    assistant_name: str = "Aida"
    user_context: str = ""
    #: The active organization label for new conversations — see
    #: ``aida.config.users``. Empty (the default) means today's behaviour:
    #: nothing is stamped, nothing is filtered, and no path gains a user
    #: segment. Persisted so a shared machine reopens as whoever used it
    #: last, which is a convenience and explicitly *not* a claim about who
    #: is sitting there. Overridden per run by ``--user`` or ``$AIDA_USER``.
    active_user: str = ""
    #: Names the user has declared but that may not (yet) appear on any
    #: conversation. Deriving the list from the conversations alone was not
    #: enough: a session's conversation row is created empty and deleted
    #: again if nothing is ever sent (``_delete_conversation_if_empty``), so
    #: creating a name and then switching away before typing anything made
    #: the name silently disappear. Unioned with the names actually in the
    #: database rather than replacing them, so this can only ever *add* a
    #: name — it can never contradict what the conversations say.
    known_users: list[str] = field(default_factory=list)
    #: Per-user overrides of ``user_context``, keyed by the user label.
    #: ``user_context`` above stays the fallback, so a single-user install
    #: is untouched and a shared machine does not have to fill in an entry
    #: for everybody before anyone gets sensible framing. Empty by default:
    #: an install says nothing about anyone until it is told to.
    user_contexts: dict[str, str] = field(default_factory=dict)
    # Titles of the right-hand session panels (Folders / MCP Servers /
    # Quick Tasks / Workspace Notes) the user has collapsed. Persisted so
    # the column reopens the way they left it — with four panels stacked
    # there, which ones are worth the vertical space is a per-user habit,
    # not something to re-decide on every launch. Unknown titles are
    # ignored on load, so renaming or removing a panel can't break startup.
    # A new install starts with the sections set up once and rarely changed
    # collapsed (their one-line summaries say enough): all seven open do
    # not fit even a tall window. An existing config.yaml keeps its list.
    collapsed_panels: list[str] = field(default_factory=lambda: list(DEFAULT_COLLAPSED_PANELS))
    # How the chat transcript renders tool calls: "hidden" (one dim stub
    # line per run), "grouped" (the default — one collapsible line with
    # the run's tally and timing) or "expanded" (every row visible, the
    # pre-2026-09 behavior). Bug report: a turn with thirty tool calls
    # pushed the actual conversation off-screen; beamline users reading a
    # session do not want them, and Jan debugging one does. The rows are
    # built in every mode, so this only ever changes what is *shown* and
    # can be flipped after the fact — see aida.ui.qt.tool_call_group.
    # Spelled as a literal rather than imported from
    # aida.ui.qt.tool_call_group.DEFAULT_TOOL_CALL_DISPLAY because config
    # must stay importable with no Qt installed (tests/ui/test_qt_contract
    # .py); the two must be kept in step by hand. An unrecognized value
    # falls back to "grouped" at the UI boundary rather than here, so a
    # hand-edited config.yaml cannot blank the transcript.
    tool_call_display: str = "grouped"
    # Widths of the main window's three columns (conversations sidebar /
    # chat / session panels), left to right, as the user last dragged them.
    # Bug report: "Left one is fixed width or hidden ... I cannot fit this
    # on smaller screens." Making the left column draggable is only half an
    # answer if every launch throws the chosen width away — screen size is
    # a property of the machine, so the layout that fits it should be too.
    # Empty means "no saved layout": the window falls back to its default
    # proportions. A saved list whose length no longer matches the number
    # of columns is ignored the same way, so adding or removing a column
    # can't strand a user with a broken layout.
    splitter_sizes: list[int] = field(default_factory=list)
    # Last size ([width, height]) of each configuration dialog, keyed by
    # its class name, so a dialog widened to fit long paths opens that wide
    # next time. Empty: every dialog opens at its default size.
    dialog_sizes: dict[str, list[int]] = field(default_factory=dict)
    # Phase 10 (planning/completed/phase10_scheduling_design.md §7): how long after
    # the user's last interaction the in-app scheduler waits before it will
    # start a due job. Without this, a scheduled run fired the instant it
    # came due — starting a second set of MCP servers and a second session
    # on top of whatever the user was in the middle of, with no indication
    # in the UI that it had happened at all. Measured from the *later* of
    # "last turn ended" and "last keystroke in the input box", so composing
    # a long prompt keeps holding a job off too. GUI-only: `aida schedule
    # watch` has no user session in its process and never defers.
    scheduler_quiet_period_seconds: int = 300
    # How long a job may be held off before the quiet period is waived and
    # it runs anyway. A job that silently never ran all day is a worse
    # failure than a mildly untimely one — but even past this cap a run
    # never starts on top of an actively streaming turn (see
    # aida.core.scheduler_runtime.DeferralRequest.hard). 0 disables the cap
    # entirely: jobs then wait indefinitely for a real idle moment.
    scheduler_max_defer_seconds: int = 3600
    # How the *exported Markdown transcript* renders a tool-result message's
    # text: "full" (the original behavior — the raw tool output verbatim),
    # "summary" (its first line only, truncated) or "off" (the text is
    # omitted entirely; any image/file the tool produced is still copied
    # into the sidecar folder and linked). Bug report: a beamline user
    # running one long instrument-control conversation wanted the on-disk
    # record to read as a clean lab notebook (what was asked, what came
    # back, the figures) without every EPICS readback/JSON dump the agent
    # needed but nobody re-reads. Independent of tool_call_display, which
    # governs the *live* on-screen scrollback, not this durable on-disk
    # record — a user debugging a session live can want Expanded there while
    # keeping the saved transcript at Summary. An unrecognized value falls
    # back to "full" at the point of use (aida.persistence.records), same
    # rule tool_call_display follows, so a hand-edited config.yaml can't
    # blank the transcript.
    transcript_tool_results: str = "full"  # "off" | "summary" | "full"
    # Let the model name each conversation from its own content, instead of
    # leaving it called after the first line the user happened to type
    # (aida.persistence.recorder._derive_title). Bug report: "unless user
    # renames the chat, the chat name is start of the user question —
    # rarely useful." On by default: the call is small, runs once per
    # conversation plus a re-check every few turns, and reuses the active
    # profile, so there is nothing to configure before it works. Turn it
    # off for a metered endpoint, or for a local model slow enough that the
    # extra round trip at the end of a turn is felt.
    auto_title_conversations: bool = True
    # How many turns between re-checks of an existing generated title, so a
    # conversation that drifts onto a different subject stops carrying the
    # name of the old one. Each re-check is one small call, and the model
    # is explicitly asked to keep the current title unless the subject has
    # moved on, so most of them change nothing. The *first* title is
    # generated after the first reply regardless of this value.
    auto_title_interval_turns: int = 5
    # A short reply that announces a next step ("Writing the report now.")
    # but makes no tool call, right after tool work, gets one automatic
    # "continue" message instead of ending the turn (aida.core.agent,
    # looks_like_announced_step). At most two per turn, and shown in the
    # chat. Off: such a reply ends the turn, as any text-only reply does.
    auto_continue_on_stall: bool = True
    # A turn that keeps calling tools without progress gets an automatic
    # message asking it to change approach (aida.core.loop_detection): after
    # this many identical calls with identical results, identical errors from
    # one tool, or new scripts that are near-copies of one already written in
    # the turn. At most three per turn, shown in the chat. 0 turns it off.
    loop_nudge_threshold: int = 3
    # Per-tool limits on how much of one result stays in the conversation,
    # in characters, keyed by a shell-style pattern on the tool name (MCP
    # tools are named "<server>__<tool>"). Added on top of the built-in
    # aida.core.context.DEFAULT_TOOL_RESULT_CAPS (web search: 10,000), and
    # wins over it for the same pattern. Longer results are saved whole to
    # the scratch folder, as for the general per-result cap.
    tool_result_char_caps: dict[str, int] = field(default_factory=dict)
    # How PDF pages without a text layer (scans) are read
    # (aida.documents.ocr.vlm): "auto" sends them, rendered as images, to a
    # model with vision — ocr_profile when set, else the chat profile if it
    # has supports_vision; "off" never converts and says so instead.
    ocr_backend: str = "auto"
    # A provider profile used only for converting pages (for example a small
    # local OCR model). None: use the chat model.
    ocr_profile: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        filtered = _coerced_fields(data, _APP_FIELD_KINDS, source="config.yaml")
        # Values that parse as the right *type* but are nonsensical as
        # *settings* — an iteration cap of 0 means no turn can ever call a
        # tool, a negative context budget means nothing can be sent at all.
        if filtered.get("max_agent_iterations", 1) < 1:
            _logger.warning(
                "config.yaml: max_agent_iterations=%r must be at least 1; using the default instead",
                filtered.pop("max_agent_iterations"),
            )
        if filtered.get("max_context_tokens", 0) < 0:
            _logger.warning(
                "config.yaml: max_context_tokens=%r must not be negative; using the default instead",
                filtered.pop("max_context_tokens"),
            )
        if "assistant_name" in filtered and not filtered["assistant_name"].strip():
            _logger.warning(
                "config.yaml: assistant_name must not be blank; using the default instead"
            )
            filtered.pop("assistant_name")
        # A re-check cadence of 0 or less would ask the model to re-title
        # after every single turn (or continuously), which is both costly
        # and exactly the churn the KEEP sentinel exists to avoid.
        # Switching auto-titling *off* is a separate, explicit setting.
        if filtered.get("auto_title_interval_turns", 1) < 1:
            _logger.warning(
                "config.yaml: auto_title_interval_turns=%r must be at least 1; "
                "using the default instead",
                filtered.pop("auto_title_interval_turns"),
            )
        # 0 is off; 1 would call every tool call a repeat of itself.
        threshold = filtered.get("loop_nudge_threshold", 0)
        if threshold < 0 or threshold == 1:
            _logger.warning(
                "config.yaml: loop_nudge_threshold=%r must be 0 (off) or at least 2; "
                "using the default instead",
                filtered.pop("loop_nudge_threshold"),
            )
        # Both scheduler timings accept 0 (quiet period 0 = never wait for
        # idleness; cap 0 = never waive the quiet period) but neither is
        # meaningful negative.
        for scheduler_field in ("scheduler_quiet_period_seconds", "scheduler_max_defer_seconds"):
            if filtered.get(scheduler_field, 0) < 0:
                _logger.warning(
                    "config.yaml: %s=%r must not be negative; using the default instead",
                    scheduler_field,
                    filtered.pop(scheduler_field),
                )
        # Fail closed, and say so. An unrecognized safety mode used to reach
        # SafetyGuard unchanged, where it matched neither the "relaxed" nor
        # the "confirm" branch and therefore skipped confirmation entirely —
        # a typo silently produced the *weakest* setting. The guard
        # normalizes defensively too now; catching it here is what lets the
        # message name the file and the field.
        # Imported inside the function, not at module scope: importing
        # anything from `aida.workspace` runs that package's __init__, which
        # imports `aida.workspace.workspaces`, which imports this module —
        # a real cycle. The guard that *enforces* the policy still owns the
        # vocabulary; this just borrows it instead of duplicating literals
        # that would then be free to drift apart.
        from aida.workspace.safety import SAFETY_MODES

        if (
            "default_safety_mode" in filtered
            and filtered["default_safety_mode"] not in SAFETY_MODES
        ):
            _logger.warning(
                "config.yaml: unknown default_safety_mode %r (expected %s); using 'confirm' instead",
                filtered["default_safety_mode"],
                " or ".join(repr(m) for m in SAFETY_MODES),
            )
            filtered["default_safety_mode"] = "confirm"
        if filtered.get("ocr_backend", "auto") not in OCR_BACKENDS:
            _logger.warning(
                "config.yaml: unknown ocr_backend %r (expected %s); using 'auto' instead",
                filtered["ocr_backend"],
                " or ".join(repr(m) for m in OCR_BACKENDS),
            )
            filtered["ocr_backend"] = "auto"
        return cls(**filtered)

    def context_for_user(self, user: str | None) -> str:
        """The personal-context text for ``user``, falling back to the
        install-wide ``user_context``.

        A fallback rather than a replacement on purpose: on a shared
        machine the useful framing is usually "this is a USAXS beamline,
        these are the instruments" — true for everyone — with at most a
        line or two that differs per person. Requiring an entry per user
        before anyone got any context would make the common case worse to
        get the rare one right.
        """
        if user:
            specific = self.user_contexts.get(user)
            if specific and specific.strip():
                return specific
        return self.user_context

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_version": self.config_version,
            "records_dir": self.records_dir,
            "scratch_dir": self.scratch_dir,
            "log_level": self.log_level,
            "default_safety_mode": self.default_safety_mode,
            "allowed_folders": self.allowed_folders,
            "window_width": self.window_width,
            "window_height": self.window_height,
            "window_x": self.window_x,
            "window_y": self.window_y,
            "font_size": self.font_size,
            "last_workspace_name": self.last_workspace_name,
            "last_profile_name": self.last_profile_name,
            "max_agent_iterations": self.max_agent_iterations,
            "max_context_tokens": self.max_context_tokens,
            "command_allowlist": self.command_allowlist,
            "assistant_name": self.assistant_name,
            "user_context": self.user_context,
            "active_user": self.active_user,
            "known_users": self.known_users,
            "user_contexts": self.user_contexts,
            "collapsed_panels": self.collapsed_panels,
            "tool_call_display": self.tool_call_display,
            "splitter_sizes": self.splitter_sizes,
            "dialog_sizes": self.dialog_sizes,
            "scheduler_quiet_period_seconds": self.scheduler_quiet_period_seconds,
            "scheduler_max_defer_seconds": self.scheduler_max_defer_seconds,
            "transcript_tool_results": self.transcript_tool_results,
            "auto_title_conversations": self.auto_title_conversations,
            "auto_title_interval_turns": self.auto_title_interval_turns,
            "auto_continue_on_stall": self.auto_continue_on_stall,
            "loop_nudge_threshold": self.loop_nudge_threshold,
            "tool_result_char_caps": self.tool_result_char_caps,
            "ocr_backend": self.ocr_backend,
            "ocr_profile": self.ocr_profile,
        }


#: Declared type of every ``AppConfig`` field, for ``from_dict``'s coercion
#: pass — a ``?`` suffix means the field also accepts ``None``. A field
#: missing from this map would silently stop being loadable from
#: ``config.yaml``, so ``tests/test_settings.py`` asserts the two stay in
#: sync.
_APP_FIELD_KINDS: dict[str, str] = {
    "config_version": "int",
    "records_dir": "str?",
    "scratch_dir": "str?",
    "log_level": "str",
    "default_safety_mode": "str",
    "allowed_folders": "list[str]",
    "window_width": "int?",
    "window_height": "int?",
    "window_x": "int?",
    "window_y": "int?",
    "font_size": "int",
    "last_workspace_name": "str?",
    "last_profile_name": "str?",
    "max_agent_iterations": "int",
    "max_context_tokens": "int",
    "command_allowlist": "list[str]",
    "assistant_name": "str",
    "user_context": "str",
    "active_user": "str",
    "known_users": "list[str]",
    "user_contexts": "dict[str,str]",
    "collapsed_panels": "list[str]",
    "tool_call_display": "str",
    "splitter_sizes": "list[int]",
    "dialog_sizes": "dict[str,list[int]]",
    "scheduler_quiet_period_seconds": "int",
    "scheduler_max_defer_seconds": "int",
    "transcript_tool_results": "str",
    "auto_title_conversations": "bool",
    "auto_title_interval_turns": "int",
    "auto_continue_on_stall": "bool",
    "loop_nudge_threshold": "int",
    "tool_result_char_caps": "dict[str,int]",
    "ocr_backend": "str",
    "ocr_profile": "str?",
}


# --------------------------------------------------------------------------
# providers.yaml
# --------------------------------------------------------------------------


@dataclass
class ProviderProfile:
    """A named provider profile. NO secrets inline — secret refs only.

    ``max_tokens``/``temperature`` (B2): per-profile sampling defaults —
    PLAN.md §4 always described a profile as including these ("provider
    type, base URL, model name, secret reference, sampling defaults,
    capability notes"), but there was nowhere to put them until now.
    ``None`` means "use the built-in default" (``CompletionSettings``'s own
    defaults — temperature 0.7, provider-default max_tokens), so an
    existing profile with neither set behaves exactly as before.

    ``usd_per_m_input``/``usd_per_m_output`` (B2): this profile's actual
    billing rate, for an honest ``estimate_cost_usd`` — the previous single
    fixed rate applied to every profile alike, which is actively misleading
    for a free local model. ``None`` falls back to the same fixed default
    rate as before.

    ``supports_vision`` (B1): opt-in per profile, default ``False`` — not
    every endpoint AIDA talks to understands image content blocks (a small
    text-only local model can error on one), so this is never assumed from
    ``kind`` alone. Set it ``true`` on a Claude/Argo profile, or an
    Ollama/LM Studio profile actually running a vision-capable model, to
    have tool-result plots and GUI-attached images actually reach the
    model — see ``aida.providers.vision``.

    ``context_window`` (PLAN.md §1.3, planning/completed/context_management.md §3.1):
    the model's TOTAL context window, in tokens — ``None`` falls back to
    ``AppConfig.max_context_tokens`` (the same global number every profile
    used unconditionally before this), so an existing profile that never
    sets it behaves exactly as before. **Not the same field as
    ``max_tokens``**: ``max_tokens`` caps the *output* this profile
    generates; ``context_window`` is the model's *total* window that the
    output, the conversation history, and the tool schemas all have to fit
    inside together — see ``aida.core.context.history_budget``. Set this
    per profile once tool-schema and per-model accounting matter (a 128k
    local model is unsafe on the 120k global default once ~10k of tool
    schemas are counted; a 1M cloud window wastes ~88% of itself under that
    same default).
    """

    name: str
    kind: str = "openai_compat"  # "openai_compat" | "anthropic"
    base_url: str | None = None
    model: str = ""
    secret_ref: str | None = None  # key into aida.config.secrets, not a value
    capability_notes: str = ""
    max_tokens: int | None = None
    temperature: float | None = None
    usd_per_m_input: float | None = None
    usd_per_m_output: float | None = None
    supports_vision: bool = False
    context_window: int | None = None

    @classmethod
    def from_dict(cls, name: str, data: dict[str, Any]) -> ProviderProfile:
        source = f"providers.yaml (profile {name!r})"
        return cls(
            name=name,
            kind=data.get("kind", "openai_compat"),
            base_url=data.get("base_url"),
            model=data.get("model", ""),
            secret_ref=data.get("secret_ref"),
            capability_notes=data.get("capability_notes", ""),
            max_tokens=_coerce_optional_number(
                source, "max_tokens", data.get("max_tokens"), kind=int
            ),
            temperature=_coerce_optional_number(
                source, "temperature", data.get("temperature"), kind=float
            ),
            usd_per_m_input=_coerce_optional_number(
                source, "usd_per_m_input", data.get("usd_per_m_input"), kind=float
            ),
            usd_per_m_output=_coerce_optional_number(
                source, "usd_per_m_output", data.get("usd_per_m_output"), kind=float
            ),
            supports_vision=_coerce_bool(
                source, "supports_vision", data.get("supports_vision"), default=False
            ),
            context_window=_coerce_optional_number(
                source, "context_window", data.get("context_window"), kind=int
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "base_url": self.base_url,
            "model": self.model,
            "secret_ref": self.secret_ref,
            "capability_notes": self.capability_notes,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "usd_per_m_input": self.usd_per_m_input,
            "usd_per_m_output": self.usd_per_m_output,
            "supports_vision": self.supports_vision,
            "context_window": self.context_window,
        }


@dataclass
class EmbeddingProfile:
    """A named embedding profile (Phase 8) — mirrors ``ProviderProfile``
    field-for-field rather than reusing it: embedding profiles have a
    different capability (turning text into vectors, not chat) and a
    different validation site (``aida.knowledge.rag``), even though today
    there's only one ``kind`` ("openai_compat" — covers Ollama, LM Studio,
    OpenAI, and Argo's cloud embeddings proxy, the same ``base_url``
    override pattern ``AnthropicProvider``/``OpenAICompatProvider`` already
    use). NO secrets inline here either — ``secret_ref`` only.
    """

    name: str
    kind: str = "openai_compat"
    base_url: str | None = None
    model: str = ""
    secret_ref: str | None = None
    capability_notes: str = ""

    @classmethod
    def from_dict(cls, name: str, data: dict[str, Any]) -> EmbeddingProfile:
        return cls(
            name=name,
            kind=data.get("kind", "openai_compat"),
            base_url=data.get("base_url"),
            model=data.get("model", ""),
            secret_ref=data.get("secret_ref"),
            capability_notes=data.get("capability_notes", ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "base_url": self.base_url,
            "model": self.model,
            "secret_ref": self.secret_ref,
            "capability_notes": self.capability_notes,
        }


@dataclass
class ProvidersConfig:
    config_version: int = CURRENT_CONFIG_VERSION
    profiles: dict[str, ProviderProfile] = field(default_factory=dict)
    embedding_profiles: dict[str, EmbeddingProfile] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProvidersConfig:
        data = data or {}
        profiles = {
            name: ProviderProfile.from_dict(name, pdata)
            for name, pdata in (data.get("profiles") or {}).items()
        }
        embedding_profiles = {
            name: EmbeddingProfile.from_dict(name, pdata)
            for name, pdata in (data.get("embedding_profiles") or {}).items()
        }
        return cls(
            config_version=data.get("config_version", CURRENT_CONFIG_VERSION),
            profiles=profiles,
            embedding_profiles=embedding_profiles,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_version": self.config_version,
            "profiles": {name: p.to_dict() for name, p in self.profiles.items()},
            "embedding_profiles": {
                name: p.to_dict() for name, p in self.embedding_profiles.items()
            },
        }


# --------------------------------------------------------------------------
# workspaces.yaml
# --------------------------------------------------------------------------


@dataclass
class QuickTask:
    """One saved routine-task prompt template (B14 — user request: "some
    workspaces may have set of routine tasks which I would like to add to
    some kind of quick selection methods... at least 5-10 slots"). ``name``
    is the short label shown in the Quick Tasks panel; ``text`` is the
    (often multi-line) prompt dropped into the input box on double-click,
    for the user to review/fill in details before sending — never sent
    automatically."""

    name: str
    text: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QuickTask:
        return cls(name=str(data.get("name", "")), text=str(data.get("text", "")))

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "text": self.text}


def _coerce_quick_tasks(source: str, value: Any) -> list[QuickTask]:
    """Same "old/hand-edited configs must always load, warn rather than
    crash" rule as ``_coerce_str_list`` — a malformed entry (not a dict, or
    missing ``name``/``text``) is skipped with a warning rather than
    aborting the whole workspace load. No slot-count limit is enforced
    here: the Quick Tasks panel's own Add dialog is what caps new entries
    at ``aida.ui.qt.quick_tasks_panel.MAX_QUICK_TASKS`` — a hand-edited
    ``workspaces.yaml`` with more than that still loads every one of them,
    same "don't silently truncate data the user put there" stance as the
    rest of this module."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        _logger.warning("%s: quick_tasks must be a list — ignoring", source)
        return []
    tasks: list[QuickTask] = []
    for item in value:
        if not isinstance(item, dict) or not item.get("name") or not item.get("text"):
            _logger.warning(
                "%s: skipping malformed quick_tasks entry %r (need 'name' and 'text')", source, item
            )
            continue
        tasks.append(QuickTask.from_dict(item))
    return tasks


_mistral_note_logged = False


def _note_mistral_removed(source: str) -> None:
    """Say once that a workspace's ``use_ocr`` no longer does anything: the
    Mistral OCR backend it switched on was removed, and scanned pages are now
    converted by a vision model per ``AppConfig.ocr_backend``. The key is
    dropped the next time the file is saved."""
    global _mistral_note_logged
    if _mistral_note_logged:
        return
    _mistral_note_logged = True
    _logger.info(
        "%s: use_ocr is no longer used — Mistral OCR was removed; scanned PDF pages are "
        "converted with a vision model (ocr_backend in config.yaml)",
        source,
    )


@dataclass
class WorkspaceConfig:
    name: str
    profile: str | None = None
    source_folders: list[str] = field(default_factory=list)
    target_folder: str | None = None
    sidecar_folder_name: str = "figures"
    mcp_group: str = "none"
    skills: list[str] = field(default_factory=list)
    system_prompt: str | None = None
    safety: str = "confirm"  # "relaxed" | "confirm"
    #: Names into KnowledgeConfig.knowledge_bases (Phase 8) — same
    #: "referenced by name, resolved at session-start" pattern as `skills`.
    knowledge_bases: list[str] = field(default_factory=list)
    #: Phase 9: union'd with AppConfig.command_allowlist by
    #: SafetyGuard.for_workspace — see that field's docstring.
    command_allowlist: list[str] = field(default_factory=list)
    #: Phase 9: path straight to a conda/venv env's python executable (e.g.
    #: "~/miniconda3/envs/aievaluator/bin/python") — not a conda env *name*,
    #: since AIDA would then need to know how to shell into `conda activate`
    #: (fragile, shell/platform-dependent). None means "use whatever AIDA's
    #: own process is running under" (sys.executable).
    python_interpreter: str | None = None
    #: Phase 9: per-workspace on/off switch for run_python_script/
    #: run_command — a workspace with nothing to run in (or that shouldn't
    #: run anything) can turn this off entirely, independent of the command
    #: allowlist (an empty allowlist already blocks run_command; this also
    #: blocks run_python_script, which isn't allowlist-gated the same way).
    scripting_enabled: bool = True
    #: Phase 9: a folder of plain .py files with docstrings (the
    #: BeamlineAdvisor pattern — could point at an external templates repo,
    #: e.g. bits-usaxs, not necessarily under target_folder). None means no
    #: templates for this workspace.
    templates_dir: str | None = None
    #: Phase 9: where run_python_script-able scripts get saved from the
    #: code editor. None means "<target_folder>/saved_scripts" — same
    #: "configurable override, sensible default under target_folder"
    #: shape as sidecar_folder_name, just a full path rather than a bare
    #: name since a saved-scripts location may reasonably live outside
    #: target_folder too.
    saved_scripts_dir: str | None = None
    #: B5: run_python_script/run_command were pinned to
    #: aida.coding.runner.DEFAULT_RUN_TIMEOUT_SECONDS (30s, mirrored here as
    #: the literal default — aida.config is a leaf module and does not
    #: import from aida.coding) with no way to raise it, a real problem for
    #: a workspace whose scripts legitimately run long (e.g. a
    #: multi-minute reduction/fit). Per-workspace rather than global: one
    #: workspace's long-running jobs shouldn't force every other workspace
    #: to wait as long for a runaway/hung script to be killed.
    script_timeout_seconds: float = 30.0
    #: B14: workspace-scoped routine-task prompt templates, surfaced in the
    #: GUI's Quick Tasks panel. Empty by default (no quick tasks until the
    #: user adds one via the panel, or hand-edits workspaces.yaml).
    quick_tasks: list[QuickTask] = field(default_factory=list)
    #: Free-form scratch notes for this workspace, edited in the GUI's Notes
    #: panel (user request: "users really need a workspace notepad ... space
    #: for notes to make while they are working, so they can note what to do
    #: next or what they observed and needs fixing"). Deliberately
    #: *private*: never added to the system prompt and not readable by any
    #: tool, so nothing typed here costs tokens or steers the model.
    notes: str = ""

    @classmethod
    def from_dict(cls, name: str, data: dict[str, Any]) -> WorkspaceConfig:
        source = f"workspaces.yaml (workspace {name!r})"
        if "use_ocr" in data:
            _note_mistral_removed(source)
        return cls(
            name=name,
            profile=data.get("profile"),
            source_folders=_coerce_str_list(source, "source_folders", data.get("source_folders")),
            target_folder=data.get("target_folder"),
            sidecar_folder_name=data.get("sidecar_folder_name", "figures"),
            mcp_group=data.get("mcp_group", "none"),
            skills=_coerce_str_list(source, "skills", data.get("skills")),
            system_prompt=data.get("system_prompt"),
            safety=_coerce_safety_mode(source, data.get("safety")),
            knowledge_bases=_coerce_str_list(
                source, "knowledge_bases", data.get("knowledge_bases")
            ),
            command_allowlist=_coerce_str_list(
                source, "command_allowlist", data.get("command_allowlist")
            ),
            python_interpreter=data.get("python_interpreter"),
            scripting_enabled=_coerce_bool(
                source, "scripting_enabled", data.get("scripting_enabled"), default=True
            ),
            templates_dir=data.get("templates_dir"),
            saved_scripts_dir=data.get("saved_scripts_dir"),
            script_timeout_seconds=_coerce_positive_number(
                source, "script_timeout_seconds", data.get("script_timeout_seconds"), default=30.0
            ),
            quick_tasks=_coerce_quick_tasks(source, data.get("quick_tasks")),
            notes=str(data.get("notes") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile": self.profile,
            "source_folders": self.source_folders,
            "target_folder": self.target_folder,
            "sidecar_folder_name": self.sidecar_folder_name,
            "mcp_group": self.mcp_group,
            "skills": self.skills,
            "system_prompt": self.system_prompt,
            "safety": self.safety,
            "knowledge_bases": self.knowledge_bases,
            "command_allowlist": self.command_allowlist,
            "python_interpreter": self.python_interpreter,
            "scripting_enabled": self.scripting_enabled,
            "templates_dir": self.templates_dir,
            "saved_scripts_dir": self.saved_scripts_dir,
            "script_timeout_seconds": self.script_timeout_seconds,
            "quick_tasks": [task.to_dict() for task in self.quick_tasks],
            "notes": self.notes,
        }

    def resolved_saved_scripts_dir(self) -> str | None:
        """``saved_scripts_dir`` if set, else ``<target_folder>/saved_scripts``
        — ``None`` if neither is configured (nowhere to save a script)."""
        if self.saved_scripts_dir:
            return self.saved_scripts_dir
        if self.target_folder:
            return str(Path(self.target_folder) / "saved_scripts")
        return None


@dataclass
class WorkspacesConfig:
    config_version: int = CURRENT_CONFIG_VERSION
    workspaces: dict[str, WorkspaceConfig] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorkspacesConfig:
        data = data or {}
        workspaces = {
            name: WorkspaceConfig.from_dict(name, wdata)
            for name, wdata in (data.get("workspaces") or {}).items()
        }
        return cls(
            config_version=data.get("config_version", CURRENT_CONFIG_VERSION),
            workspaces=workspaces,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_version": self.config_version,
            "workspaces": {name: w.to_dict() for name, w in self.workspaces.items()},
        }


# --------------------------------------------------------------------------
# mcp.json (standard-style + aida extras)
# --------------------------------------------------------------------------


#: Keys ``McpServerConfig`` models explicitly — everything else in a raw
#: server dict is preserved verbatim in ``extra`` rather than discarded.
_KNOWN_SERVER_KEYS = {
    "command",
    "args",
    "env",
    "type",
    "url",
    "headers",
    "groups",
    "skills",
    "disabled_tools",
    "confirm_tools",
    "timeout_seconds",
}

#: The two transports ``McpServerHandle`` knows how to speak. "stdio" is the
#: default (and the only one AIDA supported before remote/streamable-HTTP
#: servers existed) so an old ``mcp.json`` with no ``type`` key at all keeps
#: behaving exactly as it always did.
_MCP_SERVER_TYPES = ("stdio", "http")


def _coerce_mcp_server_type(source: str, value: Any) -> str:
    """Coerce a server's ``type:`` field, failing closed to ``"stdio"`` on
    anything unrecognized — same "never crash on bad input, warn and use a
    safe default" shape as ``_coerce_safety_mode``. Falling back to
    ``"stdio"`` here specifically (rather than e.g. refusing to load the
    server) matters because it's the transport AIDA has always supported;
    an unrecognized value is far more likely to be a typo than an intent to
    use a transport that doesn't exist yet.
    """
    if value is None:
        return "stdio"
    if isinstance(value, str) and value.strip().lower() in _MCP_SERVER_TYPES:
        return value.strip().lower()
    _logger.warning(
        "%s: unknown type=%r (expected %s); using 'stdio' instead",
        source,
        value,
        " or ".join(repr(t) for t in _MCP_SERVER_TYPES),
    )
    return "stdio"


@dataclass
class McpServerConfig:
    """One MCP server's config. ``groups``/``skills``/``disabled_tools``/
    ``confirm_tools`` are AIDA's own extensions to the standard-style
    ``mcp.json`` shape (PLAN.md §4: "AIDA-specific keys live in a parallel
    section or per-server extension block that other clients ignore").

    ``type``/``url``/``headers`` select and configure the transport
    (``aida.mcp.server.McpServerHandle``): ``type: "stdio"`` (the default)
    launches ``command``/``args``/``env`` as a local subprocess exactly as
    before; ``type: "http"`` connects to a remote streamable-HTTP MCP
    server at ``url`` instead, with ``command``/``args``/``env`` ignored
    and ``headers`` sent on every request (e.g. ``Authorization: Bearer
    ...``) — same ``keyring:NAME``/``secret:NAME`` deferred-secret values
    as ``env`` supports, see ``resolve_env_secrets``.

    ``extra`` (Phase 7) holds every key a real-world ``mcp.json`` entry may
    carry that AIDA doesn't model — a Claude-Desktop-exported config
    routinely has ``disabled``, ``autoApprove``, ``cwd``, etc. Before this
    field existed, ``from_dict``/``to_dict`` only round-tripped the 5 (now
    10) known keys: loading such a file never errored
    (``test_existing_claude_desktop_mcp_json_loads_unmodified``), but the
    *first* GUI/CLI save afterward silently deleted every key it didn't
    recognize — a real bug given Phase 7's own acceptance criteria
    ("Config roundtrip: GUI edits -> mcp.json -> reload identical" and
    "Import an existing Claude Desktop mcp.json"). ``to_dict`` starts from
    ``extra`` and layers the modeled fields on top, so a real edit to a
    known field always wins over stale extra data, but nothing unknown is
    ever destroyed by a round trip through AIDA.
    """

    name: str
    command: str = ""
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    #: Transport: "stdio" (default, local subprocess) or "http" (remote
    #: streamable-HTTP server at `url`) — see class docstring.
    type: str = "stdio"
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    groups: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    #: Tool names never offered to the model — its schema isn't even sent
    #: (`aida.mcp.manager.McpManager`), so a disabled tool is invisible to
    #: the LLM entirely, not merely refused if called.
    disabled_tools: list[str] = field(default_factory=list)
    #: Tool names that require a confirm_callback approval before every
    #: call, even in a "relaxed" workspace — independent of
    #: `aida.workspace.safety.SafetyGuard`'s own mode, for tools whose risk
    #: isn't about the filesystem (e.g. an instrument-control write).
    confirm_tools: list[str] = field(default_factory=list)
    #: Per-server override of one tool call's wall-clock budget. ``None``
    #: (the default — most servers don't need one) leaves
    #: ``aida.mcp.server.McpServerHandle.DEFAULT_CALL_TIMEOUT_SECONDS`` (60s)
    #: in effect. A pyIrena size-distribution/modeling run over a real data
    #: folder, or a Playwright wait on a slow page, can legitimately run
    #: longer than that — same per-workspace escape hatch
    #: ``script_timeout_seconds`` already gives ``run_python_script``/
    #: ``run_command``, just missing for MCP until now.
    timeout_seconds: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, name: str, data: dict[str, Any]) -> McpServerConfig:
        extra = {k: v for k, v in data.items() if k not in _KNOWN_SERVER_KEYS}
        source = f"mcp.json (server {name!r})"
        return cls(
            name=name,
            command=data.get("command", ""),
            args=_coerce_str_list(source, "args", data.get("args")),
            env=dict(data.get("env", {})),
            type=_coerce_mcp_server_type(source, data.get("type")),
            url=data.get("url", ""),
            headers=dict(data.get("headers", {})),
            groups=_coerce_str_list(source, "groups", data.get("groups")),
            skills=_coerce_str_list(source, "skills", data.get("skills")),
            disabled_tools=_coerce_str_list(source, "disabled_tools", data.get("disabled_tools")),
            confirm_tools=_coerce_str_list(source, "confirm_tools", data.get("confirm_tools")),
            timeout_seconds=_coerce_optional_positive_number(
                source, "timeout_seconds", data.get("timeout_seconds")
            ),
            extra=extra,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.extra,
            "command": self.command,
            "args": self.args,
            "env": self.env,
            "type": self.type,
            "url": self.url,
            "headers": self.headers,
            "groups": self.groups,
            "skills": self.skills,
            "disabled_tools": self.disabled_tools,
            "confirm_tools": self.confirm_tools,
            "timeout_seconds": self.timeout_seconds,
        }


@dataclass
class McpConfig:
    config_version: int = CURRENT_CONFIG_VERSION
    servers: dict[str, McpServerConfig] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> McpConfig:
        data = data or {}
        servers = {
            name: McpServerConfig.from_dict(name, sdata)
            for name, sdata in (data.get("mcpServers") or {}).items()
        }
        return cls(
            config_version=data.get("config_version", CURRENT_CONFIG_VERSION),
            servers=servers,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_version": self.config_version,
            "mcpServers": {name: s.to_dict() for name, s in self.servers.items()},
        }


# --------------------------------------------------------------------------
# knowledge.yaml (Phase 8)
# --------------------------------------------------------------------------


@dataclass
class KnowledgeBaseConfig:
    """One RAG knowledge base: which folders (or individual files — see
    ``source_folders``) to index and with which embedding profile. An
    Obsidian vault is just a folder of ``.md`` files here — no separate
    "vault" source type; heading-aware Markdown chunking
    (``aida.knowledge.rag.chunking``) already handles that structure, so a
    vault needs nothing beyond listing its path in ``source_folders``.
    """

    name: str
    #: Each entry may be a folder (walked recursively) or a path to one
    #: individual file — "index just this one file" is a real request that
    #: shouldn't require making a folder for it
    #: (``aida.knowledge.rag.ingest._discover_files``). Kept as a single
    #: list/field named after the common case rather than splitting into
    #: two fields; a `.md`-file entry chunks the same heading-aware way a
    #: folder's `.md` files do.
    source_folders: list[str] = field(default_factory=list)
    embedding_profile: str | None = None
    chunk_size: int = 1000
    chunk_overlap: int = 150

    @classmethod
    def from_dict(cls, name: str, data: dict[str, Any]) -> KnowledgeBaseConfig:
        return cls(
            name=name,
            source_folders=_coerce_str_list(
                f"knowledge.yaml (knowledge base {name!r})",
                "source_folders",
                data.get("source_folders"),
            ),
            embedding_profile=data.get("embedding_profile"),
            chunk_size=data.get("chunk_size", 1000),
            chunk_overlap=data.get("chunk_overlap", 150),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_folders": self.source_folders,
            "embedding_profile": self.embedding_profile,
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
        }


@dataclass
class KnowledgeConfig:
    config_version: int = CURRENT_CONFIG_VERSION
    knowledge_bases: dict[str, KnowledgeBaseConfig] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> KnowledgeConfig:
        data = data or {}
        knowledge_bases = {
            name: KnowledgeBaseConfig.from_dict(name, kdata)
            for name, kdata in (data.get("knowledge_bases") or {}).items()
        }
        return cls(
            config_version=data.get("config_version", CURRENT_CONFIG_VERSION),
            knowledge_bases=knowledge_bases,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_version": self.config_version,
            "knowledge_bases": {name: k.to_dict() for name, k in self.knowledge_bases.items()},
        }


# --------------------------------------------------------------------------
# workflows/NAME.yaml (Phase 10 — planning/completed/phase10_scheduling_design.md §4)
# --------------------------------------------------------------------------

#: Pass limit of a repeating workflow step when its YAML gives none.
DEFAULT_MAX_PASSES = 20


@dataclass
class WorkflowStep:
    """One prompt in a workflow. ``prompt`` may reference ``{placeholder}``
    names resolved from the workflow's own ``vars`` plus any ``--var``
    override at run time (``aida.core.workflows.run_workflow``).
    ``expect_files`` is the only assertion a step can make — a list of glob
    patterns checked against the workspace's target folder after the step
    completes; an empty list means "no assertion, whatever the agent did is
    accepted." Deliberately not a richer expression language — see the
    design doc's §10 "out of scope, deliberately".

    ``repeat_until`` makes the step a *repeating* step: it is sent again,
    each pass starting from a cleared context, until a file matching that
    glob pattern appears in the target folder, for at most ``max_passes``
    passes. It is for long batch jobs that keep their progress in a state
    file (``aida.core.workflows._run_repeating_step``)."""

    prompt: str
    expect_files: list[str] = field(default_factory=list)
    #: Glob pattern, checked in the workspace's target folder after each
    #: pass, whose first match ends a repeating step. ``None``: run once.
    repeat_until: str | None = None
    #: Upper bound on the passes of a repeating step; reaching it without a
    #: ``repeat_until`` match fails the step. Ignored for a one-pass step.
    max_passes: int = DEFAULT_MAX_PASSES

    @classmethod
    def from_dict(cls, source: str, data: dict[str, Any]) -> WorkflowStep:
        raw_until = data.get("repeat_until")
        if raw_until is not None and not isinstance(raw_until, str):
            _logger.warning(
                "%s: repeat_until must be one glob pattern (a string) — ignoring %r",
                source,
                raw_until,
            )
            raw_until = None
        repeat_until = raw_until.strip() if raw_until else None
        if not repeat_until and data.get("max_passes") is not None:
            _logger.warning("%s: max_passes has no effect without repeat_until", source)
        return cls(
            prompt=str(data.get("prompt", "")),
            expect_files=_coerce_str_list(source, "expect_files", data.get("expect_files")),
            repeat_until=repeat_until or None,
            max_passes=_coerce_positive_number(
                source, "max_passes", data.get("max_passes"), default=DEFAULT_MAX_PASSES, kind=int
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"prompt": self.prompt, "expect_files": self.expect_files}
        # Written only for a repeating step, so a one-pass step saves exactly
        # as it did before these fields existed.
        if self.repeat_until:
            data["repeat_until"] = self.repeat_until
            data["max_passes"] = self.max_passes
        return data


def _coerce_workflow_steps(source: str, value: Any) -> list[WorkflowStep]:
    """Same "warn and skip a malformed entry rather than abort the whole
    load" rule as ``_coerce_quick_tasks`` — a workflow YAML is hand-edited
    at least as often as ``workspaces.yaml``."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        _logger.warning("%s: steps must be a list — ignoring", source)
        return []
    steps: list[WorkflowStep] = []
    for item in value:
        if not isinstance(item, dict) or not item.get("prompt"):
            _logger.warning("%s: skipping malformed step %r (need a 'prompt')", source, item)
            continue
        steps.append(WorkflowStep.from_dict(source, item))
    return steps


@dataclass
class WorkflowConfig:
    """A stored named workflow: a workspace plus an ordered list of prompt
    steps, run as turns of one shared ``ChatSession`` — one file per
    workflow under ``~/.aida/workflows/NAME.yaml``, unlike every other
    config section here, because a workflow is an editable document a user
    hand-writes or the GUI's "save conversation as workflow" produces, not
    a row in a shared list (design doc §4)."""

    name: str
    description: str = ""
    workspace: str = ""
    profile: str | None = None
    mcp_group: str | None = None
    #: Default values for ``{placeholder}`` names in step prompts;
    #: ``aida workflow run NAME --var key=value`` overrides these per run.
    vars: dict[str, str] = field(default_factory=dict)
    #: MCP tool names (namespaced ``server__tool``) this workflow accepts
    #: responsibility for running unattended despite a per-tool
    #: "confirm before run" flag — see
    #: ``aida.core.headless.build_headless_confirm_callback``.
    preapproved_tools: list[str] = field(default_factory=list)
    steps: list[WorkflowStep] = field(default_factory=list)

    @classmethod
    def from_dict(cls, name: str, data: dict[str, Any]) -> WorkflowConfig:
        source = f"workflows/{name}.yaml"
        raw_vars = data.get("vars") or {}
        vars_ = {str(k): str(v) for k, v in raw_vars.items()} if isinstance(raw_vars, dict) else {}
        if raw_vars and not isinstance(raw_vars, dict):
            _logger.warning("%s: vars must be a mapping — ignoring", source)
        return cls(
            name=name,
            description=str(data.get("description") or ""),
            workspace=str(data.get("workspace") or ""),
            profile=data.get("profile"),
            mcp_group=data.get("mcp_group"),
            vars=vars_,
            preapproved_tools=_coerce_str_list(
                source, "preapproved_tools", data.get("preapproved_tools")
            ),
            steps=_coerce_workflow_steps(source, data.get("steps")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "workspace": self.workspace,
            "profile": self.profile,
            "mcp_group": self.mcp_group,
            "vars": self.vars,
            "preapproved_tools": self.preapproved_tools,
            "steps": [step.to_dict() for step in self.steps],
        }


# --------------------------------------------------------------------------
# schedules.yaml (Phase 10)
# --------------------------------------------------------------------------


@dataclass
class ScheduleEntry:
    """One entry in ``schedules.yaml``: which workflow, when, and under what
    unattended-confirmation policy. Exactly one of ``at``/``every`` is
    expected to be set — enforced by ``aida.core.scheduling`` at the point
    a schedule is actually used, not here (this module's job is loading the
    file safely, never rejecting it outright). Last-fired/status is
    deliberately NOT a field here — that is machine-written run history,
    kept in SQLite (``aida.persistence.store.ScheduleRunStore``) so this
    user-edited file is never rewritten by the scheduler itself."""

    name: str
    workflow: str = ""
    #: "HH:MM" local time, once a day.
    at: str | None = None
    #: A duration like "30m", "4h", "24h".
    every: str | None = None
    #: Only "in-app" exists today (design doc §6: OS-scheduler installers
    #: are deliberately not built yet); kept as a field rather than a
    #: hardcoded assumption so a future "system" trigger is a config change,
    #: not a schema change.
    trigger: str = "in-app"
    vars: dict[str, str] = field(default_factory=dict)
    preapproved_tools: list[str] = field(default_factory=list)
    #: Mirrors ``aida run --yes-in-allowed`` — narrows the workflow's own
    #: workspace safety mode for this schedule's unattended runs; never
    #: widens it. See ``aida.core.headless``.
    yes_in_allowed: bool = False
    enabled: bool = True
    #: Pin every fire of this schedule to one ``ChatSession`` instead of
    #: starting a fresh one each time (e.g. an hourly check-and-plot
    #: schedule that would otherwise flood the sidebar with near-identical
    #: chats overnight). *Policy* only — which conversation is currently
    #: pinned is machine-written run state, kept in SQLite
    #: (``aida.persistence.store.ScheduleRunStore``'s ``schedule_pins``
    #: table) for the same reason last-fired/status is: this user-edited
    #: file must never be rewritten by the scheduler itself.
    reuse_chat: bool = False
    #: Hours after which a reused chat is retired and a new one pinned in
    #: its place, bounding how much history one chat accumulates. ``None``
    #: means reuse the same pinned chat forever once ``reuse_chat`` is set.
    #: Ignored when ``reuse_chat`` is ``False``.
    reuse_rollover_hours: float | None = None

    @classmethod
    def from_dict(cls, name: str, data: dict[str, Any]) -> ScheduleEntry:
        source = f"schedules.yaml (schedule {name!r})"
        raw_vars = data.get("vars") or {}
        vars_ = {str(k): str(v) for k, v in raw_vars.items()} if isinstance(raw_vars, dict) else {}
        if raw_vars and not isinstance(raw_vars, dict):
            _logger.warning("%s: vars must be a mapping — ignoring", source)
        raw_rollover = data.get("reuse_rollover_hours")
        try:
            reuse_rollover_hours = float(raw_rollover) if raw_rollover is not None else None
        except (TypeError, ValueError):
            _logger.warning("%s: reuse_rollover_hours must be a number — ignoring", source)
            reuse_rollover_hours = None
        return cls(
            name=name,
            workflow=str(data.get("workflow") or ""),
            at=data.get("at"),
            every=data.get("every"),
            trigger=str(data.get("trigger") or "in-app"),
            vars=vars_,
            preapproved_tools=_coerce_str_list(
                source, "preapproved_tools", data.get("preapproved_tools")
            ),
            yes_in_allowed=_coerce_bool(
                source, "yes_in_allowed", data.get("yes_in_allowed"), default=False
            ),
            enabled=_coerce_bool(source, "enabled", data.get("enabled"), default=True),
            reuse_chat=_coerce_bool(source, "reuse_chat", data.get("reuse_chat"), default=False),
            reuse_rollover_hours=reuse_rollover_hours,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow": self.workflow,
            "at": self.at,
            "every": self.every,
            "trigger": self.trigger,
            "vars": self.vars,
            "preapproved_tools": self.preapproved_tools,
            "yes_in_allowed": self.yes_in_allowed,
            "enabled": self.enabled,
            "reuse_chat": self.reuse_chat,
            "reuse_rollover_hours": self.reuse_rollover_hours,
        }


@dataclass
class SchedulesConfig:
    config_version: int = CURRENT_CONFIG_VERSION
    schedules: dict[str, ScheduleEntry] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SchedulesConfig:
        data = data or {}
        schedules = {
            name: ScheduleEntry.from_dict(name, sdata)
            for name, sdata in (data.get("schedules") or {}).items()
        }
        return cls(
            config_version=data.get("config_version", CURRENT_CONFIG_VERSION),
            schedules=schedules,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_version": self.config_version,
            "schedules": {name: s.to_dict() for name, s in self.schedules.items()},
        }


# --------------------------------------------------------------------------
# Loading / saving
# --------------------------------------------------------------------------


def _require_mapping(path: Path, data: Any) -> dict[str, Any]:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigFileError(
            path, f"expected a mapping of settings at the top level, found {type(data).__name__}"
        )
    return data


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        try:
            data = yaml.safe_load(fh)
        except yaml.YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            problem = getattr(exc, "problem", None) or str(exc)
            line = mark.line + 1 if mark is not None else None
            raise ConfigFileError(path, f"YAML syntax error: {problem}", line=line) from exc
    return _require_mapping(path, data)


def _load_config_file(path: Path, data: dict[str, Any], from_dict: Callable[..., T]) -> T:
    """``from_dict(data)``, turning a structural surprise deep inside the
    file (``workspaces: {w: null}``, a string where a mapping belongs) into a
    ``ConfigFileError`` naming the file instead of an ``AttributeError``
    traceback from every command."""
    try:
        return from_dict(data)
    except (AttributeError, TypeError) as exc:
        raise ConfigFileError(path, f"unexpected structure ({exc})") from exc


def _atomic_write_text(path: Path, text: str, *, expected_mtime: float | None = None) -> None:
    """Write ``text`` to ``path`` without ever leaving a truncated file on
    disk. A crash or power loss mid-write to ``path`` directly would corrupt
    a config file the whole app depends on (config.yaml, providers.yaml,
    workspaces.yaml, mcp.json); writing to a temp file in the same directory
    and ``os.replace()``-ing it into place makes the swap atomic — readers
    either see the old complete file or the new complete file, never a
    partial one. Same directory matters so the replace is a same-filesystem
    rename, not a cross-filesystem copy.

    Two AIDA instances can share one ``~/.aida`` (a deliberate, supported
    setup — see ``aida.core.proc_lock``), so the write itself is serialized
    against other processes via ``config_write_lock``. When ``expected_mtime``
    is given, it's checked *inside* that lock against the file's current
    mtime; a mismatch means someone else saved a change since the caller
    loaded its copy, and raises ``ConfigConflictError`` instead of writing —
    silently overwriting a concurrent edit would be worse than a caller
    having to reload and retry."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with config_write_lock(path):
        if expected_mtime is not None and config_mtime(path) != expected_mtime:
            raise ConfigConflictError(path)
        _replace_file_text(path, text)


def _replace_file_text(path: Path, text: str) -> None:
    """The temp-file-and-``os.replace`` write itself; the caller holds
    ``config_write_lock(path)``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def _write_yaml(path: Path, data: dict[str, Any], *, expected_mtime: float | None = None) -> None:
    _atomic_write_text(path, yaml.safe_dump(data, sort_keys=False), expected_mtime=expected_mtime)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ConfigFileError(path, f"JSON syntax error: {exc.msg}", line=exc.lineno) from exc
    return _require_mapping(path, data) if data else {}


def _write_json(path: Path, data: dict[str, Any], *, expected_mtime: float | None = None) -> None:
    _atomic_write_text(path, json.dumps(data, indent=2) + "\n", expected_mtime=expected_mtime)


def load_app_config(base_dir: Path | None = None) -> AppConfig:
    path = (base_dir or config_dir()) / "config.yaml"
    return _load_config_file(path, _read_yaml(path), AppConfig.from_dict)


def save_app_config(
    cfg: AppConfig, base_dir: Path | None = None, *, expected_mtime: float | None = None
) -> Path:
    path = (base_dir or config_dir()) / "config.yaml"
    _write_yaml(path, cfg.to_dict(), expected_mtime=expected_mtime)
    return path


def update_app_config(
    changes: dict[str, Any] | None = None,
    base_dir: Path | None = None,
    *,
    dict_entries: dict[str, dict[str, Any]] | None = None,
    mutate: Callable[[AppConfig], None] | None = None,
) -> AppConfig:
    """Write only the given fields to config.yaml, on top of what the file
    holds now, and return the result.

    For bookkeeping a window saves on its own (dialog sizes, column widths,
    the last workspace): saving a window's whole in-memory ``AppConfig``
    would overwrite whatever another AIDA window saved since this one
    loaded. The read and the write happen under one ``config_write_lock``.

    Args:
        changes: Fields replaced as a whole.
        base_dir: Config folder; the default ``~/.aida`` when None.
        dict_entries: For mapping fields (``dialog_sizes``), the entries to
            set; the file's other entries are kept.
        mutate: Called with the config as read from the file, after
            ``changes`` and ``dict_entries``, for an edit that depends on
            the saved value (merging a list).

    Raises:
        KeyError: A key is not an ``AppConfig`` field.
        ConfigFileError: config.yaml exists but cannot be read; it is left
            untouched.
    """
    changes = changes or {}
    dict_entries = dict_entries or {}
    unknown = (set(changes) | set(dict_entries)) - {f.name for f in dataclasses.fields(AppConfig)}
    if unknown:
        raise KeyError(f"not AppConfig fields: {sorted(unknown)}")
    path = (base_dir or config_dir()) / "config.yaml"
    with config_write_lock(path):
        cfg = load_app_config(base_dir)
        for name, value in changes.items():
            setattr(cfg, name, copy.deepcopy(value))
        for name, entries in dict_entries.items():
            setattr(cfg, name, {**getattr(cfg, name), **copy.deepcopy(entries)})
        if mutate is not None:
            mutate(cfg)
        _replace_file_text(path, yaml.safe_dump(cfg.to_dict(), sort_keys=False))
    return cfg


def load_providers_config(base_dir: Path | None = None) -> ProvidersConfig:
    path = (base_dir or config_dir()) / "providers.yaml"
    return _load_config_file(path, _read_yaml(path), ProvidersConfig.from_dict)


def save_providers_config(
    cfg: ProvidersConfig, base_dir: Path | None = None, *, expected_mtime: float | None = None
) -> Path:
    path = (base_dir or config_dir()) / "providers.yaml"
    _write_yaml(path, cfg.to_dict(), expected_mtime=expected_mtime)
    return path


def load_workspaces_config(base_dir: Path | None = None) -> WorkspacesConfig:
    path = (base_dir or config_dir()) / "workspaces.yaml"
    return _load_config_file(path, _read_yaml(path), WorkspacesConfig.from_dict)


def save_workspaces_config(
    cfg: WorkspacesConfig, base_dir: Path | None = None, *, expected_mtime: float | None = None
) -> Path:
    path = (base_dir or config_dir()) / "workspaces.yaml"
    _write_yaml(path, cfg.to_dict(), expected_mtime=expected_mtime)
    return path


def update_workspace_config(
    name: str,
    changes: dict[str, Any] | None = None,
    base_dir: Path | None = None,
    *,
    if_missing: WorkspaceConfig | None = None,
    mutate: Callable[[WorkspaceConfig], None] | None = None,
) -> WorkspacesConfig:
    """Write only the fields in ``changes`` of workspace ``name`` to
    workspaces.yaml, on top of what the file holds now, and return the
    whole saved config.

    The GUI saves one panel's fields this way (notes, quick tasks, skills,
    the Folders and Security fields), so a save never writes edits that
    another panel, the workspace editor or another AIDA window has not
    saved, nor reverts what they did save.

    Args:
        name: The workspace to change.
        changes: ``WorkspaceConfig`` field names and their new values.
        base_dir: Config folder; the default ``~/.aida`` when None.
        if_missing: Saved (with ``changes`` applied) when ``name`` is not
            in the file yet. Without it a missing workspace raises.
        mutate: Called with the workspace as read from the file, after
            ``changes``, for an edit that depends on the saved value (adding
            one entry to a list).

    Raises:
        KeyError: ``name`` is not saved and ``if_missing`` is None, or a key
            in ``changes`` is not a ``WorkspaceConfig`` field.
        ConfigFileError: workspaces.yaml exists but cannot be read.
    """
    changes = changes or {}
    unknown = set(changes) - {f.name for f in dataclasses.fields(WorkspaceConfig)}
    if unknown:
        raise KeyError(f"not WorkspaceConfig fields: {sorted(unknown)}")
    path = (base_dir or config_dir()) / "workspaces.yaml"
    with config_write_lock(path):
        cfg = load_workspaces_config(base_dir)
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
        _replace_file_text(path, yaml.safe_dump(cfg.to_dict(), sort_keys=False))
    return cfg


def delete_workspace_config(name: str, base_dir: Path | None = None) -> WorkspacesConfig:
    """Remove workspace ``name`` from workspaces.yaml as the file holds it
    now, and return the whole saved config. The read and the write happen
    under one ``config_write_lock``, so what another AIDA window saved for
    the other workspaces is kept. A name that is not saved changes nothing.

    Raises:
        ConfigFileError: workspaces.yaml exists but cannot be read.
    """
    path = (base_dir or config_dir()) / "workspaces.yaml"
    with config_write_lock(path):
        cfg = load_workspaces_config(base_dir)
        if cfg.workspaces.pop(name, None) is not None:
            _replace_file_text(path, yaml.safe_dump(cfg.to_dict(), sort_keys=False))
    return cfg


def merge_list_edits(base: list[Any], mine: list[Any], theirs: list[Any]) -> list[Any]:
    """``theirs`` with the additions and removals ``mine`` made to ``base``.

    For a list two sides edited from the same starting copy (allowed
    folders, allowed commands): each side keeps what the other added, and
    an item either side removed stays removed. Returns a new list; the
    items are not copied.
    """
    if theirs == base:
        return list(mine)  # changed here only: exactly as edited, order too
    if mine == base:
        return list(theirs)
    removed = [item for item in base if item not in mine]
    added = [item for item in mine if item not in base]
    merged = [item for item in theirs if item not in removed]
    merged += [item for item in added if item not in merged]
    return merged


def merge_workspace_fields(
    base: WorkspaceConfig,
    mine: WorkspaceConfig,
    theirs: WorkspaceConfig,
    fields: Iterable[str],
) -> tuple[dict[str, Any], list[str]]:
    """Three-way merge of some fields of one workspace.

    ``base`` is the copy both sides started from, ``mine`` holds this
    side's edits and ``theirs`` what was saved elsewhere since. A field
    edited on one side only takes that side's value. A list edited on both
    sides keeps ``theirs`` with my additions and removals applied, so two
    windows that each add or remove a different allowed command keep both
    changes. Any other field edited to different values on both sides is a
    conflict: the merged values hold ``theirs`` for it and its name is
    returned, for the caller to ask about.

    Args:
        base: The workspace as both sides last saw it saved.
        mine: This side's copy, with its unsaved edits.
        theirs: The workspace as saved now.
        fields: The ``WorkspaceConfig`` field names to merge.

    Returns:
        ``({field: merged value}, [names of conflicting fields])``; the
        values are fresh copies.
    """
    merged: dict[str, Any] = {}
    conflicts: list[str] = []
    for field_name in fields:
        base_value = getattr(base, field_name)
        my_value = getattr(mine, field_name)
        their_value = getattr(theirs, field_name)
        if my_value in (base_value, their_value):
            value = their_value
        elif their_value == base_value:
            value = my_value
        elif isinstance(my_value, list) and isinstance(their_value, list):
            base_items = base_value if isinstance(base_value, list) else []
            value = merge_list_edits(base_items, my_value, their_value)
        else:
            value = their_value
            conflicts.append(field_name)
        merged[field_name] = copy.deepcopy(value)
    return merged, conflicts


def load_mcp_config(base_dir: Path | None = None) -> McpConfig:
    path = (base_dir or config_dir()) / "mcp.json"
    return _load_config_file(path, _read_json(path), McpConfig.from_dict)


def save_mcp_config(
    cfg: McpConfig, base_dir: Path | None = None, *, expected_mtime: float | None = None
) -> Path:
    path = (base_dir or config_dir()) / "mcp.json"
    _write_json(path, cfg.to_dict(), expected_mtime=expected_mtime)
    return path


def load_knowledge_config(base_dir: Path | None = None) -> KnowledgeConfig:
    path = (base_dir or config_dir()) / "knowledge.yaml"
    return _load_config_file(path, _read_yaml(path), KnowledgeConfig.from_dict)


def save_knowledge_config(
    cfg: KnowledgeConfig, base_dir: Path | None = None, *, expected_mtime: float | None = None
) -> Path:
    path = (base_dir or config_dir()) / "knowledge.yaml"
    _write_yaml(path, cfg.to_dict(), expected_mtime=expected_mtime)
    return path


def load_schedules_config(base_dir: Path | None = None) -> SchedulesConfig:
    path = (base_dir or config_dir()) / "schedules.yaml"
    return _load_config_file(path, _read_yaml(path), SchedulesConfig.from_dict)


def save_schedules_config(
    cfg: SchedulesConfig, base_dir: Path | None = None, *, expected_mtime: float | None = None
) -> Path:
    path = (base_dir or config_dir()) / "schedules.yaml"
    _write_yaml(path, cfg.to_dict(), expected_mtime=expected_mtime)
    return path


def list_workflow_names(directory: Path | None = None) -> list[str]:
    """Every stored workflow's name — one per ``NAME.yaml`` file under
    ``directory`` (default: ``aida.config.paths.workflows_dir()``)."""
    d = directory or _workflows_dir()
    return sorted(p.stem for p in d.glob("*.yaml"))


def load_workflow(name: str, directory: Path | None = None) -> WorkflowConfig:
    """Raises ``FileNotFoundError`` (naming what *is* available) rather than
    silently defaulting — unlike the shared config files above, a missing
    workflow is a genuine "no such workflow" error a caller (the CLI, the
    scheduler) needs to surface, not a first-run default to paper over."""
    d = directory or _workflows_dir()
    path = d / f"{name}.yaml"
    if not path.exists():
        available = ", ".join(list_workflow_names(d)) or "(none)"
        raise FileNotFoundError(f"no workflow named {name!r} in {d}. Available: {available}")
    data = _read_yaml(path)
    return _load_config_file(path, data, lambda d: WorkflowConfig.from_dict(name, d))


def save_workflow(
    cfg: WorkflowConfig, directory: Path | None = None, *, expected_mtime: float | None = None
) -> Path:
    d = directory or _workflows_dir()
    path = d / f"{cfg.name}.yaml"
    _write_yaml(path, cfg.to_dict(), expected_mtime=expected_mtime)
    return path


def delete_workflow(name: str, directory: Path | None = None) -> None:
    d = directory or _workflows_dir()
    (d / f"{name}.yaml").unlink(missing_ok=True)


@dataclass
class Settings:
    """Bundle of everything loaded from ``~/.aida`` for one process.

    Stored named workflows (``~/.aida/workflows/NAME.yaml``) are
    deliberately not part of this bundle — they're loaded on demand by name
    (``load_workflow``), like a workspace lookup, rather than all scanned
    and parsed on every ``load_settings()`` call."""

    app: AppConfig
    providers: ProvidersConfig
    workspaces: WorkspacesConfig
    mcp: McpConfig
    knowledge: KnowledgeConfig
    schedules: SchedulesConfig


def load_settings(base_dir: Path | None = None) -> Settings:
    """Load all six config files, defaulting anything missing.

    Also ensures the files exist on disk on first run (writing out the
    defaults), per the Phase 1 acceptance criterion "first run creates
    ~/.aida with valid default configs".
    """
    base = base_dir or config_dir()
    app = load_app_config(base)
    providers = load_providers_config(base)
    workspaces = load_workspaces_config(base)
    mcp = load_mcp_config(base)
    knowledge = load_knowledge_config(base)
    schedules = load_schedules_config(base)

    if not (base / "config.yaml").exists():
        save_app_config(app, base)
    if not (base / "providers.yaml").exists():
        save_providers_config(providers, base)
    if not (base / "workspaces.yaml").exists():
        save_workspaces_config(workspaces, base)
    if not (base / "mcp.json").exists():
        save_mcp_config(mcp, base)
    if not (base / "knowledge.yaml").exists():
        save_knowledge_config(knowledge, base)
    if not (base / "schedules.yaml").exists():
        save_schedules_config(schedules, base)

    return Settings(
        app=app,
        providers=providers,
        workspaces=workspaces,
        mcp=mcp,
        knowledge=knowledge,
        schedules=schedules,
    )
