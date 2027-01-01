"""Coordinates a set of MCP servers for one AIDA session.

``McpManager`` takes an already-resolved list of server configs (see
``aida.mcp.groups``), launches only those (lazy start — a server not in the
active group/list is never spawned), namespaces every discovered tool as
``server__tool`` so name collisions across servers can't happen, and wraps
each as an agent-loop-compatible ``NativeTool``. Every call result is run
through ``aida.mcp.results.convert_result`` so images/files reach the agent
loop as typed artifacts, never flattened text (PLAN.md hard rule 3) — this
is the piece that actually plugs the MCP layer into ``aida.core.agent``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mcp.types import Tool as McpTool

from aida.artifacts.base import Artifact, FileArtifact, ImageArtifact, new_artifact_id
from aida.artifacts.policy import describe_for_model
from aida.artifacts.store import ArtifactStore
from aida.config.logging_setup import get_logger
from aida.config.settings import McpServerConfig
from aida.core.argument_coercion import coerce_arguments
from aida.core.confirmation import ConfirmationRequest, ConfirmCallback, deny_all
from aida.core.tools import STOP_DETACH, STOP_WAIT, NativeTool, ToolResult
from aida.mcp.results import convert_result
from aida.mcp.server import McpServerError, McpServerHandle, ToolCallRecord
from aida.providers.base import ToolSchema

logger = get_logger("mcp")

#: What an MCP tool result is allowed to cost the model, in characters.
#: ``aida.artifacts.policy.DEFAULT_MAX_CHARS`` (4,000 — ~1,000 tokens) is
#: sized for a *GUI preview*, not for what a real tool returns: a pyIrena
#: metadata dump, a `list_files` over a run folder, or a Playwright
#: accessibility snapshot routinely runs past it, and the model then reasons
#: from the first screenful and guesses the rest — indistinguishable from a
#: "dumb model" without knowing the cap exists. `read_file` gets
#: `aida.documents.readers.INTERACTIVE_MAX_CHARS` (100,000) for the same kind
#: of content; this is deliberately smaller (6-8k tokens) because every tool
#: result rides along in *every* subsequent round trip of the turn, not read
#: once on demand like a file.
MCP_RESULT_MAX_CHARS = 28_000

#: Passed to ``describe_for_model`` in place of its own (much smaller)
#: default so a text/JSON/table artifact is rendered whole here — capping
#: happens once, on the joined result, in ``McpManager._cap_or_spill``.
_UNTRUNCATED = 10_000_000

# A "." separator looked natural but is invalid: both Anthropic and
# OpenAI-compatible tool-calling APIs require a tool's name to match
# ^[a-zA-Z0-9_-]{1,128}$ (Anthropic's error, verified against a real Argo
# call: "tools.13.custom.name: String should match pattern
# '^[a-zA-Z0-9_-]{1,128}$'") — a dot is not in that character class. Since
# every namespaced MCP tool name has always contained one, a real MCP
# server with at least one tool broke *every* Anthropic-backed chat the
# moment its tools were sent, while every automated test here used
# MockProvider, which never validates tool names — nothing caught this
# until a real pyirena-mcp session against Argo did. "__" is in the
# allowed set for both providers.
NAMESPACE_SEPARATOR = "__"


#: The exact pattern both Anthropic and OpenAI-compatible tool-calling APIs
#: require of a tool name, and the length they cap it at.
VALID_TOOL_NAME_CHARS = re.compile(r"[^a-zA-Z0-9_-]")
MAX_TOOL_NAME_LENGTH = 128

#: How much of the 128-character budget each half may use before the name is
#: shortened. Deliberately uneven: the *tool* name is what a model reasons
#: about ("plot_saxs", "find_and_plot_2"), while the server name is mostly a
#: disambiguator, so the tool half keeps more room.
_MAX_SERVER_PART = 40
_MAX_TOOL_PART = MAX_TOOL_NAME_LENGTH - len(NAMESPACE_SEPARATOR) - _MAX_SERVER_PART


def _sanitize_part(part: str, *, limit: int) -> str:
    """One half of a namespaced name, reduced to characters the providers
    accept and shortened to ``limit``.

    A shortened part keeps its readable prefix and gains a short hash of the
    *original* text, so two names that differ only past the cut point do not
    collapse into the same alias. Empty input (a name made entirely of
    characters the providers reject) still has to produce something valid,
    hence the "x" fallback."""
    cleaned = VALID_TOOL_NAME_CHARS.sub("_", part)
    if not cleaned:
        cleaned = "x"
    if len(cleaned) <= limit:
        return cleaned
    digest = hashlib.sha1(part.encode("utf-8")).hexdigest()[:6]
    return f"{cleaned[: limit - 7]}_{digest}"


def namespaced_tool_name(server_name: str, tool_name: str) -> str:
    """The name the *provider* sees for one MCP tool.

    Both halves are sanitized and length-limited rather than concatenated
    verbatim. The rule the separator comment above documents —
    ``^[a-zA-Z0-9_-]{1,128}$``, enforced by both APIs — applies to the
    finished name, and nothing previously enforced it on the inputs: a
    server the user named ``paper.search`` (a dot is the very character that
    forced ``NAMESPACE_SEPARATOR`` away from ``.``), a non-ASCII name, or a
    long server/tool pair produced an invalid name that failed the entire
    request, not just that one tool — and the error named a pattern rather
    than the server responsible. Importing another client's ``mcp.json``,
    where AIDA never got to vet the names, is the likeliest way to hit this.

    The result is a stable, purely derived alias: the same inputs always
    give the same name, so it survives restarts and can be compared across
    sessions. The server's real name is kept for display everywhere the user
    sees it — this is only what goes on the wire.
    """
    return (
        f"{_sanitize_part(server_name, limit=_MAX_SERVER_PART)}"
        f"{NAMESPACE_SEPARATOR}"
        f"{_sanitize_part(tool_name, limit=_MAX_TOOL_PART)}"
    )


def tool_name_prefix(server_name: str) -> str:
    """The start every provider-facing tool name of ``server_name`` shares
    (``namespaced_tool_name``), for finding or dropping that server's tools.
    A server named ``paper.search`` has tools named ``paper_search__...``."""
    return f"{_sanitize_part(server_name, limit=_MAX_SERVER_PART)}{NAMESPACE_SEPARATOR}"


@dataclass
class ConnectionTestResult:
    """Phase 7's "Test connection" button: initialize + list tools, report
    timing — without disturbing a server that's already running."""

    ok: bool
    tool_count: int = 0
    elapsed_seconds: float = 0.0
    error: str | None = None


