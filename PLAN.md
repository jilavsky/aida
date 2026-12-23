# AIDA — open work

**A local scientific agent workbench.** Repo `jilavsky/Aida` · import package
`aida` · PyPI distribution `aida-workbench` · MIT · Python >= 3.11 · PySide6.

**Status: 1.1.3, released 2026-11-26.** All ten phases are implemented,
tested (2,693 tests, three OSes, CI green on all six matrix legs) and in
daily use. This file holds **only what is not done** —
anything ticked here has been moved to `planning/COMPLETED.md`, and
anything shipped is dated in `CHANGELOG.md`. If you find a `[x]` below,
it is a bug in this file.

**Start at [`TODO.md`](TODO.md)** for the working list — the 1.0 readiness
assessment, the fixes from the 2026-10-16 review, and every open item in
one place. This file is where the *reasoning* behind each of them lives,
and it is the only place §2 (considered, not committed) exists.

- The working list, and what 1.0 needs → [`TODO.md`](TODO.md)
- What AIDA is, and every design decision behind it → [`planning/DESIGN.md`](planning/DESIGN.md)
- What has been delivered, with rationale → [`planning/COMPLETED.md`](planning/COMPLETED.md)
- What shipped in which release → [`CHANGELOG.md`](CHANGELOG.md)
- Per-phase checklists, archived → [`planning/completed/`](planning/completed/README.md)
- User-facing setup and configuration → [`docs/`](docs/index.md)

Two companion proposals live under `planning/` rather than in §1, because
they are accepted-in-principle but not yet committed work. Items graduate
from them into §1 as they are taken on:

- [`planning/PLAN_INSTRUMENT_INTEGRATION.md`](planning/PLAN_INSTRUMENT_INTEGRATION.md) —
  BeamlineAdvisor retirement, aievaluator, a safety-limited EPICS MCP, and
  the deployment model for `usaxscontrol`.
- [`planning/AIEVALUATOR_EPICS_MCP_SETUP.md`](planning/AIEVALUATOR_EPICS_MCP_SETUP.md) —
  the concrete wiring checklist for those two MCP servers.

