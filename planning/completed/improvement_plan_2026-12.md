# AIDA — Pre-release review of 1.1.4 (2026-12-23)

Scope: `main` at `a3ec5b8`. The diff from `v1.1.3` was read closely
(123 files, +9,556/−1,040); older code was read where the new code depends
on it. This is not a full re-read of `src/aida/`. No code was changed.

**Closed 2026-12-23:** R1–R14 are done (see `CHANGELOG.md` [Unreleased]).
The Windows console check (§3) and the larger improvements L1–L7 (§4) are
open in `TODO.md` §4.

**Verdict: hold the release for R1 and R2, then publish.** 1.1.4 is not
tagged or on PyPI yet (PyPI has 1.1.3), so these can still go into 1.1.4.
R3–R5 are small and worth including. Nothing in §2 or §3 needs to block.

| | Finding | Effect | New in 1.1.4? |
|---|---|---|---|
| R1 | Configuration dialogs overwrite what another window saved | A workspace set to `confirm` goes back to `relaxed` | No, but New Window makes it likely |
| R2 | Confirmation text is rendered as HTML | Arguments of an instrument write can be hidden | No |
| R3 | Quitting leaves the agent's script running | Orphan process, no way to stop it from AIDA | No |
| R4 | Update empties a knowledge base before the endpoint is known to work | Working index lost | Yes |
| R5 | Broad command patterns without a warning | `curl *`, `sed *`, `docker run *` never ask | Yes |

R1–R5 were each reproduced by running the code, not only read.

## Checks run

| Check | Result |
|---|---|
| `ruff check`, `ruff format --check` | clean |
| Non-GUI tests (Python 3.12, Linux) | 2,059 passed |
| GUI tests (offscreen, Python 3.12, Linux) | 854 passed |
| Wheel and sdist build, `twine check` | passed |
| Wheel installed in a clean environment | `aida --version` says 1.1.4, GUI module imports |
| Docs build | no warnings except three external inventories the sandbox could not reach |

Not checked: macOS, Windows, a real display, real MCP servers or models,
and GitHub CI status for this commit.

---

## 1. Fix before publishing

