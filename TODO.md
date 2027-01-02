# AIDA — what is left to do

**Updated 2027-01-02.** The one working list: every open item lives here.
What shipped is in `CHANGELOG.md` and, with the reasoning,
`planning/completed/COMPLETED.md`. Why each item is shaped the way it is,
and everything deferred by decision, is in `PLAN.md` (§1 planned, §2
considered and not committed, §3 known risk). Larger open topics have a
document of their own in `planning/` (§5 below).

## 1. Manual verification owed

Acceptance evidence for work believed complete. None of it can be done
from a development machine.

### At a real beamline machine

- [X] **UC5**: beamline status via an AIEvaluator script plus `bait_mcp`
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
      `ui/qt/main_window.py` (see L7 in §4 for what has moved out),
      `core/session.py` (`_start_session` into builders for folders and
      guard, knowledge bases, MCP, recorder) and `config/settings.py` (one
      generic config loader; the six files' load and write now also run
      through `config/store.py`'s `CONFIG_FILES`). Review item S1;
      `planning/completed/COMPLETED.md` §13. See also L7 in §4.
- [ ] **Comment hygiene, file by file when next touched**: a comment
      states the current invariant; the history stays in git.
      `core/session.py` and `ui/qt/bridge.py` are done. (`PLAN.md` §1.5)
- [ ] **Portability Tier 3, full backup and restore**: `aida.db`,
      `artifacts/` and `knowledge/` on top of the Tier 1 bundle, rewriting
      the absolute paths stored inside the database through the same
      token map. When moving between beamline workstations becomes
      routine. (`PLAN.md` §1.6)
- [ ] **`fetch_url` reads PDFs and Office documents**: save the body to
      the conversation's attachments folder and return it through the
      `read_file` pipeline, never binary decoded as text. An agent could
      not read a web PDF at all: it got `%PDF-1.6 …` back. Decide the save
      location first. (`planning/pdf_reading.md` item 1)
- [ ] **Point the model at `read_file` for documents**: say so in the
      `read_file` description, and name `pymupdf` in
      `_available_packages_note` when it is importable. The same agent
      guessed `import pypdf` in a script. (`planning/pdf_reading.md`
      item 2)
- [ ] **Decide the PyMuPDF version**: `pymupdf>=1.24` now installs 2.3,
      which requires `onnxruntime` (85 MB), `numpy`, `networkx` and
      `pymupdf4llm`. Either require `>=2.3` on purpose and document the
      weight, or cap at `<2`. (`planning/pdf_reading.md` item 3)

## 3. GUI usability pass

Nothing open: steps 1–3 shipped in 1.1.4 (`planning/completed/COMPLETED.md`
§17), step 4, the renames, on 2027-01-01 (§23).

## 4. Larger improvements from the 1.1.4 review

In order of value. The review itself, with R1–R14 closed, is
`planning/completed/improvement_plan_2026-12.md`.

- [ ] **L7 — Split `main_window.py` further** (3,392 lines, from 4,200).
      Moved out so far: the workspace draft, the sidebar's database
      actions and attachment preparation (Qt-free, in `ui/`), and the
      menu bar, the confirmation dialog and export/import (in `ui/qt/`).
      What is left is mostly the window's own wiring; the next candidates
      are the knowledge-base build handlers and `_build_ui`'s column
      construction.

## 5. Topics with a document of their own

Not accepted work yet; each graduates into this list when decided.

- **Instrument integration** — retiring BeamlineAdvisor, aievaluator and
  EPICS: `planning/PLAN_INSTRUMENT_INTEGRATION.md` (proposal, with four
  open items).
- **Credentials for automated browser logins** —
  `planning/credentials_and_browser_automation.md` (analysis, no decision).
- **Markdown extraction for PDFs with a text layer** (`pymupdf4llm`:
  tables and exponents kept, about 50× slower) — spike described in
  `planning/pdf_reading.md` item 4; depends on the PyMuPDF decision in §2.