Code comments and docstrings that cite "PLAN.md §N" or "PLAN.md Phase N"
refer to the sections and phase files as they were before this split — the
numbered sections now live in `planning/DESIGN.md`, the phases in
`planning/completed/phase0N_*.md` (moved there 2026-10-16, when the 1.0
review confirmed every phase's implementation side was done). Nothing they
describe has changed.

Two lists follow, and the distinction between them is the point:

- **§1 Planned** — committed work. Each item has a decided shape; the only
  question is when.
- **§2 Considered** — discussed, understood, deliberately *not* committed. An
  item graduates to §1 only when a concrete need appears; keep adding here
  rather than growing §1.

Working agreements (unchanged): a new capability is a new item in this file,
not silent scope growth; a decision that changes something in `DESIGN.md` §2
gets a dated note appended there; error messages say *which* layer failed.

---

## 1. Planned

### 1.1 Post-1.0 feedback loop — the current priority

Nothing here is speculative work; it is what the first releases are for.

- [X] Verify `pip install "aida-workbench[gui,docs,science]"` → working
      `aida-gui` on a clean macOS, Windows, and Linux machine. *Publishing
      is done* — 1.0.1 is on PyPI, released through `publish.yml`; what
      remains is the clean-machine check, including that a bare
      `pip install aida-workbench` resolves correctly instead of silently
      landing on the abandoned `0.0.1` snapshot.
- [X] First outside users installing from PyPI, with issues triaged into this
      file rather than fixed ad hoc.
- [X] Watch for the two things most likely to bite a new user: a provider
      profile that won't connect, and an MCP server that won't start. Both
      have diagnostics; the question is whether they are *findable*.
- [X] Verify the pyIrena coexistence matrix on a real beamline machine
      (Windows and macOS, conda rather than a venv) — it has been verified
      in a clean Linux venv, both install orders, but conda's own resolver
      and Windows path handling are the ones that actually matter here.
      See `docs/guides/pyirena.md`.
- [X] Mirror any future pyIrena PySide6 pin change into AIDA's `gui` extra.
      The two are deliberately kept identical so no pip resolution order can
      break the other package; nothing enforces that automatically.

### 1.2 Phase 10 — the distribution half (`phase10_automation_distribution.md`)

The **automation** half shipped 2026-09-03: `aida run`, stored workflows,
the in-app scheduler with its deferral policy, and `docs/guides/workflows.md`.
Full account in [`planning/COMPLETED.md`](planning/COMPLETED.md) §9. What
remains is distribution, plus one deliberate deferral:

*Closed 2026-10-16: release automation. `.github/workflows/publish.yml`
has existed and run for real since v0.2.0; its tag check was genuinely
missing and is now in place (see the `[1.0.0]` entry in `CHANGELOG.md`).*

- [X] conda: keep `environment.yml` current; evaluate a conda-forge feedstock
      once PyPI releases are routine (record the decision either way).
- [ ] *Deferred, not scheduled:* `aida schedule install/uninstall/status`
      generating native launchd/Task Scheduler/systemd artefacts — only if
      a user actually asks for "logged out, not just closed". `ScheduleEntry.
      trigger` already exists so nothing shipped has to be rewritten for it.

### 1.4 Verification owed (cannot be done from a sandbox)

Every one of these is a *manual* check the phase files left open because no
sandbox can perform it. They are the acceptance evidence for work already
believed complete. Items verified so far — the pyirena-mcp keystone, MCP
group switching, UC2, UC3, and live `ollama-local`/`argo-claude` profiles
— are recorded in `planning/COMPLETED.md`.

*Closed 2026-10-16: CI green on all three OSes — run `38281164466`, all
six matrix legs (ubuntu/macos/windows × 3.11/3.13) plus the `package`
job, and green on the two pushes before it. The phase files that each
left this box open for the same reason are ticked too.*

- [X] bait_mcp connects and lists its tools from AIDA (no instrument needed).
- [ ] **UC5:** check beamline status via an AIEvaluator script plus bait_mcp
      from an AIDA workspace. See `planning/AIEVALUATOR_EPICS_MCP_SETUP.md` for the
      pre-flight commands.
- [ ] **UC1 full:** a documentation folder indexed, answers citing retrieved
      passages, index rebuilt from the GUI; the same knowledge base working
      with local *and* Argo embeddings; the ten canned USAXS questions
      answered with correct citations.
- [X] RAG benchmark on a real corpus (USAXS instructions + a pyIrena docs
      folder + an Obsidian vault). Speed is settled (see §2.4); what is
      owed is retrieval quality on real documents.
- [X] Stop button interrupts a long generation cleanly and the app stays
      usable; manual smoke checklist on Windows (done on macOS 2026-11-23).

### 1.5 Small, decided, not yet done

Reviewed 2026-08-29 and again 2026-09-04. Everything that was quick and
unambiguous is done and archived in `planning/COMPLETED.md` §7; what is
left below either needs a real UX decision, needs domain knowledge only
the user can supply, or is a read-through rather than a mechanical edit.

*Closed 2026-10-16: `ruff format` in CI. It was done in exactly the order
this entry prescribed — the formatting-only pass is `70d5d0b`
(2026-09-05, listed in `.git-blame-ignore-revs`), the
`ruff format --check .` step sits beside the lint step in `ci.yml`, and
the tree is clean across 254 files. The entry was simply never updated.
Nothing else in the review's P3 list is open except the comment-hygiene
pass below.*

- [ ] **Comment hygiene pass** (external review, P3). Long historical
      "this used to be broken because…" comments are useful while a fix is
      fresh and become false as the code moves on — the review caught two
      that had already gone stale. The rule going forward: a code comment
      states the *current* invariant and why it exists; the history and the
      rationale move to `planning/COMPLETED.md` or a short decision record.
      A read-through, done file by file: `core/session.py` and
      `ui/qt/bridge.py` on 2026-11-11 (November 2026 review, D3); the
      rest when next touched.
- [ ] Set a workspace's default MCP group from the MCP dialog itself
      (`phase07`) — no longer blocked: the workspace editor it was waiting
      on now exists, so this is adding the control to the MCP dialog and
      writing through to `workspaces.yaml`.
- [ ] Diff-style view when the agent proposes changes to an existing script
      (`phase09`) — **deferred**. An explicit "may slip" nice-to-have when
      Phase 9 shipped, not a cleanup: it needs a UX decision (side-by-side
      pane? inline +/- markup in the transcript? a review dialog before the
      write?) that only the user can settle.
- [ ] Extend the one-click MCP setup pattern beyond pyIrena — `bait_mcp`
      first, then a small offer list of npx-based servers. The detection and
      config-building shape in `aida.mcp.pyirena_setup` generalizes; what
      does not is knowing *which* env vars and group each server wants —
      **deferred**: needs `bait_mcp`'s actual env-var names and group
      conventions; nothing to build against yet.

### 1.6 Portability — moving a setup between machines

Tiers 1 and 2 shipped. **Tier 1** (`aida config export`/`import`, File →
Export/Import Setup…, `aida.portability`): the configuration half —
profiles, workspaces, MCP servers, knowledge-base definitions, schedules,
workflows, skills and prompts — in one secret-free zip, with
`${HOME}`/`${AIDA_HOME}`/`${CONDA_ENV:<name>}` path translation and a report
naming what the target machine is still missing. **Tier 2**: `--list`,
`--only KIND:NAME` with transitive dependency closure
(`aida.portability.closure`), `--check` as a genuinely side-effect-free dry
run, `--map FROM=TO` prefix path remapping, and the import dialog's
Contents/Paths tabs. Full analysis in
[`planning/portability.md`](planning/portability.md); user-facing guide in
[`docs/guides/moving-and-sharing.md`](docs/guides/moving-and-sharing.md). What remains:

- [ ] **Tier 3 — full backup and restore.** `aida.db`, `artifacts/`,
      `knowledge/` and optionally the records dir, on top of the Tier 1
      bundle — same format, a `scope` field in the manifest. The real work
      is rewriting the absolute paths recorded *inside* the DB
      (`conversations.record_path`/`.attachments_path`/`.sidecar_path`,
      `artifacts.path`) through the same token map, and guarding a restore
      against a running AIDA (`aida.core.proc_lock` already exists for the
      scheduler). Graduates when moving between beamline workstations
      becomes routine rather than occasional.
- [ ] *Decided against, recorded so it is not rediscovered:* a
      passphrase-encrypted secrets sidecar for self-moves. It would spare
      re-typing a handful of keys on a new machine, at the cost of a
      `cryptography` dependency, a passphrase UX, and a file that is a
      footgun if mishandled. Re-entering the keys is the correct trade;
      the import report already lists them as runnable commands.

### 1.7 GUI usability pass (decided 2026-12-22)

More people, and more non-expert people, now use the GUI. An evaluation of
the main window and the configuration dialogs found three root causes behind
most of the friction, each cheap to fix:

1. **Dialog fields do not stretch on macOS.** `QFormLayout`'s default field
   growth policy is style-dependent, and the macOS style's is
   `FieldsStayAtSizeHint`; none of the GUI's forms overrode it. (Fusion,
   which offscreen tests use, already grows fields, so tests never saw it.)