- [x] **R1 — A configuration dialog in one window undoes what another window saved.**
      The changelog says two windows "no longer undo each other's saved
      settings". That holds for the session column and the bookkeeping
      fields, but not for the dialogs. Each dialog saves the whole file from
      the copy this window loaded at startup.
      `docs/getting-started/gui-overview.md` makes the same promise ("safe
      to use from two copies at once").
      - **Workspaces…** (`workspace_management_dialog.py:513,527,543`): there
        is no conflict check at all. Reproduced: window B switches workspace
        `w2` to `confirm` and adds notes. Window A then edits `w1` and
        presses OK. `w2` is back to `relaxed`, its notes are gone, and no
        message is shown.
      - **Settings** (`main_window.py:3826`), **MCP Servers**, **Knowledge
        Bases**: the modification time is read when the dialog *opens*, so
        only a save made while it is open is caught. Reproduced: a server,
        a knowledge base, and the global allowed folders and commands saved
        by B before A opened its dialog were all deleted by A's save.
        **Providers** and **Schedules** use the same pattern (read, not run).

      **Fix:**
      1. MCP, Providers, Knowledge Bases, Schedules: on open, read the
         modification time, then reload that file into `self._settings`.
         The dialogs already do this reload after a conflict.
      2. Workspaces: save through `update_workspace_config` with only the
         fields the form changed, and delete one entry under the same lock.
      3. Settings: save only the fields that differ between the dialog's
         input and output, through `update_app_config`. This also fixes R7.

      **Tests:** for each dialog, save something from a second `Settings`
      object, open the dialog, save, and assert both changes are on disk.

- [x] **R2 — A confirmation can hide what it asks you to approve.**
      `main_window.py:1808` calls `box.setText(request.detail)` without a
      text format, so Qt guesses, and text with an HTML tag is rendered as
      HTML. For MCP tools the text contains the model's arguments.
      Reproduced: a `bait__caput` call with a `<span style="font-size:1px;
      color:transparent">` inside a `note` argument showed only
      `{'note': 'read ring status '}`. The PV name and the value were
      invisible. An argument could carry such text from a document or web
      page the model has read. A file name containing `<…>` is affected too.

      **Fix:** `box.setTextFormat(Qt.TextFormat.PlainText)` in that branch.
      The new shell-command branch escapes its text and is fine. Check the
      other message boxes and labels that show model, file or server text.
      **Test:** the box is PlainText for a detail that contains tags.

- [x] **R3 — Quitting AIDA leaves a running script behind.**
      `run_subprocess` (`coding/runner.py`) ends the process tree on a
      timeout but not when its task is cancelled. On quit, `shutdown()`
      waits 5 s, then the loop cancels the task. Reproduced with a real
      window: closing it during `run_python_script` took 5 s and the script
      was still running afterwards.

      **Fix:** on `asyncio.CancelledError`, kill the process group at once,
      then re-raise. Don't reuse `_terminate_tree` as it is: its 3 s grace
      period is longer than the 2 s the loop thread allows for unwinding.
      **Test:** cancel the task and assert that the child process is gone.

- [x] **R4 — Update can empty a working knowledge base.**
      When chunk size, overlap, model or profile changed, `_run_ingest`
      (`knowledge/rag/ingest.py:353`) clears the index before embedding
      anything. Reproduced: 5 chunks indexed, chunk size changed, endpoint
      down, Update → 0 chunks and 5 skipped files. After a change of chunk
      size only, the old index was still valid for queries. A remote
      endpoint that is down at the beamline is an ordinary event.

      **Fix now:** embed one short text first and clear only if that
      succeeds; otherwise raise, and the GUI reports a failed build with the
      index untouched. **Better, later:** L2.
      **Test:** failing embedder plus changed settings keeps the chunks.

- [x] **R5 — Always Allow… suggests broad patterns without a warning.**
      Since 1.1.4 an allowed command runs unasked in `confirm` mode too, so
      this list matters more. `suggest_pattern` gives these, and
      `wildcard_pattern_warning` says nothing about them:
      - run other programs: `awk *`, `docker run *`, `npm run *`
      - write or overwrite anywhere: `curl *`, `sed *`, `ln *`, `unzip *`,
        `sqlite3 *`, `cp a *`, `tar xf *`
      - change an environment: `pip install *`, `conda install *`
      - change or delete in git: `git config *`, `git branch *`,
        `git stash *`

      `cat *` reads any file on the machine, including outside the allowed
      folders, because only the working folder is checked.

      **Fix:** add these programs and subcommands to the two sets in
      `command_allowlist.py:130`. Show the same warning for a pattern typed
      in the Security section, the workspace editor or Settings, which show
      none today. State in `safety-and-permissions.md` that an allowed
      command's arguments are not checked against the allowed folders.

## 2. Small fixes: include if convenient

- [x] **R6 — Security and folder edits made while a chat starts are lost.**
      After New Chat the panels stay enabled during startup. An edit then
      shows "the change will apply when one starts", but
      `_refresh_folder_display` replaces it when the session is ready.
      Reproduced with an allowed command. Disable both panels in
      `_restart_session` until the session is ready.
- [x] **R7 — Settings can report a conflict with itself.** If this window
      finishes starting its chat while Settings is open, it saves the last
      workspace, the file time changes, and OK is refused as "changed by
      another AIDA window"; the settings are not saved. Reproduced.
      Fixed by R1 step 3.
- [x] **R8 — The Python menu can omit the conda base environment.**
      `find_python_environments` identifies an interpreter by its resolved
      path (`interpreters.py:128`), and a venv's `python` is a link to the
      Python it was made from. With AIDA in a venv made from conda base,
      neither `base` nor `~/.venv` was listed. Reproduced. Resolve the
      environment folder instead of the executable.
- [x] **R9 — New Window imports modules from the current folder.** The
      child starts with `python -c`, which puts the current folder first on
      the import path, so a `yaml.py` in a data folder replaces the real
      one. Reproduced. Add `-P` (Python 3.11+) in `new_window.py:63`.
- [x] **R10 — Knowledge Bases… dialog: wrong progress, no Cancel.**
      `_on_ingest_progress` ignores the knowledge base name, so a build of A
      shows its count under "Updating 'B'". Reproduced. The dialog also has
      no Cancel button, although the changelog says a build can be cancelled.
- [x] **R11 — Notes typed in two windows on one workspace: the last save
      wins.** One keystroke in window A replaced a long note saved by B.
      Reproduced. Skills and quick tasks are saved the same way. For now,
      state it in the New Window docs; the real fix is L1.
- [x] **R12 — Dragging a column in a New Window saves its widths** to
      `config.yaml` (`main_window.py:3382`), although closing it
      deliberately does not. Skip the save when `_is_new_window` is set.
- [x] **R13 — Planning files.** `PLAN.md` says 2,836 tests; it is 2,913.
      `PLAN.md` holds `[X]` items, which it calls a bug, and several of them
      (bait_mcp, pyIrena coexistence, clean-machine install) are still open
      in `TODO.md`. Decide which is right.
- [x] **R14 — The sdist is 7.0 MB against 0.8 MB for the wheel.** It
      includes `planning/` and `Claude outputs/`. Add a
      `[tool.hatch.build.targets.sdist]` exclude list.

## 3. Check by hand on Windows

- [ ] **Does a console window flash** when the GUI runs a script, a command
      or the new Python **Test**? Nothing in `src/aida` sets
      `CREATE_NO_WINDOW`, and `aida-gui` has no console of its own. Read,
      not tested. If it does, add the flag in `runner.py` and
      `interpreters.py`.

---

## 4. Larger improvements for later

In order of value.

- [ ] **L1 — One owner for the configuration files.** R1, R7 and R11 have
      one cause: every window keeps a private copy of all settings, and each
      place that saves has its own rule for merging. A small Qt-free
      `ConfigStore` would do every read, locked field-level write and merge,
      and tell the window when a file changed on disk, so open windows
      update themselves. Combine it with the split of `config/settings.py`
      already in `TODO.md` §2.
- [ ] **L2 — Build a knowledge base beside the old one.** Write a rebuild to
      a new index file and swap it in when it is complete. A cancelled or
      failed rebuild then leaves the old index searchable. This replaces the
      R4 fix. It must handle a chat that has the old file open, which
      matters on Windows.
- [ ] **L3 — Stop should stop a running script.** Stop now waits for the
      current tool to return, which can take as long as the script timeout.
      R3 supplies the missing part (ending the tree on cancellation). MCP
      calls need a separate decision, since cancelling one does not mean the
      server stopped.
- [ ] **L4 — Confirmation for instrument writes.** After R2, show an MCP
      call's arguments as a table with one row each, instead of one line of
      Python dict. For a PV write, the name and the value should be the most
      visible part of the dialog.
- [ ] **L5 — Safer allowed commands.** Ship a short set of known read-only
      patterns to choose from, and treat a path argument outside the allowed
      folders as a reason to ask. This closes the `cat *` gap in R5.
- [ ] **L6 — Check folders off the GUI thread.** The new ⚠ mark calls
      `is_dir()` in the GUI thread for every folder
      (`selectors.py:296`). On a network mount that has stopped answering,
      that can freeze the window. Not reproduced. Check in a worker thread
      and add the mark when the answer arrives.
- [ ] **L7 — Split `main_window.py` now.** It grew from 3,056 to 3,954 lines
      in this release. The workspace-draft logic (baseline, merge, push to
      session, save) is the best first piece: it is self-contained, and as a
      class without Qt it could be tested without a window.

Step 4 of the usability pass (rename profiles and MCP servers, `TODO.md`
§3) is still the right next feature. Do L1 first: a rename rewrites several
files at once and needs the same locked, merged writes.

## Looked at and found sound

- Three-way merge of workspace fields, and Save to Workspace.
- MCP start, stop and close while a start is in flight.
- Vector cache after a rebuild: row ids are never reused, so it reloads.
- Old indexes without a build fingerprint are accepted, not cleared.
- Detection of tool calls written as text, and the cleaned saved reply.
- `config.yaml` from 1.1.3 loads with the new `dialog_sizes` key absent.
- The publish workflow checks the tag against both version strings.