class McpManager:
    """Owns the ``McpServerHandle`` for every enabled server in one session.

    ``confirm_callback`` (Phase 7) gates any tool a server config marks
    ``confirm_tools`` — the same generic human-in-the-loop channel
    ``aida.workspace.safety.SafetyGuard`` already uses for file operations
    (see ``aida.core.confirmation``'s docstring for why they share one
    module), so a confirm-flagged MCP tool call pops the same GUI modal /
    CLI prompt with zero new UI plumbing. Independent of any workspace's
    safety mode — a bait_mcp instrument-write tool marked confirm-required
    still asks even inside a "relaxed" workspace.
    """

    def __init__(
        self,
        servers: list[McpServerConfig],
        *,
        artifact_store: ArtifactStore | None = None,
        call_timeout_seconds: float | None = None,
        startup_timeout_seconds: float | None = None,
        confirm_callback: ConfirmCallback = deny_all,
        scratch_dir: Path | None = None,
    ) -> None:
        self._configs = {s.name: s for s in servers}
        self._handles: dict[str, McpServerHandle] = {}
        self._store = artifact_store or ArtifactStore()
        self._call_timeout_seconds = call_timeout_seconds
        self._startup_timeout_seconds = startup_timeout_seconds
        self._confirm_callback = confirm_callback
        # Bug report: "Agents seem to be saving temporary files ... in
        # random places" — every server subprocess this manager launches is
        # given this as both its cwd and its TMPDIR/TEMP/TMP (see
        # McpServerHandle), so a tool that just does the OS-default thing
        # (write to cwd, or to $TMPDIR) lands here instead of wherever AIDA
        # itself happened to be launched from.
        self._scratch_dir = scratch_dir
        self.start_errors: dict[str, str] = {}
        #: One launch in flight per server name. A second ``start_server``
        #: for the same name waits for it instead of spawning a second
        #: process, and ``stop_server`` waits for it before stopping.
        self._pending_starts: dict[str, asyncio.Future[dict[str, NativeTool]]] = {}
        #: Set by ``aclose``: a closed manager starts nothing more.
        self._closed = False

    @property
    def enabled_server_names(self) -> list[str]:
        return list(self._configs.keys())

    @property
    def running_server_names(self) -> list[str]:
        """Servers that are up. One whose process died (B10) is left out, so
        the MCP panel shows it as stopped and offers Restart."""
        return [name for name, handle in self._handles.items() if handle.is_running]

    def tool_names(self, server_name: str) -> list[str]:
        """Unnamespaced tool names discovered on a *running* server, or an
        empty list if it isn't running — the Tools tab in the MCP
        management dialog uses this to show what a live server actually
        exposes, without reaching into ``McpManager``'s own handle dict."""
        handle = self._handles.get(server_name)
        return [t.name for t in handle.list_tools()] if handle is not None else []

    def skills(self) -> list[str]:
        """Union of every enabled server's ``skills:`` list, config order,
        de-duplicated — "enabling a server auto-includes those skills files
        in the system context" (planning/completed/phase03_mcp.md)."""
        seen: list[str] = []
        for config in self._configs.values():
            for skill in config.skills:
                if skill not in seen:
                    seen.append(skill)
        return seen

    def server_instructions(self) -> dict[str, str]:
        """``{server_name: instructions}`` for every *running* server that
        declared one via the MCP ``initialize`` handshake
        (``McpServerHandle.instructions``) — a FastMCP server author's own
        LLM-facing usage guidance for their tools (e.g. pyirena-mcp ships a
        detailed workflow description), which AIDA previously discarded
        entirely (see ``McpServerHandle``'s docstring note). Servers with
        no ``instructions`` are simply omitted, not included as empty
        strings — ``aida.cli.chat.start_session`` folds each entry into the
        session's system context alongside skills text."""
        return {
            name: handle.instructions
            for name, handle in self._handles.items()
            if handle.instructions
        }

    async def start_all(
        self, on_progress: Callable[[list[str]], None] | None = None
    ) -> dict[str, NativeTool]:
        """Launch every enabled server and return namespaced ``NativeTool``s
        ready to merge into an ``AgentLoop``'s tool set.

        ``on_progress`` is called with the names still starting (sorted,
        case-insensitively): once before the launches and again each time a
        server finishes or fails, ending with an empty list. A frontend uses
        it to say which server a slow startup is waiting for.

        Launched concurrently (B4: sequential startup meant N servers paid
        N times the slowest one's handshake latency — a real cost with
        several process-spawning MCP servers configured, e.g. a workspace
        pulling in three or four analysis servers at once). Failure
        isolation applies exactly as before: each server's ``start()`` is
        awaited inside its own try/except (now inside a per-server
        coroutine gathered with the rest), so one bad config still just
        lands in ``start_errors`` and contributes no tools rather than
        aborting the whole session. Results are merged back in
        ``self._configs``' original order — same as the old sequential
        loop — so a tool-name collision between two servers still resolves
        the same way regardless of which one's handshake actually finished
        first.
        """

        # Handles that finished starting, so a cancelled or crashed gather
        # never leaves a subprocess that aclose() does not know about.
        started: dict[str, McpServerHandle] = {}
        pending = set(self._configs)

        def _report() -> None:
            if on_progress is None:
                return
            try:
                on_progress(sorted(pending, key=str.casefold))
            except Exception:  # a display hook must never break startup
                logger.exception("MCP start progress callback failed")

        async def _start_one(
            name: str, config: McpServerConfig
        ) -> tuple[McpServerHandle, dict[str, NativeTool]] | None:
            try:
                return await _launch_one(name, config)
            finally:
                pending.discard(name)
                _report()

        async def _launch_one(
            name: str, config: McpServerConfig
        ) -> tuple[McpServerHandle, dict[str, NativeTool]] | None:
            handle = McpServerHandle(config, **self._handle_kwargs(config))
            try:
                mcp_tools = await handle.start()
            except McpServerError as exc:
                self.start_errors[name] = str(exc)
                return None
            except Exception as exc:
                # An unexpected failure is isolated like a config error.
                self.start_errors[name] = f"{type(exc).__name__}: {exc}"
                await _stop_quietly(name, handle)
                return None
            started[name] = handle
            try:
                return handle, self._tools_for(name, config, mcp_tools)
            except Exception as exc:
                self.start_errors[name] = f"{type(exc).__name__}: {exc}"
                started.pop(name, None)
                await _stop_quietly(name, handle)
                return None

        _report()
        try:
            results = await asyncio.gather(
                *(_start_one(name, config) for name, config in self._configs.items())
            )
        except BaseException:
            for name, handle in started.items():
                await _stop_quietly(name, handle)
            raise

        tools: dict[str, NativeTool] = {}
        for name, result in zip(self._configs.keys(), results, strict=True):
            if result is None:
                continue
            handle, server_tools = result
            self._handles[name] = handle
            tools.update(server_tools)
        return tools

    def _handle_kwargs(self, config: McpServerConfig | None = None) -> dict[str, Any]:
        """``config.timeout_seconds`` (per-server, set in ``mcp.json`` or the
        Add/Edit Server form) wins over the manager-wide
        ``call_timeout_seconds`` this ``McpManager`` was constructed with,
        which in turn wins over ``McpServerHandle``'s own 60s default — same
        precedence order a per-workspace ``script_timeout_seconds`` already
        has over a tool's hardcoded fallback."""
        kwargs: dict[str, Any] = {}
        timeout = (config.timeout_seconds if config is not None else None) or (
            self._call_timeout_seconds
        )
        if timeout is not None:
            kwargs["call_timeout_seconds"] = timeout
        if self._startup_timeout_seconds is not None:
            kwargs["startup_timeout_seconds"] = self._startup_timeout_seconds
        if self._scratch_dir is not None:
            kwargs["cwd"] = self._scratch_dir
        return kwargs

    def _tools_for(
        self, server_name: str, config: McpServerConfig, discovered_tools: list[McpTool]
    ) -> dict[str, NativeTool]:
        """Namespaced tools for one server's discovered tool list, excluding
        anything in ``config.disabled_tools`` — a disabled tool's schema is
        never sent to the model, not merely refused if called (Phase 7:
        "Per-tool disable respected in tool schemas sent to provider")."""
        disabled = set(config.disabled_tools)
        tools: dict[str, NativeTool] = {}
        for tool in discovered_tools:
            if tool.name in disabled:
                continue
            alias = namespaced_tool_name(server_name, tool.name)
            if alias in tools:
                # Sanitizing and length-limiting means two distinct tool
                # names can in principle map to the same provider-facing
                # alias. The hash suffix makes it very unlikely, but a dict
                # comprehension would have resolved it by silently keeping
                # the last one — a tool vanishing with no explanation. Skip
                # the duplicate and say which tool is unreachable.
                logger.error(
                    "mcp server %r: tool %r maps to the same provider-facing name %r as an "
                    "earlier tool and will not be offered to the model — rename one of them "
                    "on the server, or disable it in mcp.json",
                    server_name,
                    tool.name,
                    alias,
                )
                continue
            tools[alias] = self._build_native_tool(server_name, tool)
        return tools

    # --- live per-server control (Phase 7: start/stop/restart from the GUI
    # without restarting the whole chat session) -------------------------

    async def start_server(self, name: str) -> dict[str, NativeTool]:
        """Start one already-configured server (register it first with
        ``add_server_config`` if it's brand new) and return its namespaced
        tools. Idempotent: a server already running just returns its
        current tools rather than restarting. Raises ``McpServerError`` on
        failure — unlike ``start_all``'s failure isolation across many
        servers, this is one explicit user action; the caller (CLI/GUI)
        decides how to surface the failure."""
        config = self._configs.get(name)
        if config is None:
            raise McpServerError(f"mcp server {name!r} is not configured")
        if self._closed:
            raise McpServerError(f"mcp server {name!r} not started: the chat is closing")
        if name in self._handles:
            return self._tools_for(name, config, self._handles[name].list_tools())

        pending = self._pending_starts.get(name)
        if pending is None:
            pending = asyncio.ensure_future(self._launch(name, config))
            self._pending_starts[name] = pending
            pending.add_done_callback(lambda _done, name=name: self._pending_starts.pop(name, None))
        # Shielded: a cancelled caller must not abandon a launch that another
        # caller (or a later stop_server) is still waiting on.
        return await asyncio.shield(pending)

    async def _launch(self, name: str, config: McpServerConfig) -> dict[str, NativeTool]:
        handle = McpServerHandle(config, **self._handle_kwargs(config))
        try:
            mcp_tools = await handle.start()
        except McpServerError as exc:
            self.start_errors[name] = str(exc)
            raise
        self._handles[name] = handle
        self.start_errors.pop(name, None)
        return self._tools_for(name, config, mcp_tools)

    async def stop_server(self, name: str) -> None:
        """Stop one running server. A no-op if it isn't running. A server
        still starting is waited for first, so it is stopped rather than
        left running once its launch finishes."""
        pending = self._pending_starts.get(name)
        if pending is not None:
            with contextlib.suppress(Exception):
                await asyncio.shield(pending)
        handle = self._handles.pop(name, None)
        if handle is not None:
            await handle.stop()

    async def restart_server(self, name: str) -> dict[str, NativeTool]:
        """Recovery path after a crashed/wedged server, or just "reload its
        tool list" — stop (if running) then start again."""
        if name not in self._configs:
            raise McpServerError(f"mcp server {name!r} is not configured")
        await self.stop_server(name)
        return await self.start_server(name)

    def add_server_config(self, config: McpServerConfig) -> None:
        """Register a new server config (or replace an existing one by
        name) without starting it — lazy start still applies; call
        ``start_server(config.name)`` to actually launch it. Lets the GUI's
        "Add Server" dialog take effect in the *current* session, not only
        after a restart."""
        self._configs[config.name] = config

    async def remove_server_config(self, name: str) -> None:
        """Stop the server first if it's running, then forget its config
        entirely — used when the GUI's "Remove" action is confirmed."""
        await self.stop_server(name)
        self._configs.pop(name, None)
        self.start_errors.pop(name, None)

    async def test_connection(self, config: McpServerConfig) -> ConnectionTestResult:
        """ "Test connection" button: initialize + list tools, report
        timing. Reuses an already-running handle for the same name
        instantly (spinning up a second subprocess against a server that's
        already connected risks confusing a stdio server expecting one
        client); otherwise launches and tears down a temporary handle
        purely to measure reachability, without registering it anywhere."""
        existing = self._handles.get(config.name)
        if existing is not None:
            return ConnectionTestResult(
                ok=True, tool_count=len(existing.list_tools()), elapsed_seconds=0.0
            )

        handle = McpServerHandle(config, **self._handle_kwargs(config))
        start = time.monotonic()
        try:
            tools = await handle.start()
        except McpServerError as exc:
            return ConnectionTestResult(
                ok=False, elapsed_seconds=time.monotonic() - start, error=str(exc)
            )
        elapsed = time.monotonic() - start
        await handle.stop()
        return ConnectionTestResult(ok=True, tool_count=len(tools), elapsed_seconds=elapsed)

    # --- diagnostics (Phase 7: the log panel + raw result inspector) -----

    def recent_calls(self, limit: int = 200) -> list[tuple[str, ToolCallRecord]]:
        """Every running server's recorded calls, most recent first,
        capped at ``limit``. Sorted by ``ToolCallRecord.seq`` (not just
        concatenated per-server, and not by ``recorded_at`` — see that
        field's docstring for why a clock reading isn't reliable here) so
        calls from different servers interleave in the order they actually
        happened. Diagnostics stay session-scoped and in-memory — the same
        scope ``McpServerHandle.calls`` itself already has — rather than
        persisted to SQLite; a restart clears the log, same as restarting
        clears each handle's own ``.calls`` list."""
        merged = [
            (name, record) for name, handle in self._handles.items() for record in handle.calls
        ]
        merged.sort(key=lambda pair: pair[1].seq, reverse=True)
        return merged[:limit]

    def _build_native_tool(self, server_name: str, tool: McpTool) -> NativeTool:
        schema = ToolSchema(
            name=namespaced_tool_name(server_name, tool.name),
            description=tool.description or "",
            parameters=tool.inputSchema or {"type": "object", "properties": {}},
        )
        tool_name = tool.name

        async def _call(arguments: dict[str, Any]) -> ToolResult:
            # Some models emit every tool-call argument as a quoted JSON
            # string, even for a parameter the schema types as a number or
            # boolean (e.g. `{"depth": "3"}` instead of `{"depth": 3}`) — an
            # MCP server that validates strictly (Playwright's, via Zod)
            # rejects the call outright on that technicality alone, and the
            # model then has to rediscover the fix itself, often over
            # several failed turns. Repair what we can against the tool's
            # own schema before ever sending the call — see
            # aida.mcp.argument_coercion for exactly what this does and
            # does not touch.
            arguments, notes = coerce_arguments(arguments, schema.parameters)
            if notes:
                logger.warning(
                    "mcp tool call %s: model sent %d malformed argument(s), auto-corrected before "
                    "sending to the server: %s",
                    schema.name,
                    len(notes),
                    "; ".join(notes),
                )
            return await self._call_tool(server_name, tool_name, arguments)

        # Stop waits for an action (a tool that asks before it runs, or any
        # tool of a server marked wait_on_stop, such as an instrument) and
        # leaves every other call running in the background: abandoning it
        # never stops the server's work, so only the outcome is at stake.
        config = self._configs.get(server_name)
        waits = config is not None and (config.wait_on_stop or tool.name in config.confirm_tools)
        return NativeTool(
            schema=schema, func=_call, stop_policy=STOP_WAIT if waits else STOP_DETACH
        )

    async def _call_tool(
        self, server_name: str, tool_name: str, arguments: dict[str, Any]
    ) -> ToolResult:
        handle = self._handles.get(server_name)
        if handle is None:
            return ToolResult(content=f"mcp server {server_name!r} is not running", is_error=True)

        config = self._configs.get(server_name)
        if config is not None and tool_name in config.confirm_tools:
            namespaced = namespaced_tool_name(server_name, tool_name)
            approved = await self._confirm_callback(
                ConfirmationRequest(
                    action="tool_call",
                    path=namespaced,
                    detail=f'Run {namespaced}({arguments})? This tool is marked "confirm before run".',
                    # "Allow for this chat" (RememberingConfirm) remembers by
                    # exact tool name, not a folder — a per-tool flag, so
                    # approving it once should stop re-prompting for that
                    # same tool for the rest of the chat.
                    remember_scope=namespaced,
                    arguments=dict(arguments),
                )
            )
            if not approved:
                # A normal error ToolResult, not a raised exception — same
                # contract McpServerError gets a few lines down, so every
                # path through this method returns rather than relying on
                # AgentLoop's outer try/except to paper over an escape.
                return ToolResult(
                    content=f"{namespaced} declined by user (confirm-before-run)", is_error=True
                )

        try:
            result = await handle.call_tool(tool_name, arguments)
        except McpServerError as exc:
            return ToolResult(content=str(exc), is_error=True)

        # describe_for_model's own per-artifact truncation (DEFAULT_MAX_CHARS
        # == 4000, sized for a GUI preview) is deliberately not used here —
        # it would cut the text before this method ever saw it long enough to
        # spill. Render each artifact whole instead and let
        # _cap_or_spill enforce the real, MCP-sized cap on the joined result.
        artifacts = [self._persist(a) for a in convert_result(result)]
        text = (
            "\n".join(describe_for_model(a, max_chars=_UNTRUNCATED) for a in artifacts)
            if artifacts
            else ""
        )
        text = self._cap_or_spill(text, server_name, tool_name)
        return ToolResult(content=text, is_error=bool(result.isError), artifacts=artifacts)

    def _cap_or_spill(self, text: str, server_name: str, tool_name: str) -> str:
        """Enforce ``MCP_RESULT_MAX_CHARS`` on one tool result. When it fits,
        return it untouched; when it doesn't, write the full text to the
        scratch folder and hand the model a pointer instead of a silently
        cut-off tail — the scratch folder is already in every session's
        ``global_allowed_folders`` (see ``aida.core.session``), so
        ``read_file`` can page through it with no new tool needed. Without a
        scratch dir configured (not the case in real use — both real
        construction sites always pass one — but defensive since this is a
        constructor default) there is nowhere to spill to, so fall back to a
        hard truncation instead of handing the model an unbounded string."""
        if len(text) <= MCP_RESULT_MAX_CHARS:
            return text
        if self._scratch_dir is None:
            return text[:MCP_RESULT_MAX_CHARS] + "\n... [truncated]"
        results_dir = self._scratch_dir / "tool-results"
        results_dir.mkdir(parents=True, exist_ok=True)
        call_id = new_artifact_id()
        # Sanitized: a tool name containing "/" or ":" made the write fail
        # and the full result was lost.
        safe_server = _sanitize_part(server_name, limit=40)
        safe_tool = _sanitize_part(tool_name, limit=60)
        path = results_dir / f"{safe_server}__{safe_tool}-{call_id}.txt"
        path.write_text(text, encoding="utf-8")
        omitted = len(text) - MCP_RESULT_MAX_CHARS
        head = text[:MCP_RESULT_MAX_CHARS]
        return (
            f"{head}\n... [{omitted} chars omitted — full result saved to {path}; "
            "use read_file to see it]"
        )

    def _persist(self, artifact: Artifact) -> Artifact:
        """Save binary artifacts to the artifact store immediately so a
        ``path`` is available for ``ImageArtifactCreated``/
        ``FileArtifactCreated`` events. Artifacts with no bytes to write
        (e.g. a bare ``ResourceLink``) pass through unchanged."""
        if isinstance(artifact, ImageArtifact):
            return self._store.save_image(artifact)
        if isinstance(artifact, FileArtifact) and artifact.data is not None:
            return self._store.save_file(artifact)
        return artifact

    async def aclose(self) -> None:
        """Stop every server, including any still starting, and start no
        more. One failing to stop does not keep the others running.

        A start in flight (``start_server``) is cancelled, which also tears
        down its half-started process (``McpServerHandle.start``); waiting
        for it instead could take its whole startup timeout."""
        self._closed = True
        pending = list(self._pending_starts.values())
        for future in pending:
            future.cancel()
        if pending:
            await asyncio.wait(pending)
        handles, self._handles = self._handles, {}
        for name, handle in handles.items():
            await _stop_quietly(name, handle)


async def _stop_quietly(name: str, handle: McpServerHandle) -> None:
    """Stop one server, logging rather than raising a failure."""
    try:
        await handle.stop()
    except Exception:
        logger.warning("MCP server %r did not stop cleanly", name, exc_info=True)


__all__ = [
    "MAX_TOOL_NAME_LENGTH",
    "ConnectionTestResult",
    "McpManager",
    "namespaced_tool_name",
    "tool_name_prefix",
]