2. **The right-hand column grew by accretion.** The "Folders" section also
   holds the command allowlist, the interpreter and the sidecar name; it
   mixes full-width and half-width buttons; every row carries a large
   Remove button; paths look like headings.
3. **Background work gives no feedback.** MCP start and knowledge-base
   ingest already run on the bridge's loop thread, but the panels never
   show "working". Ticking an MCP server registers it, the registration
   refreshes the panel from the *running* set, and the box snaps back to
   unchecked for up to 30 s: it looks refused.

**Decisions (2026-12-22):**

- "Allow for This Chat" on a command stays **scoped by folder** (useful, and
  deliberately broader than the file gates), but the button says so.
- "Always allow…" from the confirmation dialog adds to the **workspace**
  allowlist only. Adding to the global list is not offered (maybe later).
- **No saved-format change.** A workspace keeps exactly one read/write
  target folder; a checkbox file tree with several read/write folders would
  need one (guard, system prompt, sidecar and saved-scripts defaults all
  assume one target). Instead: a small Add button, dropping a folder on the
  panel, and recently used folders.
- **Real rename** for providers and MCP servers, not duplicate-and-delete.
  Users asked for it. A rename must find and rewrite every reference:
  provider profile names in workspaces (`profile`), workflows and the saved
  last selection; MCP server names in groups, in skill bindings, and in
  workflow/schedule pre-approved tool names (`server__tool`). Remove gets
  the same reference scan and says "used by: …" before deleting.

