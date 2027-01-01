# AIDA — completed work (through 1.0.0, 2026-10-16)

Everything below is **done, in the code, and covered by the test suite**
(2426 tests green on macOS/Windows/Linux, ruff clean, CI green on all six
matrix legs). It was moved out of `PLAN.md` when that file was cut down to
open work only.

Sections 1–11 were written as the work landed, and are dated as they were
written; §12 brings the record up to 1.0.0. What is still open is in
[`../TODO.md`](../../TODO.md).

Where to look for detail:

| Document | What it holds |
|---|---|
| [`DESIGN.md`](../DESIGN.md) | The enduring design: objective, decisions table, architecture + hard rules, config model, safety model, documents, testing philosophy, dependency policy, distribution. Formerly `PLAN.md` §§1–9. |
| [`README.md`](README.md) | The index of this folder: every planning document for work that is delivered — the ten per-phase checklists, the design notes behind shipped features, and the closed review rounds. |
| `phase01…phase10_*.md` | The original per-phase checklists, still ticked box by box. |
| [`improvement_plan_2026-08.md`](improvement_plan_2026-08.md) | The full-codebase review of 2026-08-22 and the 35 items it produced, each with a dated "Done" note explaining what was actually changed and which tests cover it. |
| [`local_scientific_ai_agent_proposal.md`](local_scientific_ai_agent_proposal.md) | The original pre-`PLAN.md` proposal, kept for history. |

---

## 1. Phases delivered

### Phase 1 — Foundation (`phase01_foundation.md`)
- Repo scaffold, `pyproject.toml` (hatchling), `environment.yml`, MIT license.
- Config system: `~/.aida/` layout, `config.yaml` / `providers.yaml` /
  `workspaces.yaml` / `mcp.json` / `knowledge.yaml`, `AIDA_HOME` override,
  atomic writes, type-coercing loaders that survive hand-edited YAML.
- Secrets in the OS keychain via `keyring`, with environment-variable override.
- Rotating file logging; `aida doctor` with 8 real checks including live
  provider reachability.
- GitHub Actions CI: ruff + pytest on 3.11/3.13 across macOS, Windows, Linux.

### Phase 2 — Agent core (`phase02_agent_core.md`)
- `OpenAICompatProvider` (Ollama, LM Studio, Unsloth, OpenAI, any compatible
  endpoint) and `AnthropicProvider` (Claude direct and via the ANL Argo proxy),
  both streaming, both translating native tool calls.
- Named provider profiles with per-profile model, sampling settings, vision
  flag, and price; switchable mid-session without losing history.
- The agent loop: streaming text, tool dispatch, typed artifacts, iteration
  cap, user Stop (which answers its own cancelled tool calls so history stays
  valid).
- Event stream (`TextDelta`, `ToolCallStarted`, `ImageArtifactCreated`,
  `ContextTrimmed`, `AgentError`, …) shared by every frontend.
- Context building: system prompt + skills files + generated workspace/coding/
  identity blocks; whole-turn history trimming under a token budget.
- `aida chat` CLI with `/profile`, `/max-iterations`, and friends.
- `MockProvider` for testing the loop with no model.

### Phase 3 — MCP (`phase03_mcp.md`)
- stdio MCP client manager: lazy start, concurrent startup, namespaced tools
  (`server__tool`), per-server failure isolation.
- **The keystone:** an MCP `ImageContent` becomes a real `ImageArtifact` with
  decoded bytes, saved to the artifact store and surfaced as its own event —
  never flattened into text.
- Typed conversion for every content-block kind, plus a documented
  "what the model sees" text policy per artifact type.
- MCP groups (named server sets) and skills linked to servers.
- Each server's own `instructions` from the initialize handshake folded into
  the session context.
- Argument coercion: quoted numbers/booleans a model emits are repaired
  against the tool's own schema before dispatch.
- A `mock-mcp` fixture server exercising text, image, JSON, and error results.

### Phase 4 — Persistence and workspaces (`phase04_persistence_workspaces.md`)
- SQLite (`~/.aida/aida.db`): conversations, messages, tool calls, artifact
  metadata; binary artifacts as files, not blobs.
- Crash-safe recording (each message persisted as it lands), resume, rename,
  delete, cleanup-older-than-N-days, Markdown transcript export to
  `~/Documents/Aida/`.
- Named workspaces bundling profile, source folders, target folder, sidecar
  folder name, MCP group, skills, knowledge bases, safety mode, scripting
  settings, and quick tasks; `aida workspace` CLI.
- Broken resumed history (orphaned tool calls from a crash) repaired on load.

### Phase 5 — GUI (`phase05_gui.md`)
- PySide6 desktop app (`aida-gui`): streaming chat, inline images, tool-call
  widgets, artifact open/reveal, attachments and drag-and-drop.
- Qt/asyncio bridge: one background event loop, every core event re-emitted as
  a Qt signal; core never imports Qt (enforced by a contract test), all Qt
  imports through a single `_qt.py` shim.
- Toolbar workspace/profile switchers, conversations sidebar, status bar with
  live token/cost, first-run onboarding dialog.

### Phase 6 — Documents and safety (`phase06_documents.md`)
- Native workspace tools: list, find, search text, read, write, mkdir, copy,
  move, delete, metadata — all timeout-guarded for slow network mounts.
- Allowed-folders safety model with relaxed/confirm modes, always-confirm
  outside the allowed set, `_trash` instead of hard deletes, one confirmation
  channel shared by CLI prompt and GUI modal.
- Document readers: PDF, DOCX, XLSX, PPTX, CSV, JSON, MD, code, images.
- Writers: Markdown in Obsidian layout (images copied to a sidecar folder and
  linked relatively) and DOCX.

### Phase 7 — MCP management UI (`phase07_mcp_management.md`)
- Full management dialog: add/edit/remove servers, live start/stop/restart,
  connection test with timing, per-tool disable and confirm-before-run, group
  creation and assignment, skills linkage, env vars with keychain storage.
- Diagnostics: tool-call log across servers in true call order, raw result
  inspector, per-layer error messages.
- `aida mcp` CLI including import of a standard `mcp.json`.

### Phase 8 — RAG (`phase08_rag.md`)
- Ingestion (chunking, incremental update, rebuild), plain-SQLite index per
  knowledge base, pure-Python cosine retrieval — no vector DB, as decided.
- Local or cloud embedding profiles configured like LLM profiles.
- Per-workspace knowledge bases, retrieval injected per turn as ephemeral
  context that is never persisted or resent, with a citations widget.
- `aida kb` CLI and a GUI management dialog with index build/update.

### Phase 9 — Coding and scripting (`phase09_coding_scripting.md`)
- Code editor dialog with Python highlighting, save/save-as/run/kill, opened
  pre-filled from a chat code block or a generated file.
- Code templates surfaced to the model as name + docstring.
- `run_python_script` / `run_command` with a per-workspace interpreter,
  configurable timeout ceiling, and a command allowlist that is a genuine
  always-confirm gate.
- `fetch_url` as a stdlib-only always-confirmed native tool; web *search*
  deliberately left to an MCP server rather than a built-in adapter.

---

## 2. Review round of 2026-08-22 → 08-26

A full read of the codebase produced 35 items — all closed. Summarized;
each has a dated "Done" note in `improvement_plan_2026-08.md`.

**Bugs fixed (11):** dead MCP quick-panel checkboxes · silent failed profile
switch · `aida doctor` recommending a nonexistent command · scalar-vs-list
footgun in hand-edited YAML · silently truncated replies · `/max-iterations`
reset by `/profile` · unreadable dark-mode error banner · non-atomic config
writes · KB ingest blocking the shared event loop · workspace selector stuck
on "(no workspace)" · a Windows CI race in the bridge tests. Plus a
native-crash mitigation for Qt timer/GC interaction in long GUI test runs.

**Backend (B1–B15):** vision input so the model can actually see the plots ·
per-profile sampling settings and honest cost · Anthropic prompt caching with
visible cache stats · concurrent MCP startup · configurable script timeouts ·
MCP env secrets in the keychain · context-budget visibility · session engine
moved out of `aida.cli` into `aida.core.session` · MCP argument coercion · a
well-known scratch folder every agent and MCP server writes into · Code Editor
reachable from a generated file · conversations sidebar rework · telling the
model where its own MCP output landed · workspace-scoped Quick Tasks ·
assistant name and personal context in the system prompt.

**Front-end / configuration UX (U1–U9):** workspace editor dialog · provider
and embedding profile editor · settings dialog completeness · first-run
onboarding · sidebar polish · better resumed-conversation rendering · assorted
paper cuts · MCP group creation · a documentation sync pass.

---

## 3. Beta-promotion round (2026-08-28)

Review against `PLAN.md` before declaring beta. Five bugs found and fixed,
each with regression tests:

- **Duplicated tool-result payload.** FastMCP servers (pyirena-mcp included)
  return a structured result twice — serialized into a text block *and* as
  `structuredContent`. AIDA converted both, so every such tool result reached
  the model rendered twice: double the tool-result tokens on the exact path
  where results are largest. An exact duplicate is now dropped;
  genuinely-different structured content still gets through.
  (`aida/mcp/results.py`)
- **`aida workspace edit` silently wiped fields it has no flag for.** It
  rebuilt the config from the flags alone, resetting `quick_tasks` (up to ten
  saved prompt templates) and `script_timeout_seconds` on any unrelated
  one-flag edit. Now carries the existing workspace forward and overrides only
  what was passed. (`aida/cli/workspace_cmds.py`)
