# AIDA — design reference

The enduring design of AIDA: what it is for, the decisions behind it, the
architecture and its hard rules, the configuration model, the safety model,
the testing philosophy, the dependency policy, and how it is distributed.

This was sections 1–9 of `PLAN.md` up to the 0.1.0b1 beta. It moved here
when `PLAN.md` was cut down to open work only: none of it is a to-do list,
all of it is still true, and it is the document to read (with the
per-phase files in this folder) to understand *why* the code is shaped the
way it is. Changes to a decision recorded here still get a dated note
appended to §2, as they always did.

- Repo: `https://github.com/jilavsky/Aida`
- Import package `aida`; PyPI distribution `aida-workbench`; console
  scripts `aida` / `aida-gui`
- License MIT; Python >= 3.11; PySide6 desktop GUI

---

## 1. Objective

AIDA gives pyIrena and USAXS-instrument users a **simple, reliable GUI for using AI
agents in scientific work**: conversation with local or cloud LLMs, correct use of
domain MCP servers (pyIrena, bait_mcp, ...), correct display of rich tool results
(especially PNG plots), reading and producing documents, and controlled access to
the user's data folders.

It is deliberately **not** a general-purpose AI platform. Existing tools
(AnythingLLM, Witsy, Msty, Unsloth Desktop, ...) carry far more functionality than
needed and still fail at the details that matter here — above all, handling MCP
image results and working smoothly with our own MCP servers. AIDA implements a
smaller feature set and implements it well, under our control.

The one-sentence interaction model:

> Here is my workspace — these folders, these tools, this model. Help me do the
> work, show me what you produce, and save useful outputs back into my folders.

### Driving use cases (from simple to complex)

These are the acceptance scenarios the phases build toward. Each phase file names
which of these it advances.

- **UC1 — Ask with knowledge.** Talk to the agent; answers draw on selected skills
  files and (later) RAG over documentation. BeamlineAdvisor-style Q&A.
- **UC2 — Work on documents.** Give the agent one or more documents (PDF, MD,
  DOCX...), ask questions, request edits or a new derived document written to the
  user's target folder. Later: drag & drop onto the GUI.
- **UC3 — MCP analysis with rich output.** Enable pyIrena MCP (+ its skills), ask
  e.g. *"Find which data in folder X have Rg between 20 and 50 Å and plot them"* —
  the plot displays inline and/or lands in an output document with figures.
- **UC4 — Filtered analysis pipelines.** Use pyIrena MCP to find samples matching
  conditions, then graph or run further analysis on the matches.
- **UC5 — Instrument check/operate.** Run AIEvaluator scripts to check beamline
  status, drive the instrument through bait_mcp, read results back through
  pyIrena MCP.
- **UC6 — Generated reports on demand or on schedule.** Agent produces a report via
  MCP; optionally run by a simple scheduler or an external trigger. (Future.)

---

## 2. Decisions, and changes from the prior proposal

The prior proposal's core ideas are **kept**: GUI-independent agent core, typed MCP
results (never flatten images to text), event-based core↔GUI boundary, MCP as the
extension mechanism, native workspace file tools, SQLite persistence, diagnostics
as a feature, standard-style `mcp.json`.

Deliberate changes and additions:

| # | Topic | Prior proposal | This plan |
|---|-------|----------------|-----------|
| 1 | Providers | Local-first; Unsloth Desktop + Muse-Glimmer as the initial and near-exclusive target | **Multi-provider from day one.** OpenAI-compatible endpoints (Ollama, LM Studio, Unsloth Desktop, OpenAI) via the `openai` SDK **and** Anthropic via the `anthropic` SDK, including custom `base_url` (ANL Argo proxy — the exact pattern BeamlineAdvisor already uses). Named provider profiles, quick switching from GUI. No Unsloth-specific assumptions anywhere. |
| 2 | GUI | PySide6 recommended, NiceGUI optional prototype | **PySide6 from the start; no web prototype.** Phases before the GUI are headless (CLI harness). NiceGUI/web demoted to a possible future alternative frontend riding on the same event API. |
| 3 | RAG | Deferred until direct file access proves insufficient | **Mid-priority phase (Phase 8).** UC1 is served earlier by skills files loaded directly into context (BeamlineAdvisor's "direct context" strategy); RAG arrives as its own phase for larger corpora, with local *or* cloud embedding providers configured like LLM providers. |
| 4 | Workspaces | Single workspace root per conversation | **Named workspaces** — a workspace bundles provider profile, source folder(s), target folder, MCP group, skills, and system prompt. Users pick "use pyIrena" or "perform reviews" and get the whole environment. |
| 5 | MCP | Flat server list | **MCP groups** (named sets of servers, switchable together — pyIrena's large tool list overloads small local models when not needed) and **skills linked to MCP servers**: enabling a server auto-includes its associated skills files in context. |
| 6 | Safety | Confirm every destructive action | **Allowed-folders model with relaxed mode.** Folders are declared allowed; within them the agent may read/write/modify without per-action approval (folders are backed up — user's explicit choice). Clear warning at setup, confirmations reserved for actions *outside* allowed folders, non-allowlisted shell commands, and sending data out. |
| 7 | Outputs | Generic file artifacts | **Markdown-in-Obsidian-structure is the default output format**: MD files with images attached by link, stored in a user-nameable sidecar folder. Target folder is user-defined and easily changed in the GUI. |
| 8 | CLI | "CLI possible" someday | **CLI is first-class and comes before the GUI** (it is how phases 2–4 are tested), and later grows `aida run` for scripted/pipeline use and named stored workflows. |
| 9 | Coding | Not covered | **Small-scale coding support** (BeamlineAdvisor parity): template-based generation of instrument functions, code editor widget, saving scripts, executing Python (AIEvaluator) with subprocess + timeout. Large programming stays in VS Code. |
| 10 | Persistence location | `~/.local-scientific-agent/` | **`~/.aida/`** for app state/config/DB; human-readable conversation records under `~/Documents/Aida/` (configurable); conversation browsing + cleanup built in. |
| 11 | Name | "scientific-agent" placeholder | **AIDA — AI Data Assistant**; repo `jilavsky/Aida`, package `aida`. |
| 12 | Agent engine | Own loop (implied) | **Confirmed: own thin loop, no agent framework.** The `openai` + `anthropic` SDKs are the only LLM dependencies. Frameworks (LangChain, pydantic-ai...) would reintroduce exactly the opaque-abstraction problem AIDA exists to escape. |

Deferred/parked (see `planning/completed/phase_future.md`): voice STT/TTS, per-user beamline
credentials, external-trigger report generation, remote (HTTP) MCP servers,
alternative web frontend.

### Changelog

- **2027-01-01** — **An allowed command's path arguments must stay inside
  the allowed folders** (§5). The allowlist used to be checked against the
  working folder only, so `cat *` allowed `cat ~/.ssh/config` unasked. Now
  every argument a pattern's `*` accepted is resolved against the working
  folder, and one outside the allowed folders is an always-confirm case,
  asked each time and never remembered for the chat. Words a pattern spells
  out remain the user's consent.
- **2026-12-23** — **An allowed command runs without asking in confirm mode
  too** (§5). A command inside the allowed folders that matches the
  command allowlist used to ask in `confirm` mode like any write, so
  adding it to the allowlist, or clicking **Always Allow…** on its
  confirmation, changed nothing there. Listing a command is explicit
  consent for that command, independent of how cautious the workspace is
  about file changes; `confirm` mode keeps asking for writes, deletes and
  script runs. The always-confirm cases are unchanged: a command outside
  the allowed folders, or one matching no pattern, asks in every mode.
- **2026-11-11** — Three decisions from the November 2026 code review.
  (1) **Remote MCP servers are trusted like local ones once configured**
  (§5). Adding a `type: http` server to `mcp.json` is the user's consent
  to send it tool arguments, exactly as adding a local server is consent
  to run it; per-tool confirmation stays available through
  `confirm_tools`. The "always confirmed: sends local content to a
  network destination" rule is about destinations the *agent* picks
  (`fetch_url`), not ones the user configured. (2) **Vector search** keeps
  plain SQLite (§8), with vectors cached and normalised per chat and NumPy
  used when present (2.4 s → 0.03 s per query at 11,800 chunks). (3) A
  **`science` extra** (numpy, matplotlib, h5py) for the scripts the agent
  runs; AIDA itself does not import them (§8). Also recorded: one
  `~/.aida` is only ever used by one installed AIDA version at a time, so
  schema migrations need to be safe across processes but not across
  versions; a database newer than the code is opened with a logged warning.

- **2026-10-16** — §3's repository-structure listing refreshed. It had
  drifted: it named `core/conversation.py` and `core/permissions.py`
  (neither exists — the agent loop lives in `session.py`, permissions in
  `confirmation.py` and `workspace/safety.py`), `persistence/database.py`
  (it is `db.py`), four `ui/qt` modules under names they never shipped
  with, and a `rag` extra that was never declared, while omitting the
  whole `portability/` package. No decision changed; the map was simply
  stale, and a stale map in the document `CONTRIBUTING.md` points
  newcomers at costs more than it saves. Also: `planning/` now holds
  `DESIGN.md`, `COMPLETED.md` and the still-live proposals, with the
  per-phase checklists and delivered design notes archived under
  `planning/completed/`, and `TODO.md` at the repo root is the working
  list of what is open.

- **2026-08-18** — Row 11 (Name): the bare PyPI name `aida` returned
  `403 ... isn't allowed to upload to project 'aida'` on the first real upload
  attempt — PyPI's automated typosquat/name-confusion protection (not an
  auth/config problem, and not a genuine prior claim: `pypi.org/project/aida/`
  still 404s). Per the fallback this document already flagged in Phase 1,
  switched the **PyPI distribution name only** to `aida-workbench`. The import
  package name (`aida`), repo (`jilavsky/aida`), and console scripts (`aida`,
  `aida-gui`) are all unchanged — end users run `pip install aida-workbench[gui]`
  and everything else works exactly as documented elsewhere in this plan.

---

## 3. Architecture

Unchanged in spirit from the prior proposal; extended with providers, workspaces,
skills, and groups.

```text
        ┌────────────────────────────────────────────┐
        │                 Frontends                  │
        │  PySide6 desktop app   │   CLI (aida ...)  │
        │  (thin, replaceable)   │   (scriptable)    │
        └──────────────┬─────────────────┬───────────┘
                       │   event stream  │
                       │   + commands    │
        ┌──────────────▼─────────────────▼───────────┐
        │                Agent Core                  │
        │  conversation · agent loop · context mgmt  │
        │  permissions · events · workflow runner    │
        └───┬──────────┬──────────┬──────────┬───────┘
            │          │          │          │
   ┌────────▼───┐ ┌────▼─────┐ ┌──▼───────┐ ┌▼──────────────┐
   │ Providers  │ │ MCP      │ │ Workspace│ │ Knowledge     │
   │ LLM:       │ │ Manager  │ │ files    │ │ skills files  │
   │  openai-   │ │ stdio    │ │ search   │ │ RAG (Phase 8) │
   │  compat +  │ │ groups   │ │ allowed  │ │ embeddings    │
   │  anthropic │ │ skills   │ │ folders  │ │ providers     │
   │ Embeddings │ │ linkage  │ │ documents│ └───────────────┘
   └────────────┘ └──────────┘ └──────────┘
            │          │
            ▼          ▼
     Ollama / LM     pyirena-mcp · bait_mcp · future MCPs
     Studio / Unsloth│(each optionally shipping skills files)
     OpenAI / Claude │
     ANL Argo proxy  │
                     ▼
        ┌────────────────────────────┐
        │ Persistence (~/.aida)      │
        │ SQLite · artifacts · logs  │
        │ Records (~/Documents/Aida) │
        └────────────────────────────┘
```

Hard rules (enforced by tests, mirroring pyIrena's layering invariants):

1. `aida.core`, `aida.providers`, `aida.mcp`, `aida.workspace`, `aida.knowledge`,
   `aida.persistence` **never import Qt**. `aida.ui` depends on core; core never
   depends on ui. Verified by a grep-style contract test.
2. All Qt imports in `aida.ui.qt` go through a single `_qt.py` shim (pyIrena
   pattern), enabling PySide6/PyQt6 normalization and a contract test.
3. **Typed results throughout.** MCP `ImageContent` becomes `ImageArtifact(bytes,
   mime_type)` immediately; files become `FileArtifact`; JSON stays structured.
   The GUI never guesses whether a long string is an image.
4. Core↔frontend communication is an **event stream** (`TextDelta`,
   `ToolCallStarted`, `ImageArtifactCreated`, `AgentError`, ...). Any frontend —
   Qt, CLI, future web — subscribes to the same events.
5. The agent loop has a configurable max-iterations guard and a user Stop.
6. `aida.api`-style surfaces return JSON-serializable data only.

### Agent loop

```text
user message → build context (system prompt + skills + retrieved docs
             + conversation) → provider.complete(messages, tools)
             → stream text deltas to UI
             → on tool call: resolve (native workspace tool | MCP tool)
                → permission check → execute → typed artifact
                → artifact to UI + artifact store; result back to LLM
             → repeat until final text or iteration cap
```

### Repository structure

Refreshed 2026-10-16 against the tree as it actually is (see §2's changelog
entry for that date — the previous listing had drifted far enough to
mislead). Only the modules worth naming are listed.

```text
Aida/
├── PLAN.md                      # open work, and §2's "considered, not committed"
├── TODO.md                      # the working list: 1.0 readiness and what is left
├── CHANGELOG.md                 # what shipped in which release
├── planning/                    # DESIGN.md (this file), COMPLETED.md, live proposals
│   └── completed/               # the ten phase checklists and delivered design notes
├── pyproject.toml               # distribution `aida-workbench`, extras: gui, docs, ocr, dev
├── environment.yml              # conda env (aida)
├── src/aida/
│   ├── core/                    # agent.py, session.py, context.py, events.py,
│   │                            # tools.py, confirmation.py, cost.py, titling.py,
│   │                            # workflows.py, scheduling.py, scheduler_runtime.py,
│   │                            # headless.py, proc_lock.py
│   ├── providers/               # base.py, openai_compat.py, anthropic_.py, vision.py,
│   │                            # embeddings_base.py, openai_compat_embeddings.py,
│   │                            # profiles.py, mock*.py
│   ├── mcp/                     # manager.py, server.py, groups.py, results.py,
│   │                            # config_io.py, tool_grouping.py, argument_coercion.py,
│   │                            # env_discovery.py, {pyirena,aievaluator,epics_mcp}_setup.py
│   ├── workspace/               # workspaces.py, files.py, safety.py, web.py,
│   │                            # command_allowlist.py
│   ├── documents/               # readers.py, figures.py, figure_tools.py,
│   │                            # attachments.py, tools.py,
│   │                            # writers/ (md_obsidian.py, docx_writer.py),
│   │                            # ocr/ (mistral.py — optional)
│   ├── knowledge/rag/           # ingest.py, chunking.py, index.py, retrieval.py
│   ├── artifacts/               # base.py, store.py, policy.py
│   ├── persistence/             # db.py, store.py, recorder.py, records.py, cleanup.py
│   ├── portability/             # bundle.py, closure.py, contents.py, paths_map.py,
│   │                            # path_issues.py, report.py
│   ├── config/                  # settings.py, secrets.py, paths.py, users.py,
│   │                            # logging_setup.py
│   ├── coding/                  # templates.py, runner.py (subprocess + timeout), tools.py
│   ├── cli/                     # __main__.py, chat.py, run.py, doctor.py, and one
│   │                            # module per subcommand (mcp_cmds, kb_cmds, ...)
│   └── ui/qt/                   # _qt.py (the only place PySide6 is imported),
│                                # app.py, main_window.py, bridge.py, chat_panel.py,
│                                # selectors.py, the *_dialog.py / *_panel.py widgets
├── skills/                      # example/starter skills, also packaged into the wheel
├── examples/                    # scripted usage of the core (no GUI)
└── tests/                       # incl. contract tests for layering + _qt + events
```

---

## 4. Providers and configuration

### LLM providers

Two provider classes cover everything currently needed:

- `OpenAICompatProvider` (`openai` SDK, custom `base_url`): Ollama, LM Studio,
  Unsloth Desktop, llama.cpp server, OpenAI itself, other compatible services.
- `AnthropicProvider` (`anthropic` SDK, custom `base_url`): Claude direct **and**
  Claude via ANL Argo proxy (`base_url=https://apps.inside.anl.gov/argoapi/`,
  api_key = ANL username — as in BeamlineAdvisor).

Both implement one interface: `complete(messages, tools, settings) → event stream`,
including native tool-calling translation for each API dialect. Embedding
providers follow the same pattern (`OpenAICompatEmbeddings`,
local/Ollama embeddings, Argo cloud embeddings) but are not needed until Phase 8.

### Provider profiles

Users configure **multiple named profiles** and switch between them routinely, from
the GUI (toolbar dropdown) or CLI (`--profile`). A profile = provider type, base
URL, model name, secret reference, sampling defaults, capability notes (e.g.
"small local model — prefer lean MCP groups").

### Configuration layout — on device, never in the repo

```text
~/.aida/
├── config.yaml          # general settings, paths, safety mode, UI prefs
├── providers.yaml       # profiles (NO secrets inline — secret refs only)
├── mcp.json             # standard-style MCP server defs (portable from
│                        #   Claude Desktop etc.) + aida extras per server:
│                        #   skills: [...], groups: [...]
├── workspaces.yaml      # named workspace bundles
├── skills/              # user's skills files (md), per-skill folders
├── workflows/           # stored named workflows (Phase 10)
├── aida.db              # SQLite: conversations, messages, tool calls, artifacts meta
├── artifacts/           # binary artifacts (PNGs etc.) — files, not DB blobs
└── logs/

~/Documents/Aida/        # (configurable) human-readable conversation records,
                         # exported transcripts; safe to browse, safe to delete
```

Secrets (API keys, ANL username) go to the **OS keychain via `keyring`** (already a
pyIrena dependency), with environment-variable override for headless/pipeline use.
`~/.aida` is never inside a repo; nothing secret is ever written to YAML/JSON.

### Workspaces

```yaml
# workspaces.yaml (illustrative)
workspaces:
  use-pyirena:
    profile: argo-claude          # or ollama-qwen, switchable
    source_folders: ["/Volumes/data/USAXS_2026_08"]
    target_folder: "~/Documents/Aida/analysis"
    sidecar_folder_name: "figures"     # Obsidian-style attachments folder
    mcp_group: pyirena-analysis
    skills: [saxs-basics, pyirena-usage]
    system_prompt: prompts/pyirena.md
    safety: relaxed                    # relaxed | confirm
  perform-reviews:
    profile: argo-claude
    source_folders: ["~/Documents/reviews/incoming"]
    target_folder: "~/Documents/reviews/out"
    mcp_group: none
    skills: [review-checklist]
    safety: confirm
```

### MCP groups and skills linkage

- `mcp.json` stays close to the standard ecosystem format so configurations port
  from Claude Desktop / other clients. AIDA-specific keys (`groups`, `skills`) live
  in a parallel section or per-server extension block that other clients ignore.
- A **group** is a named set of servers enabled/disabled together. Rationale:
  pyIrena's tool list is large and needlessly overloads small local models when
  those tools aren't needed.
- Each MCP server may declare associated **skills files**; enabling the server (via
  group or individually) automatically includes those skills in the system context.
  Skills are plain Markdown folders — authorable by hand, shippable next to an MCP.

---

## 5. Safety model

Premise (user decision): working folders are backed up; disaster recovery is
"restore backup". Therefore per-action approval everywhere is wrong for this tool.

- **Allowed folders**: user declares folders where the agent may list, read, write,
  and modify freely. Source folders may be network mounts (appear as local paths —
  no special handling expected; treat slow/missing mounts gracefully).
- **Relaxed mode** (per workspace, default for analysis workspaces): no per-action
  confirmation inside allowed folders. A clear one-time warning explains the deal.
- **Confirm mode**: per-action confirmation for writes/deletes, for cautious users
  or sensitive folders. Allowlisted shell commands run without asking here too
  (2026-12-23; see the command allowlist below).
- **Always confirmed regardless of mode**: any path outside allowed folders, also
  when an allowlisted command names it (2027-01-01); shell
  commands not on the command allowlist; anything that sends local content to a
  network destination other than the configured LLM provider.
  *2026-11-11:* a remote MCP server (`type: http`) the user added to `mcp.json`
  counts as configured, like the LLM provider: its tools run without a prompt
  unless listed in `confirm_tools`. The rule covers destinations the agent
  chooses (`fetch_url`), not ones the user set up.
- **Skills folder** (`~/.aida/skills/`, 2026-11-11): read-only for the agent.
  Reading is free, running a skill's script follows the safety mode, and any
  write or delete there always asks, so the agent cannot rewrite its own
  instructions.
- Command allowlist: a short, user-editable list of safe shell/python invocations
  runnable inside allowed folders (Phase 9). `AppConfig.command_allowlist` (global)
  and `WorkspaceConfig.command_allowlist` (per-workspace) union the same way
  `allowed_folders`/`source_folders` already do. `SafetyGuard.authorize_execute`
  runs a command without asking, in either mode, when the working directory is
  allowed, the command matches the allowlist, and no argument the pattern's `*`
  accepted resolves outside the allowed folders (2027-01-01) — any of these
  failing is an always-confirm case, matching the rule above. *2026-12-23:* this used to
  apply the safety mode to an allowed command, so `confirm` mode asked anyway and
  the allowlist (and **Always Allow…**) did nothing there; listing a command is
  the user's consent for it in both modes. Running a script that already
  lives in an allowed folder (`run_python_script`) is mode-governed like any other
  write/delete instead (`SafetyGuard.authorize_run_script`) — the allowlist is
  specifically for raw shell command strings (`run_command`), not for content the
  workspace's own folders already trust.
- Deletions inside allowed folders prefer a `_trash/` move over true deletion where
  cheap to do.
- **Web search (Phase 9): MCP-server based, not a built-in adapter.** AIDA already
  has full MCP client infrastructure (Phase 3/7, `aida mcp add`) — `web_search` is
  satisfied by pointing a workspace at an existing community search MCP server
  (Brave/Tavily/etc., the user's own choice of vendor/API key), with zero new AIDA
  dependency or secret-handling code. `McpServerConfig.disabled_tools`/
  `confirm_tools` already give per-tool visibility/confirmation, and a workspace's
  `mcp_group` already gives "enable per workspace" — no new config surface needed.
  `fetch_url` (a plain URL fetch, not a search) is a small stdlib-only native tool
  instead, always requiring confirmation (no folder concept applies to a URL).

---

## 6. Documents and outputs

- **Read** (agent input): code/text, MD, PDF, DOCX, XLSX, PPTX, CSV, JSON, images.
  Structured extraction where feasible rather than blind text-flattening. HDF5 is
  *not* read natively — that is pyIrena MCP's job — unless a concrete need appears.
- **Write** (agent output): default is **Markdown in Obsidian structure** — MD file
  in the target folder, images stored in a user-nameable sidecar folder and
  referenced by link. Also: plain MD/TXT, and DOCX where users need Office output.
- Target folder is workspace-level, visible and changeable in the GUI at all times.
- Generated files surface in the conversation as artifacts with Open / Reveal
  actions.

---

## 7. Testing philosophy

Every phase ends with a **demonstrable, testable milestone** — its phase file lists
the acceptance checklist. Standing rules:

- pytest suite from Phase 1; headless (no display) like pyIrena's; contract tests
  guard layering, `_qt` usage, and event/JSON serializability.
- A `MockProvider` (scripted responses + tool calls) makes the agent loop testable
  without any model; a `mock-mcp` fixture server (returns text, image, JSON,
  errors) makes MCP handling testable without pyIrena.
- Real-model smoke tests (Ollama small model; Argo Claude when reachable) are
  manual/optional, documented per phase, never required by CI.
- CI: GitHub Actions — ruff + pytest on 3.11/3.13, macOS + Windows + Linux runners
  once the GUI exists (Qt import smoke test only; no display tests).

---

## 8. Dependency policy

Match pyIrena's discipline: small core, extras for the rest, no additions without
demonstrated need.

| Component | Choice | Notes |
|---|---|---|
| LLM SDKs | `openai`, `anthropic` | both already in pyIrena's gui extra |
| MCP | official `mcp` Python SDK | client side; version-range chosen for coexistence with `pyirena[mcp]` in one env |
| GUI | `PySide6` (extra: `gui`) | via `_qt.py` shim; version pin identical to `pyirena[gui]`'s (below) |
| Persistence | `sqlite3` stdlib | no ORM |
| Config | `PyYAML` + std `json` | |
| Secrets | `keyring` | env-var fallback |
| Markdown render (GUI) | Qt rich text first; add a md lib only if needed | |
| PDF read | `pymupdf` (extra: `docs`) | BeamlineAdvisor precedent |
| DOCX/XLSX/PPTX | `python-docx`, `openpyxl`, `python-pptx` (extra: `docs`) | read + docx write |
| RAG (Phase 8) | **Decided:** plain SQLite (own schema, own file per knowledge base) + pure-Python cosine similarity — no vector DB. *2026-11-11:* vectors cached and normalised per chat; NumPy used if importable, never required. Realistic corpora here (instrument docs, one Obsidian vault) are hundreds to low thousands of chunks; brute-force ranking is tens of milliseconds at that scale, so `sqlite-vec`/ChromaDB add a second persistence engine for no measured benefit. See `planning/completed/phase08_rag.md`. | LlamaIndex only if the minimal path proves insufficient at real corpus sizes |
| Agent scripts | `numpy`, `matplotlib`, `h5py` (extra: `science`) | Not imported by AIDA; installed for `run_python_script` and skill scripts in AIDA's own Python. The conda `environment.yml` includes them. |
| Code editor (Phase 9) | Qt plain-text editor + syntax highlighting; consider `QScintilla` only if needed | |

**The PySide6 pin mirrors pyIrena's, always.** Both packages often go into
one environment, and pip resolving them one after the other sees only the
requirement it was asked for, so a looser pin here could pick a release
pyIrena excludes for a real reason. When pyIrena's `gui` extra changes its
PySide6 pin, change AIDA's `gui` extra the same way. Nothing enforces this;
the reasoning is also next to the pin in `pyproject.toml`.

pyIrena is **not** an import dependency — AIDA talks to it only through
`pyirena-mcp` (stdio subprocess, which may live in its own conda env; the `command`
path in `mcp.json` points at that env's executable, so environments need not be
shared).

---

## 9. Distribution

- Now: git clone + `pip install -e .`, conda `environment.yml`.
- Phase 1: claim a placeholder release (0.0.1) under the distribution name
  `aida-workbench` on PyPI (bare `aida` was auto-blocked — see Section 2
  changelog, 2026-08-18). Import name stays `aida`.
- Phase 10: real PyPI releases (following pyIrena's publish workflow pattern:
  version in `pyproject.toml` authoritative, tag-checked). A conda-forge
  feedstock (AIDA as a conda package, `conda install -c conda-forge
  aida-workbench`) was considered and **not pursued** (2026-12-23): users
  install from PyPI into conda-forge environments without problems.
  Revisit only if a user needs AIDA installable by conda alone.
- Native app bundles (PyInstaller/Briefcase) are a Phase 10 *investigation*, not a
  commitment — `pip install aida-workbench[gui]` + `aida-gui` entry point is
  acceptable for the target audience (they already install pyIrena this way).

---