**Steps**, in order (working list in `TODO.md` §3):

1. Quick wins and bugs: forms that stretch; case-insensitive name sorting;
   allowlist and interpreter edits in the panel reach the running chat and
   mark the workspace unsaved; MCP double-start guard; MCP "starting…"
   state in the quick panel; the reworded command "Allow for This Chat".
2. Splitter handle buttons (◀/▶) calling the existing `_toggle_column`;
   one reusable folder-list widget (Add… / Remove, still editable for paste
   and `{user}`) for workspace source folders, knowledge-base source folders
   and the global allowed folders; larger default dialog sizes, remembered.
3. Right column restructure: a compact Folders section (header-row Add,
   middle-elided paths with tooltips, small × buttons, sidecar name moved to
   the workspace editor); a new **Security** section (safety mode, scripting
   enabled, interpreter, an allowed-commands table about six rows tall with
   the global list read-only below); a **Knowledge Bases** section (chunk
   counts, Update / Rebuild, progress) using the bridge's existing ingest
   signals; one-line summaries on collapsed section headers; "Always
   allow…" on the command confirmation, prefilled with an editable pattern
   (`git log --oneline -5` → `git log *`).
   Added on request (2026-12-22): while a session starts, the status bar
   and the MCP section name the MCP server startup is waiting for, with a
   seconds counter (`McpManager.start_all(on_progress=...)`).
4. Rename (with reference rewrite) and reference-aware Remove for provider
   profiles and MCP servers.

---

## 2. Considered — discussed, not committed

Kept deliberately. Each line records something already thought through, so it
does not have to be rediscovered — and so it stays *out* of §1 until something
concrete asks for it.

### 2.1 Deployment and multi-user

- **Per-user beamline credentials.** The identity half shipped (the
  conversation "user" label — `planning/completed/multiuser_plan.md`,
  `COMPLETED.md` §11); the *secrets* half did not. Per-user provider profiles would mean
  per-user secrets in the OS keychain of one shared login — which the
  keychain does not partition. A shared staff profile is what
  BeamlineAdvisor effectively does today, and what the shipped label
  layer assumes. Revisit
  only if per-person Argo billing or auditing becomes a requirement.
- **Credentials for browser automation.** How an automated Playwright MCP
  run could log in to a web system without the agent, the provider, or
  AIDA's own records ever seeing the password — session reuse, a
  non-interactive credential injected as MCP server env (which AIDA already
  supports), or a `fill_secret`-style broker. Analysed and recorded in
  [`planning/credentials_and_browser_automation.md`](planning/credentials_and_browser_automation.md),
  including a traced map of the eight places a secret lands in AIDA today,
  none of them redacted. No decision taken; the manual "log in once a day,
  work inside that session" practice covers the attended case meanwhile.
- **Two AIDA instances sharing `~/.aida`** — the config-write half is no
  longer unguarded: `aida.core.proc_lock.config_write_lock` plus an
  `expected_mtime` check on every `save_*_config` call (`CHANGELOG.md`
  Unreleased) turns a silently-lost concurrent edit into an explicit
  conflict the caller can react to, without adding a single-instance lock
  that would block the two-instances-on-purpose beamline workflow this
  exists to support. The SQLite half was already covered (WAL +
  `busy_timeout`, `aida.persistence.db`). The shipped user layer makes concurrent instances
  materially more likely (two people at one beamline machine); see
  `planning/completed/multiuser_plan.md` §6 for what else that graduation needs.
- **Preinstall Node/npx and offer common npx-based MCP servers** (Playwright
  and friends). Two separable pieces: `environment.yml` could pull `nodejs`
  from conda-forge so `npx` comes along, and AIDA could ship ready-to-enable
  config entries plus a one-click "Add browser automation" offer in onboarding
  or `aida doctor`. Deliberately an *offer*, never pre-enabled: an MCP server
  is code AIDA executes on the user's machine. Note that first launch still
  needs network to fetch the npm package.

### 2.2 Transport and integration