- **A truncated OpenAI-compatible stream produced an empty reply.** Turn
  termination hung entirely on a `finish_reason` chunk; a compatible server or
  dropped connection that ended the stream without one left the agent loop
  appending an *empty* assistant message — the streamed text vanished and any
  requested tool call was dropped. The turn is now reconstructed from what
  arrived. (`aida/providers/openai_compat.py`)
- **Session startup leaked MCP subprocesses.** Cleanup ran only for
  `UnknownProfileError`, but the same block can raise
  `UnknownProviderKindError` (a typo'd `kind:`) or an unreadable-skills-file
  error — leaving every just-launched MCP server orphaned for the life of the
  process. Cleanup now covers every failure path. (`aida/core/session.py`)
- **Missing source folders were fabricated with parents.** A source folder on
  an unmounted share had its whole path created as empty local directories,
  shadowing the real mount point so the agent reported an empty data folder
  instead of "not mounted". Source folders are now only created when their
  parent already exists; target folders still get `parents=True`.
  (`aida/core/session.py`)

Plus: `aida doctor` now points at the real docs instead of a nonexistent
command; version bumped to `0.1.0b1` with the `Development Status :: 4 - Beta`
classifier; README rewritten for external users with PyPI install
instructions; the "pre-alpha" banner replaced across `docs/`; and the
previously undocumented features (per-profile `max_tokens` / `temperature` /
`supports_vision` / pricing, Quick Tasks, assistant name and personal
context, first-run onboarding) documented.

---

## 4. pyIrena interoperability round (2026-08-28)

Prompted by the observation that AIDA's target audience runs pyIrena too,
and may `pip install` both into one environment in either order.

**Coexistence, verified empirically** (both install orders, in a clean venv,
`pip check` clean afterwards, and AIDA's own `McpManager` launching the real
`pyirena-mcp` — 68 tools discovered, server instructions received):

- AIDA's `gui` extra now mirrors pyIrena's PySide6 exclusions
  (`>=6.6,!=6.7.*,!=6.10.*`). Sequential `pip install` resolves only the
  requirement it was asked for, so a bare `>=6.6` could land on a release
  pyIrena has excluded and break it with nothing worse than a warning.
- Found and documented: pyIrena 1.0.1 on PyPI does not cap `mcp`, so
  `pip install "pyirena[mcp]"` alone pulls mcp 2.x and `pyirena-mcp` fails
  at import (2.x removed `mcp.server.fastmcp`). Installing AIDA into the
  same environment repairs it as a side effect, and pyIrena 1.1.0's own cap
  fixes it properly.
- The remaining hard edge is the Python floor: pyIrena allows 3.10, AIDA
  needs 3.11. A 3.10 environment refuses the AIDA install with a clear
  message rather than breaking anything.

**One-click pyIrena MCP setup** — configuring an MCP server was the hardest
thing a new user faced, and pyIrena is the one server this audience is
guaranteed to want:

- New `aida.mcp.pyirena_setup`: finds `pyirena-mcp` in AIDA's own
  environment, on `PATH`, as `python -m pyirena.mcp.server`, or in sibling
  conda/mamba environments; reports the pyIrena version behind each; builds
  the server config (absolute path — a GUI app inherits no shell `PATH`,
  which is the single most common MCP misconfiguration — plus the
  `pyirena-analysis` group, both skills, and `PYIRENA_MAX_ARRAY_POINTS`,
  with `PYIRENA_DATA_ROOT` on request).
- `aida mcp add-pyirena` and `aida mcp find-pyirena`.
- An **Add pyIrena…** button in the MCP management dialog, which shows what
  it found and confirms before writing anything (an MCP server is code AIDA
  launches on the user's machine), suggesting `PYIRENA_DATA_ROOT` from the
  active workspace's source folder. Also offered on the onboarding screen,
  and only when pyIrena is actually installed.
- An `aida doctor` check reporting both halves — installed or not,
  configured or not — always as OK, never a failure, since a user with no
  interest in pyIrena must not see a red FAIL for a package they chose not
  to install.

**Bundled skills now ship in the wheel.** `skills/` was repo-only, so a
`pip install aida-workbench` user had no skills at all while the
`workspaces.yaml` examples and the pyIrena setup both reference them by
name. They are force-included into the wheel and installed into
`~/.aida/skills/` on demand by `install_bundled_skills`, which never
overwrites a file the user already has.

New docs: `docs/pyirena.md`, plus pointers from the README, `installation.md`,
`mcp-servers.md`, and `gui-overview.md`.

---

## 5. Items from the old "future ideas" list that have since shipped

- **GUI workspace editor, including knowledge-base selection** — shipped as
  `workspace_management_dialog.py` (U1). Was the biggest item in the first
  round of real-use feedback.


---

## 6. Context-window management and compaction (2026-08-28)

The failure this prevented: a long pyIrena analysis conversation dying
halfway through, with no in-app recovery. Full design, steps, and measured
numbers in
[`planning/completed/context_management.md`](context_management.md) (marked
implemented); user-facing docs in
[`docs/reference/context-and-limits.md`](../../docs/reference/context-and-limits.md).

- **Count what is actually sent.** MCP tool schemas, tool-call
  arguments/results (dense-estimated), and vision images are now all
  counted (`aida.core.context.estimate_tool_schema_tokens`/
  `estimate_message_tokens`) — previously the budget summed only the plain
  message list, missing pyirena-mcp's measured ~10,200 tokens of schema
  JSON on every request.
- **Per-profile `context_window`.** `ProviderProfile.context_window` (falls
  back to `AppConfig.max_context_tokens`) plus
  `aida.core.context.history_budget` (context window × 0.85 safety
  fraction, minus reserved output tokens, minus tool-schema tokens, clamped
  to an 8000-token floor). Editable in the Providers… dialog and
  `providers.yaml`.
- **Context-fullness visibility.** A `[context]` line after every CLI turn
  and a **Context: Nk / Mk (P%)** GUI status-bar label, separate from the
  cumulative **Session total:** label.
- **Compaction.** `ChatSession._trim_context`/`_apply_trim_plan` summarize
  dropped turns via the active provider instead of discarding them, with a
  `/compact` CLI command and a **Compact Conversation** GUI action for a
  manual trigger at a task boundary. Falls back to plain trimming if the
  summarization call itself fails.
- **Recovery from a full context.** Compaction (automatic and manual) is
  the fix — a conversation now recovers headroom instead of every later
  turn failing identically.

Documented in `docs/context-and-limits.md`, cross-linked from
`docs/providers-and-secrets.md`, `docs/mcp-servers.md`, and `docs/pyirena.md`.

---

## 7. Small decided items round (2026-08-29)

`PLAN.md` §1.5 listed eight small, already-decided items. Four were
ready to implement outright; the other four needed either a real UX
decision or missing domain knowledge and stayed in §1.5, deferred with the
reason noted there.

- **Estimated tool count per MCP group.** `GroupsDialog` sums
  `McpManager.tool_names()` across each group's *running* member servers
  and shows it next to the group (e.g. "(3 tools)", or "(2 tools from 1/2
  running)" when some members aren't started) — a server that isn't
  running is called out as such rather than folded into a silent zero.
  (`aida/ui/qt/mcp_management_dialog.py`)
- **Images placed within a report, not just appended.**
  `write_markdown_report` and `write_docx_report` now accept a
  `{{image:ARTIFACT_ID}}` placeholder inside `body`; it's substituted
  in place with that image's link (Markdown) or becomes an inline
  `DocxSection` at that point (DOCX). Anything not placed with a
  placeholder still lands after the body exactly as before, so this is
  purely additive. The bundled `pyirena-usage` skill now teaches the model
  to use it for reports covering more than one fit or dataset.
  (`aida/documents/writers/md_obsidian.py`, `aida/documents/tools.py`,
  `skills/pyirena-usage.md`)
- **A free `AnthropicProvider.ping()`.** Now calls `models.list(limit=1)`
  instead of a real paid 1-token `messages.create(...)` — `aida doctor`
  and profile validation both stop spending money just to confirm a key
  works. Falls back to the old paid ping only for a proxy (e.g. the ANL
  Argo proxy) that doesn't implement the newer Models API.
  (`aida/providers/anthropic_.py`)
- **Install Bundled Skills… button.** The Skills dialog can install
  AIDA's sample skills (`saxs-basics`, `pyirena-usage`, `review-checklist`)
  directly, instead of only as a side effect of `add-pyirena`.
  (`aida/ui/qt/mcp_management_dialog.py`)

---

## 8. "Allow for this chat" — remembered safety confirmations (2026-09-03)

Bug report, in effect: a `confirm`-mode workspace pops an identical dialog
for every single write into the same already-allowed folder — five
scratch files written to one folder is five dialogs — which is exactly
the kind of repetition that trains a user to stop reading and just click
"Yes." The fix is a third answer, "Allow for this chat," alongside every
existing Deny/Allow — not a permanently relaxed workspace, and nothing
written to `workspaces.yaml`/`config.yaml`.

Decided scope: remembering is folder-level (the containing folder, not
the exact file, not subfolders) and per-action (approving a write never
covers a delete or a read in the same folder). Shell commands
(`authorize_execute`) are scoped by working directory instead — a
deliberately bigger grant, since a remembered approval there also covers
*different* future commands from that same directory. MCP per-tool
"confirm before run" flags are scoped by exact tool name. A folder outside
every allowed root participates too (not just in-bounds `confirm`-mode
folders). `fetch_url` is the one deliberate exception — it always asks,
unconditionally, with no remember option — enforced two independent ways
(the URL fetcher never attaches a scope to its own confirmation, and the
remembering layer only ever caches an explicit allowlist of action kinds
that omits `fetch_url`), so the guarantee can't be broken by a future
change to only one of those two places.

Mechanism (`aida/core/confirmation.py`): `ConfirmationRequest` gained a
`remember_scope: str | None` field (`None` = never remembered). A new
tri-state `ConfirmAnswer` (`DENY`/`ALLOW_ONCE`/`ALLOW_FOR_CHAT`) is what
the two *interactive* raw callbacks — `cli_confirm`
(`aida/core/session.py`) and `ChatBridge._confirm_interactive`
(`aida/ui/qt/bridge.py`) — return; a `RememberingConfirm` wrapper turns
that back into the plain bool every `ConfirmCallback` consumer
(`SafetyGuard`, `McpManager`) already expects, caching an
`ALLOW_FOR_CHAT` answer under `(action, remember_scope)` for its own
in-memory lifetime. One `RememberingConfirm` instance lives exactly as
long as one chat: the CLI builds one per `_start_session` call (one per
process), and `ChatBridge` builds exactly one per bridge instance, shared
between `start()`'s default and the separate `McpManager` built lazily by
`_ensure_mcp_manager()` (missing that sharing would have silently
defeated confirmation there once the interactive callback stopped
returning a plain bool — enums are truthy, so `if not approved` would
never fire). `SafetyGuard.authorize_run_script` was given its own
`"run_script"` action string, distinct from `authorize_execute`'s
`"execute"` — they used to share the literal string, which would have let
an approval for one silently cover the other whenever a script's folder
and a shell command's cwd happened to coincide, exactly the cross-action
leak the per-action scoping rule above was meant to prevent.

Every non-interactive `ConfirmCallback` consumer (tests, headless mode's
`build_headless_confirm_callback`, an explicitly-supplied callback) is
untouched — only the two interactive raw callbacks changed their return
type, and only the two places that supply *defaults* wrap them.
Documented in
[docs/reference/safety-and-permissions.md](../../docs/reference/safety-and-permissions.md#allow-for-this-chat).

---

## 9. Phase 10 — automation, the half that shipped (2026-09-03)

`PLAN.md` §1.2 tracked Phase 10 as one item with fourteen checkboxes; this
is what got ticked. The *shape* was decided first, in
[`phase10_scheduling_design.md`](phase10_scheduling_design.md): four layers
(`run` → `workflow` → `schedule` → trigger), where only the top layer
touches the operating system. Three conclusions from that design drove
what was built:

1. **Workflows and scheduling are separable, and workflows are most of the
   value.** "Replay this analysis on a new folder" needs no clock at all.
   Shipped first, complete.
2. **In-app scheduler first, OS schedulers later and additively (Option
   A).** The launchd/Task Scheduler/systemd installers remain deliberately
   unbuilt — see
   [`docs/guides/workflows.md`](../../docs/guides/workflows.md#why-no-os-level-scheduler).
   Nothing built for the in-app scheduler is thrown away if they are added
   later (`ScheduleEntry.trigger` exists for exactly this reason).
3. **The blocker nobody sees coming is secrets, not clocks.** The existing
   env-var fallback (`AIDA_SECRET_<PROFILE>`) is what `aida run`,
   `workflow run` and scheduled fires authenticate through, and `aida
   doctor` now reports per-profile whether that is actually in place.

Delivered:

- `aida run --workspace W "prompt"` — non-interactive single turn: exit
  codes distinguishing step failure from config error, `--json` output,
  stdin prompt, `--input file…` attachments.
- Headless confirmation policy: fail-with-message by default;
  `--yes-in-allowed` narrows the workspace's own safety mode and never
  widens it; MCP `confirm_before_run` flags need explicit
  `--preapprove-tool`/`preapproved_tools:` pre-approval; never hangs
  waiting for a human who is not there.
- Non-interactive secret access: env-var fallback for every `secret_ref`
  (already existed), plus an `aida doctor` check for it.
- Stored named workflows in `~/.aida/workflows/NAME.yaml` — workspace ref
  plus steps, placeholder substitution, optional `expect_files` per step,
  `aida workflow run/list/show/validate`. All steps share one session.
- "Save this conversation as a workflow" from the GUI, and a Workflows…
  management dialog that runs one into a normal conversation view.
- Failure semantics: a failed step stops the workflow with a clear report
  and leaves partial output in place.
- Reproducibility manifest per run (`run-<name>-<timestamp>.aida.json`) —
  the by-product of the workflow runner that `PLAN.md` §2.6 asked for.
- In-app scheduler over `~/.aida/schedules.yaml` (definition) plus SQLite
  last-run state (`schedule_runs`, migration 3): due/catch-up-once
  semantics, no overlap (in-process guard + cross-process advisory lock),
  its own session rather than the user's, visible last-run status in the
  GUI dialog, and a status-bar failure indicator. Definition and run
  history are deliberately separate files — user-edited config and
  machine-written history should not be the same thing.
- **Added beyond the original scope, from GUI hands-on testing:** the
  scheduler *defers, not skips* a due job while the user is actively using
  AIDA. A running turn hard-blocks it; unsent input text or recent
  activity soft-blocks it for a configurable quiet period (default 5 min),
  waived after a configurable cap (default 1 h) except mid-turn. The
  status bar shows **⏳ N jobs waiting**; both timings are in Settings.
  See [`docs/guides/workflows.md`](../../docs/guides/workflows.md#deferred-not-skipped--the-scheduler-and-you-at-the-same-time)
  and §7 of the design doc.
- `docs/workflows.md` — usage for all three layers, headless confirmation
  and secrets caveats up front, and why OS-level triggers were deferred
  rather than built.
- Tests: `aida run`/workflow/scheduler covered end to end with
  MockProvider + mock-mcp (1705 tests total, non-GUI + GUI), including
  catch-up-fires-once, overlap-skips, a clock jumped backwards, and the
  full deferral policy.

Still open, and still in `PLAN.md` §1.2: the **distribution** half —
release automation and the conda decision — plus the deliberately deferred
`aida schedule install/uninstall/status` native-trigger generators.

---

## 10. Document reading budget — the truncation-on-truncation bug (2026-09-04)

Reading or attaching a real document (a multi-page PDF, say) silently
handed the model well under one page of it. `read_document()` already
truncates PDF/DOCX/XLSX/PPTX/text content to a 20,000-char budget, but
both the `read_file` tool and the GUI's drag-and-drop/"Attach…" path then
ran that text through `describe_for_model()`'s own separate 4,000-char
default *on top*, with neither call site overriding it.

The user-visible symptom was worse than a clipped document: a dropped
journal paper arrived truncated almost immediately, and the model —
correctly noticing the content was incomplete — fell back to writing and
running its own PDF-extraction script via `run_python_script`, costing two
script-execution confirmation dialogs for something that should need none.

Both call sites now share one larger *interactive* budget
(`INTERACTIVE_MAX_CHARS` = 100,000 chars, `INTERACTIVE_MAX_PDF_PAGES` =
150) and pass a matching `max_chars` to `describe_for_model()`, so a full
paper reaches the model in one native `read_file` call or attachment. This
is the pattern RAG ingestion already used for itself. Three budgets now
exist deliberately and are named as such in `aida/documents/readers.py`:
`DEFAULT_MAX_CHARS` for cheap fallback text reads, `INTERACTIVE_MAX_CHARS`
for the two paths above, and ingestion's own much larger
`_INGEST_MAX_CHARS` (which wants the whole document for chunking, not for
chat context).

Note for anyone extending this: these readers extract **text only**.
Images embedded in a PDF, DOCX or PPTX are not extracted and never reach
the model — see `PLAN.md` §2.4 and
[`document_images.md`](document_images.md).

---

## 11. Conversation organization, documents, figures and OCR (2026-09-05)

Four days of work, delivered as `PLAN.md` §1.3 plus the four phases of
`documents_implementation.md`. The design rationale lives in
[`multiuser_plan.md`](multiuser_plan.md),
[`document_images.md`](document_images.md) and
[`documents_implementation.md`](documents_implementation.md); this is the
summary of what exists now.

**Conversation organization — a `user` label, not authentication.** A
nullable `conversations."user"` column (migration 4), an active name
resolved `--user` → `$AIDA_USER` → `config.yaml`, `{user}` expanded into
`records_dir`/`target_folder`/`saved_scripts_dir`/`templates_dir`/
`source_folders` *before* `SafetyGuard` builds its allowed roots, a toolbar
picker, sidebar filtering with **All users** and **(no user)**, **File ▸
Manage Users…** for rename/merge/clear, right-click **Move to User** for
individual conversations, and per-user `user_context` falling back to the
install-wide text. Anyone can pick any name; the docs say so in those
words.

**Attachments are kept and deleted with the conversation.** Documents a
person attaches are copied into `<records_dir>/attachments/<conv8>/` with
the text extracted from them, listed in the Markdown transcript, and
removed when the conversation is deleted — with the folder's real path
recorded on the row rather than recomputed, so moving the Records folder
cannot strand a copy of somebody's manuscript. `aida doctor` reports
orphans and `aida conversations gc` removes them.

**Figures are pulled, not pushed.** `list_document_figures` returns a text
index (label, caption, page, confidence) and `get_document_figure` returns
one image by label, so a twelve-figure paper costs a couple of hundred
tokens to describe and the vision budget goes on the two that matter.
Extraction is lazy and cached. Labels are honest: `high` on a single-column
page, `low` on multi-column where caption pairing is a guess, `none` when
no caption was found.

**Optional Mistral OCR** raises that ceiling by resolving reading order —
off by default, enabled per workspace, asking before each document leaves
the machine, refusing in unattended runs without explicit pre-approval, and
always falling back to the built-in extractor with a note saying it did.

**Diagnostics, because none of the above is observable by staring at it:**
`aida documents figures FILE` runs the real path and reports which backend
ran and *why*; `aida documents verify-ocr` and Settings' **Verify key**
check the key without uploading anything.

Along the way: the readers now say how many images they dropped and detect
a scanned PDF instead of returning silently empty text (`COMPLETED.md` §10
covers the related budget fix), and `tests/ui/conftest.py` turns any real
modal dialog in a GUI test into an immediate named failure rather than a
hung suite.

---

## 12. From 0.1.0b1 to 1.0.0 (2026-09-05 → 2026-10-16)

Sections 1–11 above stop at 0.1.0b1. What follows covers the six weeks
that turned a beta into a release: two betas, the first non-beta release
(0.1.0, 2026-09-16), 0.2.0 (2026-10-01), and the round after it. The
per-release detail is in [`../CHANGELOG.md`](../../CHANGELOG.md); this is the
shape of it, which the changelog's reverse-chronological entries do not
show.

Almost all of it came from *use*, not from the plan. The pattern worth
recording: nearly every item below starts life in the changelog as a
quoted user report — "the Stop button seems to get stuck", "I have about
15 of them and the list is getting needlessly long", "the display in the
Conversation column is not very helpful". A beta on a real beamline
machine found things no phase checklist had thought to ask about, which
is what `PLAN.md` §1.1 said a beta was for.

### Portability — moving a setup between machines (Tiers 1 and 2)

The one genuinely new capability in this stretch, and the only item here
that was planned rather than reported. `aida config export` / `import`,
File ▸ Export/Import Setup…, and `aida.portability`: profiles,
workspaces, MCP servers, knowledge-base definitions, schedules,
workflows, skills and prompts in one **secret-free** zip, with
`${HOME}` / `${AIDA_HOME}` / `${CONDA_ENV:<name>}` path translation and a
report naming what the target machine is still missing — as runnable
commands, so re-entering a handful of keys replaces the encrypted
secrets sidecar that was considered and rejected.

Tier 2 added `--list`, `--only KIND:NAME` with transitive dependency
closure (`aida.portability.closure`), `--map FROM=TO` prefix remapping,
the import dialog's Contents/Paths tabs, and `--check` as a genuinely
side-effect-free dry run — it had been creating things while claiming not
to. Analysis in [`portability.md`](portability.md); user guide in
[`../docs/guides/moving-and-sharing.md`](../../docs/guides/moving-and-sharing.md). Tier 3
(the database, artifacts and indexes) stays open.

### Reach — remote MCP, and three more one-click presets

- **Remote MCP servers over streamable-HTTP.** Until 0.1.0 every server
  had to be a local subprocess. `PLAN.md` §2.7 had listed remote
  transport as deliberately *not* done until AIDA implemented it
  properly; this is that implementation.
- **`aida mcp add-aievaluator` and `add-epics-mcp`** generalize the
  `add-pyirena` pattern to the two servers
  [`PLAN_INSTRUMENT_INTEGRATION.md`](../PLAN_INSTRUMENT_INTEGRATION.md)
  needs. The EPICS preset's write rules ship marked `TODO(verify)`
  against the real PVs on purpose — a safety policy nobody has checked
  against the instrument should say so in the code.
- **An Axis camera server** (`docs/axis-camera.md`) — the work that
  prompted §2.8's sample-holder recognition analysis.

### MCP at pyIrena scale

pyirena-mcp's ~110 tools stopped being a theoretical concern when a real
session on `usaxscontrol` hit the ANL Argo gateway's 128-tool cap at a
combined 137 (`array_above_max_length` — a proxy-side limit invisible
when talking to a provider directly). Two curation fixes shipped:
`aida.core.session` warns past 100 tools, and the MCP dialog's Tools tab
groups a large server's tools into collapsible categories
(`aida.mcp.tool_grouping`) instead of one flat scrolling list. Neither
lowers the cap. A dispatcher pattern in pyirena-mcp that would was
analysed and, by 2026-12-23, dropped: MCP servers work well enough at this
scale, and the analysis was deleted.

### Making a long turn legible, and stoppable

- **A run of tool calls is one collapsible line** (`ToolCallGroup`), with
  View ▸ Tool Calls to choose the display mode and the choice persisted.
  A twenty-call analysis stopped burying the reply.
- **Stop now stops**, and says so the instant it is pressed. The button
  had been getting stuck; cancellation now interrupts a generation
  promptly and the button acknowledges the press rather than looking
  dead while the turn unwinds.
- **`max_agent_iterations` raised from 10 to 50.** The cap counts
  provider round-trips, not tool calls, and one round-trip can bundle
  several — so 10 was tight enough that ordinary multi-step tasks, not
  just long analyses, hit "iteration cap reached" mid-task.

### Conversations that are findable

Delivered in the round after 0.2.0, and the clearest case of a user
report reshaping a feature. A conversation had been named after the first
line the user typed — "can you look at the file I just put in the target
folder and" — which is almost never a name.

- **Conversations name themselves.** Once the first reply lands, the
  model replaces the placeholder with a short name drawn from what the
  conversation is actually about, re-checked every five turns with the
  current title fed back and `KEEP` as the expected answer. It reuses
  compaction's machinery exactly (`aida.core.titling` → one bare
  `role="user"` request through the *active* provider, no tools), so
  there is no second "utility" profile to configure and nothing here can
  fail a turn. Renaming it by hand switches automatic naming off for that
  conversation permanently.
- **The name is visible while you chat** (`ConversationHeader`), with the
  workspace, profile and user label under it.
- **The Conversations column is two lines per entry, grouped by date** —
  Today / Yesterday / Previous 7 days / month, title on its own line,
  "when · workspace · user" dimmed underneath. The old single line led
  with the timestamp, so on a narrow column the elide ate the title.

### Skills as a live control

Skills are pasted whole into the system message, so a paper-review
workspace with separate summarize / review / related-work skills gave the
model three competing playbooks at once. The right-hand **Skills** panel
now lists every skill with a checkbox; each toggle rebuilds the system
message immediately and the next turn carries one notice telling the
model what changed — including that it should stop following a removed
skill's instructions from earlier replies. Repeated toggles collapse into
a single net notice. "Save to Workspace" keeps the selection for future
chats; the selection itself is not stored with the conversation, so a
resumed chat starts from the workspace's skills.

### Two AIDAs on one beamline machine

`aida.core.proc_lock.config_write_lock`, plus an `expected_mtime` check on
every `save_*_config` call, turns a silently-lost concurrent config edit
into an explicit conflict the caller can react to — without a
single-instance lock, which would block the two-instances-on-purpose
workflow this exists to support. The SQLite half was already covered (WAL
plus `busy_timeout`). Schedules also gained `reuse_chat`, so a daily
report accumulates in one conversation instead of creating a new one
every fire.

### The long tail that a beta is actually for

Windows paid the most attention: a console window popping behind the Qt
window on every `aida-gui` launch (fixed by moving to `gui-scripts`, which
builds a windowed-subsystem stub), SSHFS-mounted drives, pyIrena MCP
discovery, and a hang on quit after killing a running script. Linux got
headless-login secret storage and a PySide6 import diagnosis that
distinguishes a missing system Qt library from a wheel needing a newer
glibc than the machine has — the latter being why the `gui` extra now
caps PySide6 below 6.11, after 6.11's wheels broke `aida-gui` on an APS
control machine with glibc 2.28.

The rest, briefly: `edit_file` so the agent can change part of a file
rather than rewrite it; drag-and-drop anywhere in the chat window;
figures extracted from Word documents; copyable error banners; font-size
changes applying to the conversation already on screen; the Configure
menu, which took seven setup dialogs off a toolbar a beamline user never
touches; per-workspace scripts and templates folders; conversation export
to Markdown; and twenty-odd more text file extensions recognized.

### Where that leaves 1.0

Every phase implemented, 2426 tests green on three OSes, `aida-workbench`
on PyPI with an automated publish workflow, and six weeks of real use
behind the rough edges. The open list — manual acceptance demos that need
a beamline, a conda-forge decision, portability Tier 3 — is in
[`../TODO.md`](../../TODO.md), and none of it is a missing feature.

## 13. The November 2026 code review, and 1.1.0 (2026-11-09 → 2026-11-13)

An external review of `main` at `6f4dcdd` (1.0.1 plus the unreleased
retry work) found four bugs worth fixing before the next release, all
reproduced, plus lower-priority risks, cheap improvements and planning
drift. Every item below is done and in `CHANGELOG.md` under 1.1.0. The
review document itself was retired once worked through. Its item codes
still appear in test comments, so they are kept here.

**Bugs.**
B1: a mid-turn context trim stopped the rest of the turn being saved (the
persist index was not shifted when trimming rewrote the message list).
B2: an unwritable `.md` transcript failed every turn before the model was
called. B3: one unexpected error stopped the scheduler for the session and
the run was not recorded; `{}` or a stray brace in a workflow prompt was
one trigger. B4: Stop pressed during title generation cancelled the next
message. B5: a syntax or structure error in any config file was a raw
traceback (on Windows, `aida-gui` failed silently). B6: schema migrations
were neither atomic nor safe across two processes (now
`persistence/migrate.py`). B7: the per-server MCP call log grew without
limit. B8: cleanup in `McpManager`, `ChatSession.aclose` and
`run_workflow` stopped at the first failure. B9: native tools did not
coerce argument types, so `overwrite: "false"` overwrote. B10: a dead MCP
server was not noticed.

**Improvements.** P1: knowledge-base vectors cached and normalised per
chat, scoring off the event loop, NumPy used if present (2.4 s to about
0.03 s per turn at 11,800 chunks). P2: titling off the turn path. P3:
debounced sidebar search over user and assistant messages only. P4:
startup warnings as structured `StartupNotices` shown by each frontend.
P5: typed `ConfigFileError` naming file and line (the B5 fix). P6:
scheduler health in the status bar.

**Drift and housekeeping.** D1/D2: `TODO.md` and `PLAN.md` brought up to
1.0.1. D5: remote MCP servers are trusted like local ones once configured,
recorded in `DESIGN.md`. D6: `{user}` expanded in the workflow runner. D7:
`AGENTS.md`, `CLAUDE.md`, `py.typed`, ruff `W`. D3/S7: comment hygiene in
`core/session.py` and `ui/qt/bridge.py`. S2/S3: `ConversationStore` as a
context manager at all 12 window sites; `core/session.py` documented as
the composition root.

**Tests.** T1 to T5 cover B1 to B5. T6 makes the suite root-safe. T7/T8
added a lower-bound dependency CI job (floors raised to `openai>=1.55.3`,
`anthropic>=0.41`) and a Python 3.12 leg.

**Still open:** S1, splitting `ui/qt/main_window.py`, `core/session.py`
and `config/settings.py` along the seams the review named, when each is
next worked on. Tracked in `TODO.md` §4.

**Also in 1.1.0.** Repeating workflow steps (`repeat_until`), for long
batch jobs that keep their progress in a state file; a fix for queued
signals from a retired `ChatBridge` reaching the new chat (Qt delivers an
already-queued cross-thread call even after `disconnect()`, which showed
up as a Windows-only CI failure); and live application of changed global
allowed folders.

## 14. Context compaction in long agent runs (2026-11-20)

**What happened.** A proposal-review session (profile `Splash-Flash`, 512k
window) ran out of context although both automatic and manual compaction
ran. It had 395 messages and ~1.78 M characters but only 5 user messages,
so 5 turns; one turn alone held 157 messages and ~840k characters, mostly
`read_file` results at the 100,000-character cap and `web_fetch` results.
The log showed `239 message(s) -> 239 (1 turn(s) summarized)` repeating,
and the same loop (~30 times) on 2026-11-05.

**Root causes.** (1) The smallest removable unit was a whole turn and the
last 4 turns were always kept, so a run that sits inside 1 to 3 huge turns
could not be reduced, and "Compact Conversation" did nothing visible.
(2) The summary was a `role="user"` message, hence a turn of its own; once
it was the only turn above the floor, every round trip re-summarized it.
(3) Old tool results inside a turn were never shrunk. (4) No per-result
cap relative to the budget. (5) The summary request carried every dropped
turn with full tool results and could itself exceed the window, falling
back to a plain drop. (6) Nothing told the user when compaction could not
get under budget.

**What changed** (`core/context.py`, `core/session.py`, `core/agent.py`):

- *Stage A*, `shrink_old_tool_results`: before any turn is dropped, old
  tool results (and long string arguments of old tool calls) become
  one-line stubs that keep `tool_call_id` and `name`, oldest first, never
  in the last 3 tool rounds. It shrinks to 80 % of the budget once
  triggered, so it does not change old history (and break the prompt
  cache) on every round trip. Stubs are recognized by a content prefix,
  so no persisted schema changed. Before shrinking or dropping anything
  mid-turn, the session records any not-yet-recorded messages, so only
  persisted messages are ever replaced and the DB keeps full text.
- *Summary handling*: `plan_trim` holds a summary at the front aside as
  `TrimPlan.previous_summary`; it is never dropped on its own, and a later
  compaction folds it into the new summary (rolling summary).
  `clear_context` passes `keep_summary=False`.
- *Turn floor*: when still over budget at 4 kept turns, `plan_trim` goes on
  to `fallback_min_recent_turns`, which the session sets to the turns of
  the running `send()` (so the user's request is kept even when a context
  or steering message, also `role="user"`, splits the turn). Manual
  `compact_now()` runs stage A at target 0 first.
- *Per-result cap*: `AgentLoop(tool_result_filter=...)`; the session caps a
  result at 5 % of the history budget (8k to 100k chars), saves the full
  text to `<scratch>/tool-results/` and keeps head, tail and path.
  `read_file` gained `offset`/`length` to page through it.
  `ToolCallFinished` still carries the full result for the frontend.
- *Summary request*: tool output clipped to 1,500 chars at each end, and
  the transcript split into pieces of about half the budget, each merged
  into the running summary.
- *Visibility*: `ContextTrimmed` gained `shrunk_tool_results`,
  `over_budget` and `budget_tokens` (defaulted), and a `describe()` both
  frontends use. "Still over budget" is reported once per turn; the GUI
  shows it as a banner in the chat.
- *Doctor*: `max_tokens` over 15 % of `context_window` is a note.

**Choices made against the original proposal.** The rolling summary
replaces "chunk, then combine chunk summaries": one mechanism covers both
the merge of a previous summary and an oversized transcript. "Still over
budget" rides on `ContextTrimmed` rather than a new event type, so CLI,
GUI, bridge and serialization needed no new branch. Spilled results live
in scratch (cleaned on the scratch retention schedule), not in the
conversation's record; the DB stores the capped message the model saw.

**Follow-up, 2026-11-21.** A torture test (conversation `7c728e95`,
Splash-Flash at 1M window and `max_tokens: 64000`, 433 messages, ~3.2 M
characters, ~250 tool calls) confirmed stage A: two passes (34 and 24
results), each reaching the 80 % target at once, with no summary loop.
It found two other problems:

- *Two stops mid-task*: text-only replies announcing an action ("Writing
  the dossier now.") ended the turn, each followed after the user's nudge
  by the largest `write_file` of the session. Most likely the reply hit
  `max_tokens` (Qwen's reasoning counts against it) and the server dropped
  the incomplete tool call; a partially streamed call already arrived
  with `UNPARSED_ARGUMENTS_KEY` and was answered, so the server must have
  sent none. AIDA could not tell, because `AgentLoop` ignored
  `stop_reason`. Now: every turn-ending round trip logs stop reason,
  output tokens and reasoning length (`MessageFinished.reasoning_chars`,
  from `reasoning_content`/`reasoning` or Anthropic `thinking_delta`);
  a `length` stop with no usable tool call gets one `LENGTH_NUDGE` per
  turn and then ends with an error; a short reply that announces a step
  after tool work gets `STALL_NUDGE` (at most 2 per turn,
  `auto_continue_on_stall`), both emitted as `TurnNudged`.
  The proposal's stall rule ("any text-only reply under 300 chars after a
  tool round") was narrowed to replies phrased as an upcoming action,
  because a short "Done — saved to fig.png." after tool work is the
  ordinary end of most tasks and would have drawn a pointless extra call.
- *Web search was 59 % of the context* (69 calls, ~28k chars each):
  `DEFAULT_TOOL_RESULT_CAPS` holds `*web_search*`/`*search_web*` to
  10,000 chars; `AppConfig.tool_result_char_caps` (new config kind
  `dict[str,int]`) adds patterns, merged over the defaults at use so a
  saved config does not freeze them.
- *Tool errors*: `search_text` takes a file; `run_python_script` on a
  missing script says to write it first in a separate step.

**Second follow-up, 2026-11-21 evening** (conversation `ba1b5437`, 371
messages, 213 tool calls, ~1.56 M chars). The history peaked at ~450k of a
~764k budget, so stage A never ran; the web search cap trimmed all 45
searches; the "write it first" hint worked. The two remaining stops both
ended with `stop`, not `length` (17:09: 175 chars of text behind 17,316 of
reasoning; 17:17: 139 behind 15,094), which ruled out the output-limit
theory for them, and one was missed because its wording matched none of
`_ANNOUNCES_STEP`. Changes:

- *Stall by shape* (`is_stall`): short reply (≤ 300 chars) behind
  reasoning ≥ 3,000 chars and ≥ 10× the text; phrasing stays the fallback
  for providers with no reasoning; questions and closing offers excluded.
  Providers now keep the last 1,500 chars of reasoning
  (`MessageFinished.reasoning_tail`), logged at INFO for any short reply
  after tool work, never stored.
- *Tool call in the reasoning*: detected (`<tool_call>`, `<function=`,
  `{"name":…,"arguments":…}`) and answered with a nudge asking the model
  to send it. **Not executed**, against the proposal: reasoning routinely
  contains drafted calls the model then rejects, and AIDA running one would
  be acting on something the model never sent. The log line settles
  whether this is what happens.
- *`run_command` shell syntax*: `shell_syntax_problem` (shlex with
  punctuation splitting, so quoted operators pass) refuses `&&`, `||`,
  `|`, `;`, redirection, `$(`, backticks and shell keywords before the
  safety prompt; the description says "no shell". Running through a shell
  after confirmation was not adopted (DESIGN.md §5: never `shell=True`).
- *Unknown tool*: prefix-before-`=`/`(`/space or difflib ≥ 0.8 suggests
  the tool and its required arguments; never run automatically.
- *Fetch caps*: `*web_fetch*`, `*fetch_url*`, `*web_extract*`,
  `*tavily_extract*` at 15,000 chars. The proposed `*extract*` was
  narrowed: it would also catch unrelated tools.

## 15. Scanned PDFs read by a vision model; Mistral OCR removed (2026-11-21)

**Why.** Mistral's free OCR tier stopped working from AIDA, and uploading
papers to a third party was always its weak point. Two gaps: scanned or
image-only PDF pages gave the agent no text (the reader only said so), and
figure/caption pairing on two-column papers, the one job Mistral did.

**Design** (`documents/ocr/vlm.py`, `documents/ocr/common.py`):

- Pages are rendered with PyMuPDF (longest side 1540 px, JPEG above
  3.5 MB) and sent through the ordinary provider layer, so Argo,
  Anthropic and local OpenAI-compatible servers all work with no new
  transport and no new dependency. `ImageRef.max_edge_px` (in memory, not
  saved) lets a page render bypass the 1024 px vision downscale.
- Route order: `AppConfig.ocr_profile` if set, then the chat profile if
  `supports_vision`, else a message naming the profile and the fix. A
  route that converts nothing falls through to the next with a note; a
  failed page is a marked gap. Concurrency 1 for loopback, 3 for remote.
- Privacy: the chat route and loopback OCR profiles need no consent; a
  dedicated profile on a different remote host asks once per document
  (`ocr_page_upload`, rememberable, refused in unattended runs unless
  pre-approved).
- `read_file` converts pages under the 50-chars-per-page threshold (or all
  pages with `ocr: true`) and marks converted pages. GUI attachments are
  extracted on the GUI thread, which has no model, so a scanned
  attachment's text points the agent at `read_file` with the file's path,
  and the status bar names the route or why there is none.
- Figures: the built-in extractor runs first; only pages with a figure
  below "high" confidence are converted, and captions are taken from the
  placeholders in reading order when the counts match (one figure on the
  page: "high"; several: matched in order, built-in confidence kept, since
  image order is not guaranteed to be reading order).
- Cache: `~/.aida/cache/ocr/<sha256>/`, keyed by model, render size and a
  conversion version. A central cache rather than the document's assets
  folder, because `read_file` also converts files that are not
  attachments.
- Settings: `ocr_backend: auto | off` (default auto) and `ocr_profile`
  replace the workspace `use_ocr`; an old `use_ocr` key is ignored with a
  one-time log line and dropped on save. The `ocr` extra is kept empty so
  existing install commands do not warn. `aida documents convert`
  replaces `verify-ocr`; doctor prints the route.

**Tested live** against `Maternion/LightOnOCR-3:4b` on Ollama 0.40.17
(synthetic scanned two-column page): with the prompt before the image, and
equally with the image first, the model wrote the page into its
`reasoning` and returned empty `content`, deterministically at
temperature 0. `think: false` is ignored on Ollama's OpenAI endpoint;
`reasoning_effort: "none"` works (clean content, 2.7 s instead of 6 s).
Hence `convert_page`: an empty reply with reasoning is retried once with
`REASONING_OFF`, and the route keeps it for later pages. Not sent up
front, because AIDA only auto-drops sampling parameters and other
providers may reject it. The model wrote `![image](image_1.png)` rather
than the requested `![fig-N]`; the placeholder regex accepts any image
link, and caption pairing parsed it. Fallback from a broken OCR profile
(404) to the vision chat model and the no-vision message were also
checked live. Also: the page request now closes its stream with
`aclosing` (an unclosed stream printed an httpcore traceback at exit).

**Left out on purpose, in TODO.md:** cropping figures from LightOnOCR-2
`-bbox` boxes (its output format needs a real model to verify), a "Test
on a page" button (the CLI covers it), a per-profile prompt override, and
the model comparison a docs recommendation needs.


### 15.1 Attached files readable from the conversation folder (2026-11-21)

Live test: a PDF attached in the GUI was read and its figures extracted,
yet the agent reported it "couldn't locate the file on disk" and searched
outside the allowed folders. The copy in
`<records_dir>/attachments/<conv8>/` existed, but the message never named
it (it was made after the message was recorded) and `authorize_read`
treated that folder as outside. The scanned-page note also pointed at the
original path, which is usually outside the allowed folders too.

- `ChatSession._run_turn` copies attachments first and appends their paths
  (`documents.attachments.append_attachment_locations`).
- `SafetyGuard.readable_roots` / `allow_reading()`: read without asking,
  nothing else. Kept separate from `read_only_roots`, which also lets
  scripts run under the workspace's mode; an attached script must not.
  `start_session` adds the conversation's attachments folder.
- The GUI's scanned-page note now points at the saved copy.

### 15.2 Long PDFs and equations drawn as images (2026-11-21)

Live test on a 22-page two-column proof with 13 figures: equations (1)–(8)
arrived as numbers only, and the text stopped on page 17 with no note.

- Truncation: `_read_pdf_file` appended its notes after cutting to
  `max_chars`, and every caller (`describe_for_model`) cut again at
  `max_chars`, which removed them. The text is now shortened so the notes
  fit, and a truncation note gives the stop page and the `read_file`
  offset. Offsets match `read_file`'s paged mode because both read the same
  text.
- Equations: `readers.missing_equation_numbers` flags a line that is only
  "(n)" with no other text overlapping its height and centred in its column
  (within half a page width to the left). `pdf_pages_to_convert` adds those
  pages to the scanned ones for `read_file` and `aida documents convert`;
  the plain reader adds a note naming the equations. The GUI status-bar
  hint still covers scanned pages only.

Checked on the real paper (`pagination_DES_120805.pdf`, 24 pages, proof
with an "UNCORRECTED PROOF" watermark). The first version found 5 of 8
equations and two false hits; three rules came out of it:

- The diagonal watermark is one text line spanning the page; it hid every
  right-column number. Rotated lines (`dir` not horizontal) are skipped.
- A WAXS table row "(100) (110) (200)" matched. A number must now end at
  its column's right edge: the median right end of the lines passing
  across its position (median, because a full-width figure caption spans
  both columns and otherwise moved the left column's edge to the page
  margin).
- Result: Eqs. (1)–(8) on pages 4, 5, 11, 13, 14, no false pages.
  LightOnOCR-3 1b converted the five pages in about 60 s with all eight
  formulas as LaTeX (it dropped one equation's "(4)" label).

The same run printed httpcore "generator didn't stop after athrow()"
tracebacks at exit with reasoning on. Cause: openai 3.3's
`AsyncStream.__stream__` breaks at `[DONE]` and closes the response but
never closes its `_iter_events()` iterator; finalizing it trips httpcore2.
`OpenAICompatProvider.complete` now closes the SDK stream in `finally` and
installs a loop exception handler that drops only that report (RuntimeError
with that text from an httpcore async generator), chaining to the previous
handler for everything else.

**Verified 2026-11-23, before 1.1.2.** PDF reading (long PDFs in parts,
scanned pages, image-only equations) tested on many real papers with a
local model, and it works well. The stalls and garbled tool calls seen on
`Splash-Flash` (§14) no longer appear. The GUI smoke checklist, including
Stop, passed on macOS. Still open in `TODO.md`: the same PDF test on a
machine with only a cloud model, and the smoke checklist on Windows.

## 16. Loop nudges, and the PDF follow-ups closed (2026-11-26, 1.1.3)

**Agent going in circles.** Multi-hour runs with a local model (Qwen via
Splash) got good results in the end but looped on the way: near-identical
scripts rewritten, the same calls rerun; the model once said itself "I
have been iterating on scripts too much, let me consolidate". The stall
nudges only catch a turn that stops too early. `core/loop_detection.py`
(`ProgressMonitor`) watches one turn's tool calls for three signs, each on
evidence only: the same call with the same result (durations, timestamps
and hex ids masked, so an edited script whose output changed is progress),
the same error signature from one tool (last line, numbers masked), and
new script files at least 70% similar by lines to one already written in
the turn. A sign fires at each multiple of `loop_nudge_threshold`
(default 3); `AgentLoop` sends at most `MAX_LOOP_NUDGES` (3) per turn,
through the existing `_nudge`/`TurnNudged` path with reason `"loop"`,
after the round's results so every call stays paired. The nudge asks for
one or two sentences on what is established and what changes, then the
next call; a text-only reply to it is caught by the stall check.

The third proposal, a status checkpoint every N tool calls, was not built;
the reasoning is in `PLAN.md` §2.3. Its useful part is in the nudge text.

**PDF follow-ups from §15.** The chat-model route was checked with a cloud
model on Windows and figure crops looked right, so both items closed; the
per-profile prompt override stays unbuilt until a model needs it.
Settings → Documents gained **Test on a page…** (`ui/qt/page_test_dialog.py`,
`documents/ocr/standalone.py`, which `aida documents convert` now shares):
the OCR settings on screen, saved or not, one page converted without the
cache on a worker thread, the rendered page shown beside the Markdown.
`page_figures` runs the chat's own figure extraction for that page and
pairs it with the placeholders by `apply_page_captions`' rule (counts must
match); paired images are served to the preview under the placeholder
names (`_PreviewBrowser.loadResource`), and a Figures tab lists them all.

## 17. GUI usability pass, steps 1–3 (2026-12-22 → 2026-12-23, 1.1.4)

More people, and more non-expert people, now use the GUI. An evaluation of
the main window and the configuration dialogs found three root causes
behind most of the friction:

1. **Dialog fields did not stretch on macOS.** `QFormLayout`'s default
   field growth policy depends on the style, and the macOS style's is
   `FieldsStayAtSizeHint`. Fusion, which the offscreen tests use, already
   grows fields, so the tests never saw it. Every form is now built through
   `ui/qt/forms.form_layout()`, which lets fields grow.
2. **The right-hand column grew by accretion.** "Folders" also held the
   command allowlist, the interpreter and the sidecar name. It mixed
   full-width and half-width buttons, and every row had a large Remove
   button.
3. **Background work gave no feedback.** Ticking an MCP server registered
   it, the panel refreshed from the *running* set, and the box snapped back
   to unchecked for up to 30 s, so the start looked refused.

**Decisions (2026-12-22).** "Always Allow…" adds to the *workspace*
allowlist only. Adding to the global list is not offered. There is no
saved-format change: a workspace keeps exactly one read/write target
folder, because the guard, the system prompt, the sidecar and the
saved-scripts defaults all assume one. Instead the Folders section got a
small Add button, drop from Finder or Explorer, and folders used by other
workspaces. The one new `config.yaml` field, `AppConfig.dialog_sizes`,
defaults to empty and older versions ignore it.

**Step 1, quick wins.** Case-insensitive name sorting. Allowed commands
and the interpreter edited in the panel apply live
(`ChatSession.update_coding_settings`). `McpManager` runs one launch per
server: a second start waits for the first, and a stop during a start
waits, then stops. A starting server shows ticked and greyed with a
seconds counter, and a failed one shows in red.

**Step 2, column buttons and folder lists.** `ColumnSplitter` puts ◀/▶
buttons on the side handles, calling the same `_toggle_column` as the View
menu. `PathListEdit` replaces the one-path-per-line text boxes for
workspace sources, knowledge-base sources and the global allowed folders.
Dialogs remember their size (`window_state.remember_dialog_size`).

**Step 3, session column.** It now has compact Folders (`FolderDisplay`,
middle-elided paths), a new `SecurityPanel` (safety mode, scripting,
interpreter, allowed commands, all live through
`update_coding_settings(scripting_enabled=...)` and
`ChatSession.update_safety_mode`) and a `KnowledgePanel` with Update and
Rebuild. Collapsed sections show a one-line summary, and
`McpManager.start_all(on_progress=...)` names the server startup is waiting
for. "Always Allow…" proposes a pattern with `suggest_pattern()`. For
shells, interpreters, launchers and programs that delete, it proposes the
exact command, and widening the pattern asks first.

**Review fixes and changes to the safety model.**
- *Several windows.* Each window keeps its own copy of the active
  workspace, and every panel writes only its own fields over what
  `workspaces.yaml` holds now (`update_workspace_config`). Save to
  Workspace three-way merges the Folders and Security fields under the
  config lock (`merge_workspace_fields`). Lists merge both sides' additions
  and removals, and only a setting changed differently in both places is
  asked about. Window bookkeeping writes single `config.yaml` fields
  (`update_app_config`).
- *Confirm mode.* A command on the allowed commands, run inside the
  workspace's folders, now runs without asking in confirm mode too
  (`DESIGN.md` §5). Before, listing it changed nothing. The modes are
  labelled "Ask before changes (confirm)" and "Work without asking
  (relaxed)", and the saved values are unchanged.
- *Knowledge bases.* Each index records its build fingerprint (embedding
  profile, model, chunk size, overlap) in its meta table, so a changed
  fingerprint clears the index before ingest and two models never mix.
  There was no schema change. Builds count files and can be cancelled, and
  there is one build per knowledge base per process. Files under a removed
  source are pruned, while files under an unreachable source or an
  unlistable subfolder are kept.

Step 4, renaming provider profiles and MCP servers with their references
rewritten, is still open (`PLAN.md` §1.7).

## 18. Manual verification closed (2026-12-23)

Five checks that no sandbox can perform, owed since 1.0, were done by hand
and confirmed on 2026-12-23. They were the acceptance evidence for work
already believed complete; none needed a code change.

- **Clean-machine install from PyPI on macOS, Windows and Linux.**
  `pip install "aida-workbench[gui,docs,science]"` gives a working
  `aida-gui`, and a bare `pip install aida-workbench` resolves to the
  current release rather than the abandoned `0.0.1` snapshot.
- **pyIrena coexistence on a real beamline machine**, Windows and macOS,
  under conda. Before this it was verified only in a clean Linux venv
  (both install orders, §4); conda's resolver and Windows path handling
  were the cases that mattered. See `docs/guides/pyirena.md`.
- **`bait_mcp` connects and lists its tools from AIDA**, with no
  instrument attached. UC5 (beamline status through an AIEvaluator script
  plus `bait_mcp`) is still open in `TODO.md`.
- **Retrieval quality on a real corpus**: USAXS instructions, a pyIrena
  docs folder and an Obsidian vault. Speed was settled earlier (about
  0.03 s per query at 11,800 chunks). UC1 in full (local *and* Argo
  embeddings, the ten canned USAXS questions) is still open.
- **Manual smoke checklist on Windows**: Stop interrupts a long generation
  cleanly and the app stays usable, and the flagship pyIrena demo runs.
  The macOS run was done on 2026-11-23.

## 19. Pinned and archived conversations (2026-12-25)

Asked for from daily use: a conversation that is returned to over two or
three weeks (planning user visits) sank down the date-grouped list, and
the only way back was search. User labels already covered the "whose /
which project" axis, so this adds the missing "how much do I care about
it right now" axis, as two hand-set states rather than tags or folders.

- **Storage.** Migration 9 adds `conversations.pinned_at` and
  `archived_at`, NULL meaning "not set". A timestamp rather than a flag
  costs nothing and leaves room to sort pins by when they were set. The
  two are exclusive, enforced in `ConversationStore.set_pinned` /
  `set_archived` (each clears the other). Neither touches `updated_at`,
  the same rule as Move to User: a state change is not activity. Older
  AIDA versions open the upgraded database with a warning and ignore the
  columns (`migrate.apply_migrations`).
- **Cleanup.** `list_conversations_older_than` skips both states. That
  was the real risk: a pinned chat left alone for a month was exactly
  what "Clean Up… older than 30 days" would have deleted. Explicit
  delete still works and its confirmation says the chat is pinned or
  archived.
- **Sidebar.** The existing walk that emits a header whenever the group
  changes now runs over two sections: Pinned, then the date groups.
  Archived rows are listed only when "Show archived (N)" is ticked or a
  search is typed, so a finished chat is out of the way but never
  unreachable, and then in their own date group, dimmed, with
  "Archived" leading the subtitle. A first version put them in an
  Archived group at the bottom; in use, archiving with the box ticked
  then sent the chat to the end of a long history, below the oldest
  month, where it read as "moved and re-dated". Listing them in place
  means archiving changes a row's look, never its position. The
  context-menu wording follows the selection:
  the undo form ("Unpin", "Unarchive") only when every selected chat is
  already in that state.
- **Open-conversation mark.** A bar at the row's left edge, painted by
  the existing delegate from an item role and updated in place from
  `_update_conversation_header` (called after every turn), so no list
  rebuild per turn. A new chat was previously listed only after the
  model titled it; the window now refreshes the list after a turn when
  the open chat is not listed yet, which also covers auto-titling off.

Considered and left out: auto-unarchiving on new activity (implicit, and
the open mark and the dimmed Archived row already show the state); "open this chat
in a new window" (two windows appending to one conversation would collide
on `messages.seq` and needs a guard first).

## 20. TODO batch: untrusted text, tool confirmations, MCP groups, rebuilds (2027-01-01)

- **Outside text shown as written.** Qt's `AutoText` renders a string as
  HTML when its first line holds a known tag. Every static `QMessageBox`
  call that interpolates anything now passes its text through
  `plain_text_html` (wrapped by script, 69 calls; byte offsets, since the
  AST's column offsets count UTF-8 bytes), and
  `tests/test_contract_untrusted_text.py` keeps it so. Tooltips carrying
  outside text are wrapped the same way; tooltips of AIDA's own text are
  not, to keep the code honest about what is untrusted. Labels holding
  titles, paths and file names are `PlainText`.
- **Markdown without HTML.** The transcript, the Test on a Page preview
  and the skill preview use `MarkdownNoHTML`, which in Qt shows a tag as
  literal text (checked: it is not removed, despite the Qt docs'
  "discarded"). `<sup>`/`<sub>` show as tags; accepted.
- **L4.** `ConfirmationRequest.arguments` (excluded from hash and
  equality: values can be unhashable) carries an MCP call's arguments to
  `ToolCallConfirmDialog`; the terminal keeps the one-line `detail`.
- **Workspace MCP group from the MCP dialog.** Groups… → Use in
  Workspace…, one field through `update_workspace_config`. Found on the
  way: renaming a group leaves workspaces and workflows on the old name;
  left for step 4 with the other reference-rewriting renames.
- **Docs banners.** One versionless status statement on `docs/index.md`;
  the page title already carries the release.
- **L2, building beside.** Only an index whose settings changed needs a
  new one: with unchanged settings a Rebuild replaces chunks file by file
  and a failure leaves a usable index. The new index is built in
  `<index>.building` and copied over the old one with SQLite's backup API
  in one step, not renamed: the caller and any open chat hold the file
  open, which a rename cannot survive on Windows, and backup makes open
  connections see the new index without reopening. "Complete" means every
  source folder was found and listed and every read file embedded; an
  unreadable file is still only skipped. The R4 pre-check is gone, since
  the first failed embedding now aborts with the old index intact. The
  new index continues the old one's chunk ids, because a chat's
  `VectorCache` reloads on `(row count, highest id)` and a same-size
  rebuild numbered from 1 would have kept the old vectors.

## 21. One owner for the configuration files (L1, 2027-01-01)

Before: each window held a private `Settings`; dialogs re-read a file on
opening and refused to save when its modification time had changed; the
session column wrote single fields; notes, quick tasks and skills were
written whole, so the last save won (R1, R7, R11). Nothing told a window
that another had saved.

`aida.config.store.ConfigStore` now does every read and write of the six
files for a window:

- **Baseline = the file as last read or written**, kept per file with a
  signature (`mtime_ns`, size; the size catches two writes in one tick).
  What the in-memory copy holds beyond the baseline is this side's
  unsaved edit. That distinction is what everything else rests on; an
  earlier version took the baseline from memory, and in-memory-only
  values were then taken for unchanged and overwritten by the file.
- **`save(key)` is a three-way merge** (`merge3`) of baseline, this copy
  and the file now, under the file's lock: dataclasses field by field,
  mappings key by key with a `MISSING` marker (which must survive
  `deepcopy`, or removed entries come back), lists by additions and
  removals. Only a leaf changed differently on both sides is a conflict;
  the GUI asks Keep Mine / Keep the Other Window's / Cancel, and Cancel
  reverts the copy to the file. A refused save changes nothing in
  memory, so the edit asked about is still there.
- **`update_workspace` / `update_app` / `delete_workspace`** are the
  field-level writes, reimplemented inside the store so the "changed
  elsewhere?" check happens under the same lock as the write. What an
  update just wrote is taken from the file (`adopt`), even where the copy
  differed.
- **`reload_changed()`** takes in files changed elsewhere, merging this
  side's unsaved edits, and keeps `WINDOW_STATE_FIELDS` (geometry, last
  workspace and profile, active user, collapsed sections, splitter) from
  this window. Every operation that took in others' changes reports them
  through `on_external_change`.
- **Finding the store**: a `Settings` object carries the store that owns
  it (`store_for`), so dialogs opened from a window, from onboarding or
  from another dialog all use the window's store without a new
  constructor argument. A weak registry was tried first; the private
  store of a dialog was then collected between calls and the next one
  captured the dialog's in-place edit as its baseline.

In the window: a 2-second poll (a stat of six files, paused while a modal
dialog is open, stopped on close) feeds the same redraws the editors
already use (`_reload_workspace_after_editor`, the profile selector, the
MCP and knowledge panels, and `_apply_app_settings_to_session`, now
shared with Settings → OK). Quick tasks and skills merge with
`merge_list_edits`, which now returns a side's list unchanged, order
included, when only that side changed it. Notes cannot be merged as text:
a pending notes edit is saved before changes are taken in, against the
notes this window loaded, so a concurrent edit is asked about; the notes
box is only rewritten when its text differs, so typing is not disturbed
by unrelated fields. Dialogs lost `reload_for_editing` and their mtime
bookkeeping; the workflow editor keeps `save_or_warn_conflict`, since
each workflow is a separate file outside the six. The CLI still loads and
saves directly: its load-to-save window is a single command.

Not done here: splitting `config/settings.py` (TODO §2).

## 22. First pieces out of `main_window.py` (L7, 2027-01-01)

Two parts of the window that hold logic rather than widgets moved into
Qt-free classes in `aida.ui`, the package's place for models the GUI
drives (the layering contract forbids Qt outside `aida.ui.qt`; these
import none):

- **`WorkspaceDraft`** (`ui/workspace_draft.py`): the active workspace's
  `draft` and `baseline`, and every merge and save of it — one panel's
  fields, Save to Workspace with its conflict question, taking in a save
  made elsewhere, Always Allow…, and the notes, quick-task and skill
  merges. Questions are callbacks, so the window decides how to ask.
  `SessionUpdates.between` names which parts of the running chat a change
  reaches. The window's `_current_workspace_config`/`_workspace_baseline`
  became `workspace_draft.draft`/`.baseline`; `_write_workspace` is the
  one place write failures reach the status bar.
- **`ConversationLibrary`** (`ui/conversation_library.py`): the sidebar's
  database actions (listing with the merged user names, search, rename
  with the manual-title lock, pin, archive, move to user, delete, delete
  if empty, clean up).

The window went from 4,200 to 4,010 lines; the point was less the count
than that this logic now has tests without a window
(`tests/test_workspace_draft.py`, `tests/test_conversation_library.py`).
The GUI suite passed unchanged after the move, which was the check that
behaviour did not shift.

## 23. Renames that rewrite every reference (GUI usability pass, step 4, 2027-01-01)

`aida.core.renames` (in core, since it needs both `aida.config` and the
MCP tool-name prefix from `aida.mcp.manager`) renames a provider profile,
an MCP server or an MCP group, and finds what names one for Remove.

The reference map, worked out from the config classes rather than from
PLAN.md's sketch (whose "skill bindings" turned out to hold skill names,
not server names):

- profile: workspace and workflow `profile`, `ocr_profile`, and
  `last_profile_name` (checked in the file as well as in memory: another
  window may have saved it);
- server: pre-approved tools in workflows and schedules and the keys of
  `tool_result_char_caps`, all by `tool_name_prefix`; nothing to rewrite
  when the old and new names sanitize to the same prefix;
- group: the servers' `groups`, workspace and workflow `mcp_group`; a rename
  onto an existing group merges, `none` is refused.

Each file is written through the `ConfigStore` with `prefer="mine"`, the
definition first, then the references; workflows with `save_workflow`. A
file that cannot be written goes into `RenameResult.failed`, and the rest
still happens, so the GUI and CLI can say what still uses the old name.
Conversations keep their recorded names (history). Embedding profiles are
deliberately not renamable: the index's recorded profile feeds the L2
settings check, and a rename would rebuild every index using it.

In the GUI: Rename… in Providers and in MCP Servers, Groups… → Rename…
through the same function, and Remove… listing references
(`server_references` includes workspaces whose group only this server is
in). A running server is unregistered, registered under the new name and
started again; the running chat follows a renamed profile
(`ProfilesDialog.renamed_profiles`, chains collapsed). The CLI's
`aida mcp group rename` uses the same function and `aida mcp server
rename` is new.

Found on the way: after `update_app` wrote a window-state field
(`last_profile_name`), the store's window-state override put back this
window's old value in memory. The override now runs before the
just-written fields are adopted.

Second round (same day): attachment preparation moved to
`ui/attachments.py` (Qt-free, `prepare_message` returns a NamedTuple so the
send path's four-value unpacking is kept and tested without a stub); the
menu bar to `ui/qt/main_window_menus.py` (`build_menu_bar(window)`, the
column constants imported inside the function because `main_window`
imports the module); the confirmation dialog to
`ui/qt/confirmation_dialog.py` (`ask_confirmation` takes the workspace name
and an `always_allow` callback; `MainWindow._ask_confirmation` stays as the
seam tests patch); export/import to `ui/qt/main_window_transfer.py`. Import
Setup now takes in the rewritten files through `ConfigStore.reload_changed`
instead of swapping `Settings` attributes by hand, so the window keeps its
own state (active user, geometry) and the usual redraws run. The window is
at 3,392 lines.

## 24. Stop and MCP calls (2027-01-01)

Checked first: the MCP SDK (1.30) does not send a cancellation to the
server when the client stops waiting, and drops the late reply. So
abandoning a call never stops an instrument; the risks are an unknown
outcome, a next command sent to a busy instrument, and Stop looking like
an emergency stop. Hence:

- `NativeTool.stop_policy`: `wait`, `end` (scripts, as L3) or `detach`.
  `McpManager` gives MCP tools `detach`, except `confirm_tools` and every
  tool of a server with `wait_on_stop` (new config field, default false;
  set by the EPICS staff and Matilda setups), which get `wait`.
- `AgentLoop._run_stoppable` waits on the call and a stop event; `end`
  cancels and awaits the task (a result that beat the cancel is kept),
  `detach` leaves the task running and hands it to `on_detached`, and the
  call is answered with `DETACHED_TOOL_RESULT` so the model knows it may
  still be running. Quitting cancels either.
- The bridge tracks detached tasks (cancelled on shutdown) and signals
  start and outcome; the window shows "Finishing after Stop" in the MCP
  panel and the outcome in the status bar; the server's Log tab records
  the call as `McpServer.call_tool` finishes it.

Found on the way: the Tools tab's permission save rebuilt the server from
a field list that left out `timeout_seconds`; it now uses
`dataclasses.replace`.
