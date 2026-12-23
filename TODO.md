# AIDA — what is left to do

**Updated 2026-12-23.** The one working list: every open item lives here.
What shipped is in `CHANGELOG.md` and, with the reasoning,
`planning/completed/COMPLETED.md`. Why each item is shaped the way it is,
and everything deferred by decision, is in `PLAN.md` (§1 planned, §2
considered and not committed, §3 known risk). Larger open topics have a
document of their own in `planning/` (§5 below).

## 1. Manual verification owed

Acceptance evidence for work believed complete. None of it can be done
from a development machine.

### At a real beamline machine

- [ ] **UC5**: beamline status via an AIEvaluator script plus `bait_mcp`
      from an AIDA workspace. Pre-flight commands in
      `planning/AIEVALUATOR_EPICS_MCP_SETUP.md`.

### Knowledge bases

- [ ] **UC1 in full**: a documentation folder indexed, answers citing
      retrieved passages, the index rebuilt from the GUI, the same
      knowledge base working with local *and* Argo embeddings, and the ten
      canned USAXS questions answered with correct citations.

### Automation

- [ ] **UC6**: a scheduled daily report generating on time while the app
      runs, and a workflow recorded in the GUI replaying from the CLI by
      name with a changed argument.

### GUI on Windows

- [ ] **Does a console window flash** when the GUI runs a script, a command
      or the Python **Test**? Nothing in `src/aida` sets `CREATE_NO_WINDOW`
      on those launches, and `aida-gui` has no console of its own. If one
      flashes, add the flag in `coding/runner.py` and
      `coding/interpreters.py`. (1.1.4 review §3)

### Loop detection in real use

- [ ] **Watch a long local-model run with the loop nudges on** (Qwen via
      Splash, the case that prompted them). Check in the chat and in
      `aida.log` ("loop sign (...)") that they fire when the agent really
      is going in circles, not on productive work, and that the run
      finishes sooner. Tune `loop_nudge_threshold` or `SCRIPT_SIMILARITY`
      (`core/loop_detection.py`) from what is seen.

## 2. Open work

- [ ] **Split the three largest files when next working in them**:
      `ui/qt/main_window.py` (conversation management out of the window),
      `core/session.py` (`_start_session` into builders for folders and
      guard, knowledge bases, MCP, recorder) and `config/settings.py` (one
      generic config loader). Review item S1;
      `planning/completed/COMPLETED.md` §13. See also L1 and L7 in §4.
- [ ] **Set a workspace's default MCP group from the MCP dialog.** No
      longer blocked; the workspace editor it waited on exists.
      (`PLAN.md` §1.5)
- [ ] **Comment hygiene, file by file when next touched**: a comment
      states the current invariant; the history stays in git.
      `core/session.py` and `ui/qt/bridge.py` are done. (`PLAN.md` §1.5)
- [ ] **Pick one convention for docs status banners.** Five guides carry
      none (`axis-camera`, `documents`, `moving-and-sharing`,
      `organizing-conversations`, `skills`); a reader takes a missing
      version as "maybe unmaintained".
- [ ] **Show untrusted text as plain text in the remaining labels**:
      figure captions in the page-test dialog, model-made conversation
      titles, `SKILL.md` descriptions in tooltips, artifact and attachment
      file names, and provider-test and exception messages. Also decide
      whether the transcript's markdown should drop raw HTML
      (`MarkdownNoHTML`), which would also drop `<sup>`/`<sub>`.
      Continues R2 of the 1.1.4 review.
- [ ] **Make `knowledge.yaml`'s file mode deliberate.** It is written 0644
      while the other config files are 0600, a side effect of which files
      predate `_atomic_write_text`. (`planning/completed/portability.md`
      §12)
- [ ] **Portability Tier 3, full backup and restore**: `aida.db`,
      `artifacts/` and `knowledge/` on top of the Tier 1 bundle, rewriting
      the absolute paths stored inside the database through the same
      token map. When moving between beamline workstations becomes
      routine. (`PLAN.md` §1.6)

## 3. GUI usability pass

Steps 1–3 shipped in 1.1.4 (`planning/completed/COMPLETED.md` §17).
Reasoning in `PLAN.md` §1.7. Do L1 (§4) first: a rename rewrites several
files at once and needs the same locked, merged writes.

### Step 4

- [ ] Rename provider profiles and MCP servers, rewriting every reference.
- [ ] Remove shows what still uses the profile or server.

## 4. Larger improvements from the 1.1.4 review

In order of value. The review itself, with R1–R14 closed, is
`planning/completed/improvement_plan_2026-12.md`.

- [ ] **L1 — One owner for the configuration files.** Every window keeps a
      private copy of all settings, and each place that saves has its own
      rule for merging (the cause of R1, R7 and R11). A small Qt-free
      `ConfigStore` would do every read, locked field-level write and
      merge, and tell the window when a file changed on disk, so open
      windows update themselves. Combine it with the split of
      `config/settings.py` in §2. Notes, quick tasks and skills typed in
      two windows on one workspace are still last-save-wins until then.
- [ ] **L2 — Build a knowledge base beside the old one.** Write a rebuild to
      a new index file and swap it in when it is complete, so a cancelled
      or failed rebuild leaves the old index searchable. Replaces the
      embedding check added for R4. Must handle a chat that has the old
      file open, which matters on Windows.
- [ ] **L3 — Stop should stop a running script.** Stop waits for the
      current tool to return, which can take as long as the script timeout.
      A cancelled run now ends its process tree (R3), so this needs the
      turn cancelled on Stop. MCP calls need a separate decision, since
      cancelling one does not mean the server stopped.
- [ ] **L4 — Confirmation for instrument writes.** Show an MCP call's
      arguments as a table with one row each, instead of one line of
      Python dict. For a PV write, the name and the value should be the
      most visible part of the dialog.
- [ ] **L5 — Safer allowed commands.** Ship a short set of known read-only
      patterns to choose from, and treat a path argument outside the
      allowed folders as a reason to ask. Closes the `cat *` gap.
- [ ] **L6 — Check folders off the GUI thread.** The ⚠ mark calls
      `is_dir()` in the GUI thread for every folder
      (`selectors.folder_is_unreachable`). On a network mount that has
      stopped answering, that can freeze the window. Not reproduced.
- [ ] **L7 — Split `main_window.py`.** The workspace-draft logic (baseline,
      merge, push to session, save) is the best first piece: it is
      self-contained, and as a class without Qt it could be tested without
      a window.

## 5. Topics with a document of their own

Not accepted work yet; each graduates into this list when decided.

- **Instrument integration** — retiring BeamlineAdvisor, aievaluator and
  EPICS: `planning/PLAN_INSTRUMENT_INTEGRATION.md` (proposal, with four
  open items).
- **Credentials for automated browser logins** —
  `planning/credentials_and_browser_automation.md` (analysis, no decision).