- **MCP tool-count scaling** (pyIrena-mcp's ~110 tools). A real session on
  `usaxscontrol` hit the ANL Argo gateway's 128-tool cap with a combined
  count of 137 — `array_above_max_length`, a proxy-side limit invisible
  talking to a provider directly. `aida.core.session` warns past 100 tools
  (shipped), and the MCP management dialog's Tools tab now groups a large
  server's tools into collapsible categories (`aida.mcp.tool_grouping`,
  shipped) instead of one flat scrolling checkbox list — both curation-UX
  fixes, see `CHANGELOG.md`. **Still open:** neither reduces the 128-tool
  cap or the per-turn schema-token cost if a workspace's selected
  categories still add up to a large combined count. That needs Tier 2: a
  fixed 3-4-tool dispatcher pattern built in pyIrena-mcp itself
  (`pyirena_list_categories`/`list_tools`/`describe_tool`/`call`) reusing
  pyIrena's existing `pyirena.api.control.schemas.TOOL_SCHEMA_BY_NAME`
  registry — needs matching AIDA-side work (unpacking dispatcher calls for
  `ToolCallRow` display, and re-deriving `confirm_tools` gating from the
  dispatched tool name rather than the wrapper's). Full analysis in
  [`planning/mcp_tool_scaling.md`](planning/mcp_tool_scaling.md).
- **MCP Apps / rich interactive tool outputs**, if the ecosystem standardizes
  them.
- **Interactive plots** (a pyqtgraph pane fed by structured data artifacts) as
  an upgrade over static PNGs — coordinate with pyIrena MCP first.
- **External event triggers** (something happened at the instrument → generate
  a report) stay *external code invoking `aida run`*; Phase 10 gives the hook.
  A folder-watcher inside AIDA only if the pattern actually repeats.

### 2.3 Frontends and interaction

- **Alternative web frontend** (NiceGUI or similar) on the same event API, for
  browser access from beamline LAN machines. Only worthwhile once the event
  API has proven stable through the PySide6 app. See
  `planning/PLAN_INSTRUMENT_INTEGRATION.md` §1.3 — this is one of the deployment
  options there, and the one that would give users access without an install.
- **Voice STT input** — macOS dictation already covers it; Windows/Linux would
  mean local Whisper, a heavy dependency. Criterion: real demand at the
  beamline. If ever done: a mic button feeding the normal input box, nothing
  deeper.
- **TTS output** — unclear what it should even mean here. Revisit only if STT
  ships and earns its keep.
- **Extra GUI niceties**: per-display font/scaling profiles, more dockable
  widgets.
- **Context-aware Quick Tasks.** BeamlineAdvisor's `get_suggestions()` is
  ~60 lines of keyword heuristics ("traceback" → "Debug this"; a code block
  in the last reply → "Load into editor"). The same heuristics could drive a
  transient second row of buttons under the input box; the Quick Tasks panel
  and event API already exist. Low value unless users miss it.
- **Native app bundles** (PyInstaller/Briefcase) — a timeboxed investigation
  at most. `pip install aida-workbench[gui]` is acceptable for an audience
  that already installs pyIrena that way.

- **A periodic progress checkpoint on long runs** (2026-11-26): every N
  tool calls, ask the model for a short done / remaining / what-changed
  status. Considered with the loop detection that shipped
  (`aida.core.loop_detection`) and not built: it fires on productive runs
  as often as on stuck ones, costs a reply and context each time, and a
  model that answers with a status and no tool call ends the turn, which
  is the opposite of what a long run needs. The useful part, asking the
  model to say what it has established and what it will change, is in the
  loop nudges instead, which fire only on evidence (repeated call and
  result, repeated error, near-copy scripts). Revisit if runs are seen
  going in circles in ways those three signs miss, and then make it
  opt-in.

### 2.4 Knowledge and analysis

- **Figures from documents, and an OCR backend.** The readers are
  text-only, so every figure in an attached paper is dropped — and a
  scanned PDF reads as empty with no warning. The warning and the
  attachment-folder fix graduated to §1.5; what stays here is the richer
  half. The shape decided in discussion (2026-09-04): **do not push
  figures at the model** — an unlabeled blob it cannot name is worse than
  a note saying a figure exists. Ingest a document once into its
  attachments folder, hand the model the text plus a *labeled figure
  index*, and add a `get_document_figure(document, label)` tool so the
  agent pulls the one or two figures it needs. That turns
  `MAX_ATTACHED_IMAGES = 4` from a limitation into the correct budget for
  a pull. It all rests on the index being right, which `pymupdf` alone
  cannot reliably deliver on two-column journal layouts — which is the
  actual argument for an optional **Mistral OCR** backend (three REST
  calls, no new package beyond declaring `httpx`; ~1000 pages per dollar;
  returns reading-ordered markdown with inline image placeholders, so
  caption pairing stops being a layout problem). Off by default, per
  workspace, confirmation on upload, never in a headless run without
  explicit pre-approval, and always falling back to plain text extraction
  when unavailable. Full analysis, including what survives a chat restart
  today, in [`planning/completed/document_images.md`](planning/completed/document_images.md).
- **RAG over past conversations** ("what did we conclude last week?").
- **A reranking model** in retrieval, if quality plateaus.
- **Automatic knowledge-base refresh** via a folder watcher.
- **Vector search speed — settled 2026-11-11.** The November 2026 review
  measured 2.4 s per query at 11,800 chunks. Vectors are now cached and
  normalised once per chat, scored off the event loop, with NumPy used when
  installed: about 0.03 s in pure Python. A vector database is not needed
  until indexes are an order of magnitude larger.
- **Parallel tool fan-out within a turn** ("plot all of these") would speed up
  UC3/UC4 but complicates cancellation and event ordering. Only if it becomes
  a felt bottleneck.
- **HDF5/NeXus native reading** — pyirena-mcp owns this deliberately. Only if
  a concrete non-pyIrena need appears.

### 2.5 Sharing

- **Conversation export bundles** (a zip of transcript plus artifacts) for
  sending an analysis session to a colleague. BeamlineAdvisor could export a
  chat as JSON; graduate when someone asks. Distinct from §1.6's setup
  bundle, which deliberately carries no conversations — but if both exist
  they should share the zip-plus-manifest format rather than inventing a
  second one.
- **pynika and other package MCPs** as they appear — should "just work"
  through the Phase 7 management UI; ship starter skills files alongside.

### 2.6 From the external review (2026-08-31)

The review's P1/P2 findings are fixed (`59a4b92`); its P3 remainder is in
§1.5. What follows is the review's *feature* list — recorded here rather
than in §1 because none of it has a concrete need pushing on it yet.
Ordered as the review ordered it, by value-to-complexity. The
reproducibility manifest that headed this list shipped with Phase 10's
workflow runner (`COMPLETED.md` §9) and has been removed from it.

- **First-class table and JSON artifact cards.** `TableArtifact` and
  `JsonArtifact` exist but only image/file artifacts get frontend creation
  events, so structured results are flattened into the tool-call detail
  text. Add `TableArtifactCreated`/`JsonArtifactCreated` plus compact Qt
  cards (preview rows or tree, copy, export CSV/JSON). No dataframe or
  plotting dependency needed.
- **Repeat a tool call with edited arguments.** The MCP log already keeps
  name, arguments, result, timing and error. A button that reopens the
  arguments as editable JSON and resubmits through the normal confirmation
  path — plus "save this invocation as a Quick Task" — turns successful
  exploration into repeatable practice, and is a much smaller step than
  Phase 10's workflows.
- **Source freshness indicators.** Compare a saved input's size/mtime to
  the file on disk when showing an artifact or resuming a conversation, and
  say "source changed since analysis" instead of letting an old result look
  current. Size/mtime by default so large HDF5/NXcanSAS files stay cheap;
  hash only on request. Pairs with the run manifest.
- **MCP tool allowlists, not only denylists.** `disabled_tools` cannot stop
  an upstream server update from silently adding twenty new schemas — or a
  new mutating tool — to a workspace that had reviewed the old set. An
  `enabled_tools` allowlist/preset can, and it is leaner. Show the resolved
  workspace's estimated schema-token budget next to the group tool count
  (§1.5 shipped the count). Directly helps small local models. Cheap
  enough to graduate to §1 whenever a workspace's tool list gets noisy —
  and `planning/PLAN_INSTRUMENT_INTEGRATION.md` §4 wants exactly this for the
  `usaxs-user` / `usaxs-staff` split.
- **Local feedback and a diagnostic bundle.** A thumbs-up/down plus
  optional note stored locally on an answer or tool run, and an "Export
  diagnostic bundle" producing sanitized logs, active configuration *names*
  (never secrets), tool schemas, version/platform data and the relevant
  event trace. Makes §1.1 beta reports actionable with no telemetry and no
  service dependency.
- **Parallel read-only RAG retrieval.** `_retrieve_context` awaits
  knowledge bases one at a time; independent read-only queries can
  `asyncio.gather` behind the existing per-KB error isolation. Ingest and
  index build stay sequential unless measured otherwise. The smallest item
  on this list — graduate it the moment a workspace with several knowledge
  bases feels slow.

### 2.7 MCP presets and integrations (2026-08-31 review)

The review's framing is worth keeping: the valuable thing is **not a
catalog** but a small *audited preset* system generalized from
`aida.mcp.pyirena_setup` — pinned command and package version, a narrow
default tool set, a group, skills, scratch/output directory, keyring
references, confirm-before-run defaults, and a `doctor` check per preset.
§1.5's "extend one-click MCP setup beyond pyIrena" is that mechanism; this
is the list of what to point it at, in the review's priority order.

- **Playwright MCP — first preset after `bait_mcp`.** Matches the
  business-system use case directly, and upstream explicitly states it is
  *not* a security boundary, so AIDA's confirmation layer stays load-bearing.
  Preset defaults: pin a tested version rather than `@latest`; `--output-dir`
  into the AIDA scratch folder with a size cap; a per-workspace user-data
  directory or explicit storage state; confirmation on every mutating
  action (submit, upload, download, destructive click); a
  read/navigation-only group for small models and review tasks; never
  business credentials in `mcp.json` (see
  [`planning/credentials_and_browser_automation.md`](planning/credentials_and_browser_automation.md)
  and §2.1). Overlaps the npx/Node note in §2.1 — same work, different half.
- **Jupyter MCP** (Datalayer) — optional, for users whose notebook *is* the
  scientific record; unnecessary for anyone happy with the Phase 9 script
  runner. Start with connect / list / read notebook, insert / update cell,
  execute cell, retrieve output; confirm on writes, deletes and kernel
  restart.
- **Crossref DOI/metadata** — small, read-only, no signup. Surface is small
  enough (`lookup_doi`, `search_works`, `get_references`, maybe
  `lookup_funder`) that an audited wrapper or even narrow native read-only
  tools would be cheap. Real value for paper review and citation checking.
- **Zotero** — connects paper review to the user's actual library, PDFs,
  annotations and tags. The community server ecosystem here is fragmented
  and inconsistent; start local and read-only (search, item metadata, full
  text, annotations) and confirm on notes/tags/attachments/edits. A narrow
  in-house adapter may be less work than absorbing behavioural variation
  across several packages. Registry presence is not an audit — the official
  MCP registry terms disclaim any safety guarantee.
- **GitHub MCP** — useful for AIDA/pyIrena development, not for analysis
  workspaces. Development-only group, minimum token scopes, read-only
  defaults.
- **Narrow MCPs for internal business systems** — where a stable API
  exists, a small domain server beats browser automation for anything
  repeated. Start read-only (sample/status lookup, proposal and run
  metadata, inventory, scheduling, document retrieval); add named writes
  later, with confirmation. Playwright stays the fallback for screens with
  no usable API.

**Decided against**, so it does not get rediscovered: a generic filesystem
MCP (native file tools already carry workspace-aware safety and typed
results); a generic shell/Python MCP (duplicates the script runner and
splits one coherent permission model); a separate memory/RAG MCP (native
persistence and folder RAG are already wired into the UI and workspace
model); a bundle of paper-search servers enabled at once (overlapping
schemas cost tokens and create ambiguity — Crossref plus Zotero first,
PubMed/arXiv/DataCite only on a real need); and remote HTTP/SSE-only
servers until AIDA deliberately implements remote transport, auth and
lifecycle (§2.2).

### 2.8 Sample-holder recognition from the USAXS camera (2026-10-04)

`axis-cam-mcp` lets the agent see the sample area, but a high-magnification
view of an unusual holder means nothing without something to compare it to:
no model has been trained on our holders. Goal: the agent says "flat sample
plate in the beam, window ~0.4 mm low, move `sy` by +0.4" — the
explanation and the fix are skills; this section is about recognition and
location.

**Core idea — no training, two separate jobs.** Vision models are poor at
naming an object they have never seen but good at "which of these labelled
pictures does this frame match, and what differs from the known-good one".
They are *not* good at metric geometry and will produce a plausible number
anyway. So:

1. **Identification — in-context reference atlas.** One folder per holder
   type, photographed with the *same* camera, zoom and beamline lighting
   (this matters more than the model):

   ```
   holder_atlas/
     flat_plate_v2/
       holder.yaml          # name, description, distinguishing features, where
                            # the beam should hit, which motor fixes what (+ sign)
       aligned.jpg          # known-good, annotated: box on window, arrow at beam spot
       off_horizontal.jpg   # typical misalignments, labelled
       empty.jpg
     capillary_rack/ ...
   ```

   Narrow candidates from the `holder.yaml` descriptions (at <~30 holders the
   whole catalog fits in the prompt; AIDA's text KB is available if it grows),
   then attach 1–3 reference images next to the live frame. Annotated
   references beat raw photos. Budget: `MAX_ATTACHED_IMAGES = 4` and the
   1024 px downscale in `aida/providers/vision.py` mean live frame + 3
   references — or have the server tile references into one labelled
   contact sheet, which counts as one image.

2. **Location — deterministic, not the model.** Per zoom setting, calibrate
   once: beam position in camera pixels and mm/pixel. The server draws the
   beam crosshair onto the snapshot (makes even qualitative model judgement
   reliable), and for a number it template-matches the holder's feature
   crop from `aligned.jpg` against the live frame with normalized
   cross-correlation (`scipy.signal.fftconvolve`, numpy/scipy only — no
   OpenCV) → pixel offset → mm → suggested motor move, plus a confidence.
   Weak spot: lighting changes; take references under beamline lighting.

**Where it lives — no AIDA core changes.** Tools in `axis-cam-mcp` or a
sibling `sample-holder-mcp`; AIDA already forwards MCP image results as
vision input.

- `list_holders()` — catalog with text descriptions
- `get_reference(holder_id, which)` — annotated reference image(s) or contact sheet
- `snapshot(overlay=True)` — live frame with beam crosshair
- `measure_offset(holder_id)` — NCC match → `{dx_mm, dy_mm, confidence}`

Plus `skills/sample-alignment.md`: the workflow and decision rules (e.g.
confidence below threshold → say so and stop, don't guess). The agent
*suggests* moves; any motor motion via `epics-mcp` stays behind confirmation.

**Cost.**

| | |
|---|---|
| Code | ~300–500 lines in the MCP server + one-page skill |
| Training | none |
| Curation (the real cost) | ~an afternoon per ~10 holders: photograph aligned/misaligned/empty, annotate, write `holder.yaml` |
| Disk / RAM | a few MB of JPEGs; no model loaded |
| Tokens per check | ~1–1.5k per 1024 px image on Claude → ~5–7k for live + 3 references |

**Caveat — provider.** This relies on a strong vision model; small local
models (Ollama-class) are much weaker at fine-grained compare-to-reference.
If the beamline machine must stay local-only, the trained-detector route
below becomes the main path rather than the upgrade.

**Validate before trusting.** Collect ~20–30 snapshots with known answers
(holder type, aligned or not, true offset) and score the pipeline against
them — same discipline as validating against Irena.

**Decided against / deferred.** Image-embedding retrieval (CLIP/DINOv2):
pays off only for a large catalog, and pulls in torch plus a ~300 MB model.
A multimodal AIDA knowledge base: the general solution, but a much bigger
change than this needs. **Upgrade path:** a detector trained on our own
infrastructure (YOLO-style) drops in as another MCP tool returning
`{holder_type, bbox, offset}`; agent and skill stay unchanged. Start with
the atlas; swap in the detector only if the atlas measurably falls short.

---

## 3. Known open risk

- **Qt timer/GC native crash in long GUI test runs** — mitigated (per-test GC
  drain, explicit timer stop, CI split into two pytest invocations), not
  mathematically closed; it is a known PySide/PyQt class of issue rather than
  something application code can rule out. If it recurs as the suite grows,
  the next escalation is one pytest process per `tests/ui/*.py` file. Full
  writeup in `planning/completed/improvement_plan_2026-08.md` §6.
