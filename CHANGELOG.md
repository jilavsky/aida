# Changelog

All notable changes to AIDA are recorded here, newest first. The format
loosely follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [SemVer](https://semver.org/): `bN` marks a pre-release
beta cycle leading up to a release (as `0.1.0b1`–`0.1.0b7` did for `0.1.0`).
See [`TODO.md`](https://github.com/jilavsky/aida/blob/main/TODO.md) for where 1.0 stands and what is still open.

This file is the terse, dated "what changed and for whom," by release. Two
other files are easy to confuse it with: [`planning/completed/COMPLETED.md`](https://github.com/jilavsky/aida/blob/main/planning/completed/COMPLETED.md)
holds the fuller design rationale behind shipped work, in narrative form, not
tied to a version number; [`planning/DESIGN.md`](https://github.com/jilavsky/aida/blob/main/planning/DESIGN.md) §2 has
its own "Changelog" — dated amendments to the *design document itself* (a
decision revised), unrelated to what shipped when. Entries below link to
`COMPLETED.md` where useful; [`TODO.md`](https://github.com/jilavsky/aida/blob/main/TODO.md) tracks what's still open.

## [Unreleased]

## [1.1.5] - 2027-01-01

Conversations can be pinned and archived, and the open one is marked. Stop
now ends a running script at once and no longer waits for most MCP calls,
while instrument actions are still waited for. Provider profiles, MCP
servers and groups can be renamed everywhere at once, two AIDA windows
merge each other's saved changes field by field, and Anisa's MCP server can
be added in one step. Knowledge bases are rebuilt beside the old index, so
a failed build leaves it searchable. Text from outside AIDA, raw HTML in
replies included, is shown as written, never rendered. Config files and
bundles from 1.1.x load unchanged; the one new `mcp.json` key,
`wait_on_stop`, is off when absent. The conversation database moves to
schema version 9 (two new empty columns), which older 1.1.x releases still
open.

### Added

- **Rename provider profiles, MCP servers and MCP groups everywhere at once.** **Rename…** in Providers renames a profile together with the workspaces and workflows that use it, the page conversion profile and the profile AIDA starts with; **Rename…** in MCP Servers renames a server together with the pre-approved tool names in workflows and schedules and the tool result limits (`pyirena__fit` becomes `pyirena-mcp__fit`), starting a running server again under the new name. Renaming an MCP group, in Groups… or with `aida mcp group rename`, now also rewrites the workspaces and workflows that use it, which used to be left with no tools. New: `aida mcp server rename`. **Remove…** for a profile or a server first lists what still uses it. See [Providers](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/providers-and-secrets.html#providers-and-secrets-gui) and [MCP servers](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/mcp-servers.html).
- **Two AIDA windows now keep each other's changes, and show them.** Each window takes in config files the other saved within about two seconds (workspaces, notes, quick tasks, providers, MCP servers, knowledge bases, Settings), and applies Settings changes such as the global allowed commands to its running chat. Every save merges with what the other window saved meanwhile, field by field: a configuration dialog no longer refuses to save because the file changed while it was open, quick tasks and skills added in both windows are all kept, and only the same field changed to different values in both asks which to keep (Keep Mine, Keep the Other Window's, or Cancel). Notes typed in both windows at once ask the same way instead of the last save silently winning. See [GUI overview](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/gui-overview.html).
- **Pin and archive conversations.** Right-click one or more conversations in the sidebar → **Pin to Top** lists them under **Pinned**, above the date groups, for work you return to over weeks. **Archive** hides them from the list without deleting anything; **Show archived (N)** under the list shows them dimmed in their usual date group, and a search always includes them. Pinned and archived conversations are never deleted by **Clean Up…**, and `aida conversations list` marks them. Neither changes a conversation's timestamp. The conversation database gains two empty columns (schema version 9); existing conversations are unchanged, and an older AIDA opens the upgraded database as before. See [Pin and archive conversations](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/organizing-conversations.html#pin-and-archive-conversations).
- **The sidebar marks the conversation open in the window** with a bar at the left edge of its row. A new conversation now appears in the list after its first reply, also when automatic titling is off.
- **Confirming an MCP tool shows its arguments as a table.** A tool marked "confirm before run" (for example an EPICS write) is confirmed in a dialog headed by the tool name, with one row per argument and the values in bold, instead of one line of Python dict. Text values are shown without quotes. Deny stays the default. See [Per-tool permissions](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/mcp-servers.html#per-tool-permissions).
- **Add Read-Only Commands…** offers a checklist of commands that only read (`ls *`, `cat *`, `grep *`, `git log *`, `conda list *`, `h5ls *` and others) to add to the allowed commands, from the **Security** section's Add drop-down, the workspace editor and **Settings**.
- **Set a workspace's MCP group from the MCP dialog.** In **MCP Servers… → Groups…**, select a group and click **Use in Workspace…** to make it a workspace's MCP group; only that field is saved, and it applies from the workspace's next conversation. Each group's row also lists the workspaces that use it. See [Groups](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/mcp-servers.html#groups).
- **One-click Anisa MCP setup.** **Add Anisa…** in MCP Servers, `aida mcp add-anisa` and `aida mcp find-anisa` find an installed `anisa-mcp` (in any conda environment or venv) and add it as the server `anisa`, in the groups `pyirena-analysis` and `anisa`, with `ANISA_DATA_ROOT` set to the workspace's first folder (`--data-root` on the command line). The first-run screen's MCP button also adds Anisa when it finds it. See [Anisa and AIDA](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/anisa.html).

### Changed

- **Stop no longer waits for most MCP calls.** A paper search, a pyIrena fit or any other MCP call is left running in the background: the turn ends at once, the server shows *Finishing after Stop* in the MCP Servers section, and how the call ended appears in the status bar and the Log tab. The agent is told the call may still be running. Actions are still waited for: tools marked Confirm before run, and every tool of a server with the new **Wait on Stop** setting (on for the one-click EPICS staff and Matilda setups), since leaving an instrument call running does not stop the instrument. Saving a server's tool permissions no longer drops its timeout. See [Stopping a turn](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/gui-overview.html#stopping-a-turn).
- **An allowed command that names a path outside the workspace's folders asks first.** With `cat *` allowed, `cat notes.txt` still runs without asking, but `cat ~/.ssh/config`, `cat ../other/file` or `grep --file=/etc/passwd` now ask, and the dialog names the path. Words a pattern spells out exactly are still your consent, and such a path is asked about every time, never remembered for the chat. See [The command allowlist](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/safety-and-permissions.html#safety-and-permissions-allowlist).
- **Stop ends a running script or command at once.** Pressing Stop (or `Esc`, or Ctrl-C in `aida chat` on macOS and Linux) while the agent runs `run_python_script` or `run_command` now kills the process and everything it started, records the call as stopped by you and ends the turn, instead of waiting until the script finished or hit its timeout. For MCP calls, see the first entry in this section. See [Stopping a turn](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/gui-overview.html#stopping-a-turn).
- **A knowledge base whose settings changed is rebuilt beside the old index.** When the embedding profile, model, chunk size or overlap changed, Update or Rebuild now builds a complete new index next to the old one and replaces it in one step at the end. A cancelled build, an embedding endpoint that stops answering, or a missing source folder leaves the old index unchanged and searchable, where before the index was emptied first and a failure left it half-built. Open chats keep searching the old index during the build and use the new one afterwards; this also works on Windows, where the index file is open. See [Building the index](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/knowledge-bases.html#knowledge-bases-build).
- **The MCP Servers buttons are grouped.** Instead of one long column, the buttons sit two per row under three headings: *Add a server*, *Selected server* and *All servers*. See [MCP servers](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/mcp-servers.html).
- **Python range aligned with pyIrena, Bernardyn and Anisa:** all four require 3.11+ with no upper bound in `requires-python`; conda environments cap below 3.14. `environment.yml` now asks for `python>=3.11,<3.14` instead of pinning 3.11.
- Docs: Anisa added to the family navbar.

### Fixed

- **Rows of buttons no longer overlap on macOS**, under the conversation list and in MCP Servers. The macOS style reports a button smaller than the raised button drawn, and the rows were spaced by that smaller size.
- **A network share that stops answering no longer freezes the window.** The Folders section checked each folder on the GUI thread after every reply, to mark unreachable ones with ⚠; a hung share could block that check for a long time. The checks now run in the background, one at a time per folder, and the ⚠ follows their answers. See [Workspaces](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workspaces.html).

### Security

- **Text from outside AIDA is shown as written, never as HTML,** in every message box that includes an error, a server or provider reply, a file name or a configured name, in tooltips (conversation titles, paths, skill descriptions, MCP start failures, portability import problems, provider notes), and in the chat header, attachment and artifact names, and the Test on a Page dialog. Qt renders such text as HTML when it contains a tag, so a crafted caption, file name or error message could hide or restyle what a dialog says. 1.1.4 fixed this for confirmations; a new test keeps every message box that interpolates text on the safe path.
- **Raw HTML in chat replies is shown as text, not rendered.** Markdown still renders (headings, lists, tables, code, images), but an HTML tag in a reply, in the Test on a Page preview or in a skill preview now shows as the tag itself, so a reply cannot hide or restyle part of what it says. One visible change: `<sup>`/`<sub>` appear as tags rather than as superscript and subscript.

## [1.1.4] - 2026-12-23

A usability pass over the GUI. The session column is reorganised, with
new Security and Knowledge Bases sections, folder lists with Add and Remove
buttons, a choice of the Python environments found on this computer, and
"Always Allow…" on a command's confirmation. Two AIDA windows can run side
by side and no longer undo each other's saved settings. Matilda's MCP server
can be set up in one step, and knowledge base builds count progress, can be
cancelled and never mix two embedding models. Config files, databases and
bundles from 1.1.x load unchanged. The one new `config.yaml` key,
`dialog_sizes`, is empty when absent. One behaviour change in `confirm` mode:
a command on the allowed commands, run inside the workspace's folders, no
longer asks.

### Added

- **`aida mcp add-matilda` / `find-matilda` configure Matilda's MCP server in one step.** Matilda re-reduces 12-ID-E USAXS/SAXS/WAXS data for a user (another blank, thickness, Qmin or desmearing method; copies only, originals untouched), checks the instrument over EPICS and reads tune-scan verdicts. The command finds `matilda-mcp` (also in its own conda environment), sets the Channel Access gateway (`--epics-addr`) and Matilda's data root (`--data-root`), puts the server in the `matilda`, `pyirena-analysis` and `instrument-status` groups, asks for confirmation before every `matilda_reduce`, and installs Matilda's `matilda-usage` and `usaxs-rereduction` skills from its package (never overwriting a skill you already have). See [Matilda and AIDA](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/matilda.html).
- **File → New Window (Ctrl+Shift+N) opens a second, independent AIDA window.** It starts a new AIDA process with the same Python environment, so two conversations can run side by side without going back to a terminal to start `aida-gui` again. The new window opens at 75% of the screen size, near its top-left corner, and closing it never changes the saved size and position of the first window. Both windows share one `~/.aida`, which already supports several AIDA processes at once (WAL database, config write locks, scheduler lock). See [GUI overview](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/gui-overview.html).
- **AIDA now says so when a model writes its tool call as text instead of making one.** Some model builds (seen with a fine-tuned Inkling 2 Mini GGUF) produce a tool-call format the server does not recognise, so replies like `<|message_model|>search_papers<|content_invoke_tool_json|>{...}` reached the chat, nothing ran, and the turn ended without explanation. AIDA now detects such a reply (tool-call markup or `<|...|>` control tokens that name an offered tool, outside code fences), asks the model once to send the call properly, and otherwise stops the turn with a message saying the model build or its serving is at fault and to try another build or provider. The control tokens are removed from the saved reply so they cannot corrupt later prompts. The tool-call check on the reasoning also now recognises `"args"` and `"input"` keys. See [When the agent stops in the middle of a task](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/context-and-limits.html).

### Changed

- **More command patterns ask before they are allowed, wherever they are typed.** Always Allow… now suggests the exact command, and `program *` warns, also for programs that run other programs or write any file their arguments name (`awk`, `sqlite3`, `make`, `sed`, `curl`, `wget`, `cp`, `ln`, `tar`, `unzip`, `npm run`, `docker run`) and for subcommands that change an environment or a repository (`pip install`, `conda install`, `git config`, `git branch`, `git stash`). The same warning now appears for a pattern typed in the Security section, the workspace editor or Settings, not only in Always Allow…. The safety page now states that an allowed command's arguments are not checked against the allowed folders (`cat *` reads any file). See [Safety and permissions](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/safety-and-permissions.html).
- **The source distribution leaves out the planning notes, talk material and local agent settings**, which made up most of its size.
- **Safety: an allowed command now runs without asking in confirm mode too.** In the default `confirm` mode a command on the allowed commands, run inside the workspace's folders, used to ask anyway, so adding it to the list, or clicking **Always Allow…**, changed nothing. Listing a command is your consent for it in both modes; `confirm` mode still asks before writes, deletes and script runs, and a command outside the folders or matching no pattern still asks in every mode. Headless runs (`aida run`, workflows, schedules) run such a command without `--yes-in-allowed`. See [Safety and permissions](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/safety-and-permissions.html).
- **Browse… for a Python interpreter opens in a useful folder**: that of the interpreter already set, or else that of the Python AIDA runs under. In a conda install every other environment is then two folders up (`envs/<name>/bin/python`), instead of the dialog opening wherever it last was. Applies to the Security section and the workspace editor.
- **The session column is reorganised into Folders, Security, MCP Servers, Knowledge Bases, Skills, Quick Tasks and Workspace Notes.** Folders is now compact: long paths are shortened in the middle (full path in the tooltip), each folder has a small ✕, **Add…** also offers the folders your other workspaces use, and folders dropped from Finder or Explorer are added. Panel buttons are all natural width and right-aligned. The sidecar folder name moved to the workspace editor. See [Workspaces](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workspaces.html).
- **New Security section: safety mode, scripts on or off, the Python interpreter and the allowed commands, all applied to the running chat at once.** The allowed commands are an editable list (Add, double-click to edit, Remove), with the commands allowed in every workspace shown below it. Switching to relaxed mode shows the usual one-time warning first. **Save to Workspace** in Folders or Security saves both.
- **New Knowledge Bases section with Update and Rebuild buttons**, so refreshing an index after adding documents no longer means opening Configure → Knowledge Bases…. Rebuild asks first. See [Knowledge bases](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/knowledge-bases.html).
- **A collapsed section shows a one-line summary after its title**, such as "Folders — 2 source · target results" or "MCP Servers — 1 of 8 running".
- **"Always Allow…" on a command's confirmation adds it to the workspace's allowed commands.** It suggests an editable pattern (`git log --oneline -5` becomes `git log *`), applies it to the running chat and saves that one pattern to the workspace at once. For shells, interpreters, programs that run other programs and programs that delete (`bash`, `python`, `sudo`, `rm`, `find`, `conda run`, `uv run`, `git clean`), the suggestion is the exact command, and widening such a pattern with `*` asks first, saying what it would allow. See [Safety and permissions](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/safety-and-permissions.html).
- **While a session starts, the status bar names the MCP server it is waiting for**, with a seconds counter ("waiting for MCP server Paperpeel-arXiv… 12 s"), and the MCP Servers section shows that server as starting. A server that never answers used to leave only "Starting session…" for up to 30 seconds. See [GUI overview](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/gui-overview.html).
- **◀ / ▶ buttons on the edges of the main window hide and show the conversations list and the session panels.** Dragging an edge still works; the buttons are for anyone who never found the drag, and they stay at the window edge when a column is hidden, so one click brings it back. See [GUI overview](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/gui-overview.html).
- **Folder lists in the configuration dialogs have Add and Remove buttons.** A workspace's source folders, a knowledge base's sources (folders and individual files) and Settings' global allowed folders used to be plain text boxes with one path per line. They are now lists with **Add Folder…** (and **Add Files…** for knowledge bases), **Type a Path** and **Remove**; folders dropped from Finder or Explorer are added, and pasting adds one row per line. See [Workspaces](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workspaces.html).
- **Configuration dialogs open larger, and at the size you last left them.** The Workspaces, MCP Servers, Providers, Knowledge Bases, Workflows, Schedules and Settings dialogs and their forms remember their size in `config.yaml` (`dialog_sizes`); a size saved on a large monitor is shrunk to fit a smaller one. Setup export leaves these sizes out, like the window position.
- **Dialog fields now widen with the dialog on macOS.** Text fields in the Workspace, MCP server, provider, knowledge base, Settings and other forms used to keep a fixed width however large the dialog was made, so a long path never fitted; they now stretch, as they already did on Windows and Linux.
- **Lists of providers, MCP servers, workspaces, knowledge bases, workflows and schedules sort alphabetically regardless of capital letters**, so `Paperpeel-arXiv` sits between `matilda` and `pyirena` instead of before every lowercase name.
- **An MCP server that is starting is shown ticked and greyed out in the MCP Servers panel, with "Starting: name N s" below the checkboxes**, instead of its box going blank for up to 30 seconds as if the start had been refused. A server ticked while the chat itself is still starting waits for it, then joins that chat. A server whose last start failed is shown in red (a lighter red on a dark theme), with the error as its tooltip. A name too long for the column is shortened in the middle. See [GUI overview](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/gui-overview.html).
- **A shell command's confirmation shows the command in fixed-width type, the folder it runs in and why it asks**, on lines of their own, with shorter buttons: **Deny**, **Allow**, **Allow in This Folder** (every command in that folder until the chat ends, as its tooltip says) and **Always Allow…**. Always Allow… is no longer offered for a command run outside the workspace's folders, where a saved pattern would not stop the question. See [Safety and permissions](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/safety-and-permissions.html).
- **The safety modes are called "Ask before changes (confirm)" and "Work without asking (relaxed)"** in the Security section, the workspace editor and Settings, and the status bar shows a **Work without asking (relaxed)** badge while relaxed mode is on; click it to open the Security section. `workspaces.yaml` and `config.yaml` keep `confirm` and `relaxed`. See [Safety and permissions](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/safety-and-permissions.html).
- **The Python interpreter fields list the Python environments found on this computer and have a Test button.** **Choose ▼** opens a menu with AIDA's own Python, the conda base and every conda environment (also those in `~/.conda/environments.txt`), and **Browse for a File…** last for any other Python; **Test** shows the Python version and whether pyIrena imports there. In the Security section and the workspace editor. See [Workspaces](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workspaces.html).
- **A knowledge base build counts the files it has done ("12 of 340 files") and can be cancelled.** Cancel stops at once and the file being embedded is not kept; the files already indexed stay indexed and the next Update carries on from there. See [Knowledge bases](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/knowledge-bases.html).
- **A new install starts with the Security, Skills and Workspace Notes sections collapsed**, since all seven open do not fit even a tall window; their one-line summaries say enough. An existing `config.yaml` keeps its own choice.
- **Right-click a folder in the Folders section to open it in Finder or Explorer, or copy its path**, and a folder that cannot be reached now (an unmounted drive, a typo) is marked ⚠. See [Workspaces](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workspaces.html).
- **Right-click an MCP server in the MCP Servers section for Restart, Show Error…, Show Log… and Copy Error.** Show Log… opens the MCP Servers dialog on that server's tool-call log. See [GUI overview](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/gui-overview.html).
- **New application icon: a spark on a scattering curve.** It is part of one family with pyIrena, Matilda, Anisa, Bernardyn and AIDA: the same tile shape and line weight, a colour per tool. The 1024 px PNG replaces the old blue "A" in `src/aida/ui/qt/resources/app_icon.png`; the source SVG, `.icns` and `.ico` are in `icons/`.

### Fixed


- **A configuration dialog no longer undoes what another AIDA window saved.** Workspaces…, MCP Servers…, Providers…, Knowledge Bases… and Schedules… now start from the files as saved when they open, not from the copy this window loaded at startup; Workspaces… writes only the fields you changed, and Remove deletes just that workspace. Settings saves only the fields changed in it, keeps another window's additions to the allowed folders and commands, and is no longer refused as "changed by another AIDA window" when this window saved its own last workspace meanwhile. Before, a workspace switched to `confirm` in one window could go back to `relaxed` after an edit in the other. See [GUI overview](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/gui-overview.html).
- **A confirmation shows the tool's arguments exactly as sent.** The text was rendered as HTML, so an argument holding a tag (from a document or web page the model read) could hide the rest, for example the PV name and value of an instrument write. Tool names on the MCP Tools tab, the collapsed tool-call rows, error and startup banners, and MCP, provider and folder messages are shown as plain text too.
- **Quitting AIDA ends a running script and everything it started.** The script used to keep running after the window closed, with nothing in AIDA able to stop it.
- **Update or Rebuild no longer empties a knowledge base when the embedding endpoint is down.** After a change of embedding profile, model or chunk settings, AIDA now embeds one test text before clearing the index; if the endpoint does not answer, the build fails and the index is left as it was. See [Knowledge bases](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/knowledge-bases.html).
- **The Knowledge Bases… dialog shows only the progress of the build it started, and has a Cancel button.** A build started from the main window's panel no longer shows its count under the dialog's "Updating …" line.
- **The Folders and Security sections are disabled while a new chat starts**, so an edit made then is not silently replaced by the workspace's saved values when the chat is ready.
- **The Python environments menu lists both conda base and a venv made from it.** A venv's `python` links to the Python it was made from, and the two were taken for one environment.
- **File → New Window no longer imports modules from the current folder**, where a file such as `yaml.py` in a data folder replaced the real module.
- **Dragging a column in a New Window no longer changes the first window's saved column widths**, as closing it already did not.
- **On Windows, a folder added by dropping it or with Add Folder… / Browse is saved with backslashes** (`C:\data`), like a typed one. Qt hands these paths back with `/`, so the same folder could be listed twice and did not match the one saved in a workspace.
- **Save to Workspace no longer restores settings changed in another window.** It wrote all six Folders and Security settings as this window last saw them, so saving a folder from a window opened in relaxed mode with scripts on turned both back on after another window had turned them off. It now writes only the settings changed in this window, takes in the rest as saved (and applies them to the running chat), combines edits to the folder list and allowed commands made in both places, and asks only about a setting changed to different values in both. See [Workspaces](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workspaces.html).
- **Closing Configure → Workspaces… without changes no longer asks about a conflict.** An unsaved folder in the session column was taken for a change made in the editor. Now only a setting both changed differently is asked about, and the rest of both sides' changes is kept.
- **A knowledge base index never mixes two embedding models.** After switching the embedding profile (or its model, or the chunk settings), a cancelled or partly failed rebuild left vectors from both models, which Update could not repair and which made queries fail or rank by meaningless scores. The index is now cleared first when those settings changed, and Update finishes a cancelled pass; a query against an index built by another model asks for a rebuild. See [Knowledge bases](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/knowledge-bases.html).
- **Removing a source from a knowledge base removes its files from the index.** They used to stay searchable as "not re-checked". Files under a source that is still configured but unreachable (an unplugged drive) are still kept.
- **A subfolder AIDA may not list no longer has its files removed from the index.** Its files are kept, and the folder is named in a warning.
- **A file edited while it is being embedded is indexed again on the next Update**, instead of keeping the old text under the new modification time.
- **A knowledge base is never built twice at once.** A second click, or Update in the session column while Knowledge Bases… was building it, started a second build that Cancel could not stop. The second request is now refused with a message, and a cancelled build must finish before the next one starts.
- **The scheduler's "run anyway after" cap now applies to an interval schedule that has never run.** Its wait was counted from each poll, so a draft left in the input box could hold it back indefinitely. See [Workflows](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workflows.html).
- **The status bar no longer says "Click Save to Workspace" after a change that is already saved** (taken in from Save to Workspace or the workspace editor).
- **Saving notes, quick tasks or skills no longer saves unsaved Folders and Security changes, and no longer undoes changes made in Configure → Workspaces….** Each section now writes only its own part of the workspace, on top of what `workspaces.yaml` holds, and a new chat starts from the saved workspace. Before, typing a note after switching to relaxed mode saved relaxed mode, and an edit to the active workspace in the Workspaces dialog was overwritten by the next note. Changes made in that dialog now show in the session column and apply to the running chat; New Chat and switching workspace say when unsaved changes will be discarded. See [Workspaces](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workspaces.html).
- **Settings → OK is saved again after the dialog was resized**, and one AIDA window no longer overwrites settings saved in another. Column widths, dialog sizes, collapsed sections and the last workspace are each written as single fields of `config.yaml`, instead of the window's whole, possibly older, copy.
- **Allowed commands changed in Settings apply to the running chat** and to the Security section's "Also allowed in every workspace" line, like Settings' allowed folders.
- **Closing AIDA or starting a new chat while an MCP server is still starting no longer leaves that server running.** Stopping a server whose name has a dot or a space (`paper.search`) now also removes its tools from the chat.
- **Quoted and `~` paths work in more places**: a quoted Python path in the Security section and quoted folders in Settings are cleaned like the workspace form's, and `run_python_script` expands `~` in the interpreter path.
- **A knowledge base build whose index file cannot be opened now reports the error** instead of leaving Update and Rebuild disabled, and a build started from the panel still reports when you start a new chat during it.
- **Folder lists take only folders when files are dropped on them**, except a knowledge base's sources, which also take files.
- **The ◀ / ▶ column buttons and each source folder's ✕ have names a screen reader can announce** ("Hide the conversations list", "Remove source folder …").
- **Allowed commands and the Python interpreter edited in the Folders panel now apply to the running chat** and mark the workspace as unsaved, like folder edits. Before, the chat kept asking to confirm a command you had just allowed, and nothing reminded you to click Save to Workspace, so the edit was easy to lose. See [Workspaces](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workspaces.html).
- **Ticking an MCP server twice, or unticking it while it starts, no longer starts a second copy of it.** A stop during a start now waits for the start and then stops the server, instead of leaving it running.
- **Folder paths pasted into the workspace form now work.** A path copied on macOS can come with shell escapes (`Mobile\ Documents/iCloud\~md\~obsidian`), and Windows Explorer's "Copy as path" wraps it in quotes. The Workspaces form saved such text unchanged, so the folder was reported as "not currently reachable" even though it exists. AIDA now removes quotes, shell escapes and a `file://` prefix from the source and target folders, the Python interpreter and the scripting folders, in the GUI and in `aida workspace new`/`edit`; knowledge-base source folders get the same clean-up. For a workspace saved with such a path, the warning now names the cleaned path; open it with **Edit…** and press OK to fix it. See [Workspaces](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workspaces.html).
- **A workspace with a long system prompt now starts.** A prompt longer than 255 characters on one line, with no `/`, failed the check for whether the prompt names a file ("File name too long"), and the session never started. Such text is now used as the prompt, as shorter text always was.
- **A session that fails to start now says why.** An unexpected startup error used to leave the GUI on "Starting session…" with nothing in the log, and New Chat then reopened the previous workspace. It now shows the "Could Not Start Session" dialog and writes the traceback to `aida.log`.

## [1.1.3] - 2026-11-26

AIDA notices when a long agent run goes in circles and asks the model to
change approach, and a scanned-page conversion can be tested from
Settings, figures included. Config files, databases and bundles from 1.1.x
load unchanged; the one new `config.yaml` key, `loop_nudge_threshold`,
defaults to 3 when absent.

### Added

- **AIDA notices when the agent goes in circles.** On long runs a model
  can keep working without progress: rerunning the same call, hitting the
  same error with one variant after another, or writing `fit_v2.py`,
  `fit_fixed.py`, `fit_final.py` instead of editing one script. AIDA now
  watches each turn for three signs (the same call with the same result
  three times, ignoring run times and timestamps; the same error from one
  tool three times; three new scripts that are close copies of one already
  written) and sends a message asking the model to say what it has
  established and change approach, or to stop and say what blocks it. At
  most three per turn, shown in the chat as "sent automatically by AIDA".
  Set the count in Settings (**Nudge when going in circles after**) or with
  `loop_nudge_threshold` in `config.yaml` (default 3, 0 is off). See
  [When the agent goes in circles](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/context-and-limits.html#context-and-limits-loops).
- **Settings → Documents → Test on a page…** converts one page of a PDF
  you choose with the OCR settings shown in the dialog, saved or not, and
  shows the result beside the rendered page, as Markdown and as a preview,
  with the model used and the time taken. A Figures tab shows the figures
  a chat would extract from the page; when they pair with the Markdown's
  image placeholders, the preview shows them in place. The same check as
  `aida documents convert FILE --pages N`, without the command line. See
  [Checking that it works](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/documents.html#documents-checking).

### Changed

- **Settings changes to "Nudge the agent when it stalls mid-task" apply to
  the open chat** right away, instead of from the next session.
- **The toolbar's New Chat and Code Editor controls look like buttons.**
  They were toolbar `QAction`s, which Qt renders as flat `QToolButton`s —
  unlike the raised, pyIrena-style `Documentation` button beside them. They
  are now real `QPushButton`s with the same raised look, tooltips, and
  behavior; `Ctrl+N` still starts a new chat. All three toolbar buttons
  (New Chat, Code Editor, Documentation) share the same fixed width, so
  they read as a matched set.

## [1.1.2] - 2026-11-23

Long agent runs that no longer run out of context or stop silently,
scanned pages and image-only equations in PDFs read by a vision model
(replacing Mistral OCR), long PDFs read in parts, and raised buttons
shared with pyIrena. Config files, databases and bundles from 1.1.x load
unchanged, and neither database schema changes; a workspace's `use_ocr`
setting is ignored and dropped when the file is next saved.

### Changed

- **Buttons look like buttons.** Push buttons are drawn raised (gradient
  face, bevel, sunken when pressed), with the same look and colour meaning
  as pyIrena, Matilda, Bernardyn and DataReporter. Stop stays the one red
  action button; Documentation stays red (help). Collapsible headers and
  link-style buttons are unchanged, and plain buttons switch to a dark face
  when the system is in dark mode. `ui/qt/raised_buttons.py` is a vendored
  copy of pyIrena's; do not edit it here, refresh it with
  `pyirena/scripts/sync_raised_buttons.py`.

### Fixed

- **Long PDFs no longer stop without a word.** A PDF longer than the
  100,000-character read limit (about 15 to 20 two-column pages) was cut
  mid-sentence, and the note saying so was cut with it. So the agent
  believed it had the whole paper and never saw the conclusions. The text
  now ends with the page where it stops and the `offset` that `read_file`
  continues from.
- **Equations drawn as images are recovered.** In many typeset papers
  each display equation is an image or drawn lines, so the agent saw only
  "(1)", "(2)" and the "where …" text after them. Such pages are now
  converted by the vision model like scanned pages (formulas come back as
  LaTeX), and the plain text names the missing equations. See
  [Scanned PDFs](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/documents.html#scanned-pdfs).
- **No traceback after a thinking model's reply.** With a local thinking
  model (Ollama), `aida documents convert` and other commands could print
  "generator didn't stop after athrow()" tracebacks when they finished. It
  came from the OpenAI SDK leaving a finished stream half-closed and was
  harmless; AIDA now closes the stream itself and logs the leftover report
  at debug level instead of printing it.
- **The agent can find a file you attached.** Attached files are copied
  into the conversation's folder, but the agent was never told where, and
  reading that folder needed your approval. So when it wanted more than
  the text in the message (other pages, scanned pages, figures), it went
  looking for the original outside your allowed folders. The copy is now
  made before the message is sent, the message gives its path, and the
  agent may read that folder without asking. Writing there, or running an
  attached script, still asks first. See
  [Attached documents](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/documents.html).
- **Long agent runs no longer run out of context.** A single request that
  makes hundreds of tool calls (reviewing a folder of proposals, say)
  could grow past the model's window, and neither automatic compaction
  nor File ▸ Compact Conversation helped, because both could only remove
  whole turns and always kept the last four. Old tool results are now
  replaced by a short note before any turn is summarized, inside the
  current turn too, with no model call; the database and the Markdown
  record keep the full text. If that is not enough, compaction now goes
  down to keeping only the current turn. See
  [Compaction](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/context-and-limits.html#context-and-limits-compaction).
- **The compaction summary is no longer summarized again on every
  request.** Once only the summary was left to remove, every request
  re-summarized it (about 30 times in a row in one log), losing detail
  each time and never getting under budget. A later compaction now merges
  the previous summary and the newly removed turns into one summary.
- **The summary request fits in the window.** Tool results in it are cut
  to their first and last 1,500 characters, and a long transcript is
  summarized in pieces. On smaller windows the single oversized request
  used to fail, and the turns were dropped without a summary.
- **A reply cut off at the output limit no longer ends a long task
  silently.** When a reply hits `max_tokens` before making a tool call
  (reasoning models spend part of that limit thinking), AIDA asks the
  model to continue in smaller steps, once per turn; a second cut-off
  stops the turn with an error that says to raise `max_tokens`. See
  [When the agent stops in the middle of a task](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/context-and-limits.html#context-and-limits-stops).
- **`run_command` refuses shell syntax instead of silently doing
  nothing.** It has no shell, but its description said "shell command", so
  models wrote `cd folder && …`, which ran `/usr/bin/cd`, exited 0 and did
  nothing. A command with `&&`, `|`, `;`, redirection, substitution or a
  shell keyword is now refused before anything runs, with a message saying
  what to do instead, and the description says "one program and its
  arguments, no shell".
- **A garbled tool name gets a useful reply.** A call to `edit_file=path`
  or a misspelled tool now names the likely tool and its required
  arguments instead of a bare "Unknown tool"; the call is not run.
- **`search_text` accepts a single file** as well as a folder. Passing a
  file was the most common tool error in long runs ("Not a directory").
- **`run_python_script` on a script that doesn't exist yet** now says to
  write it first, in a separate step, instead of only "Not a file".

### Added

- **One very large tool result is saved to a file instead of filling the
  context.** A result longer than about 5 % of the history budget (at
  least 8,000, at most 100,000 characters), from any tool including MCP
  servers, is saved in full under `tool-results/` in the scratch folder;
  the model gets its start and end plus the path. The chat still shows
  the whole result.
- **Automatic "continue" when the agent stalls mid-task.** A short reply
  right after tool work that makes no tool call gets one automatic message
  to continue, at most twice per turn, shown in the chat as sent by AIDA.
  It is recognised by its shape (a short reply behind long hidden
  reasoning, as in both measured stalls) or, for models that send no
  reasoning, by phrasing ("Writing the dossier now."). Questions and
  closing offers are left alone. When the reasoning contains a tool call
  that was never sent, the message asks the model to send it. New setting
  `auto_continue_on_stall` (default on, also a Settings checkbox).
- **Web results are held to a fixed size** in the conversation, whatever
  the window, with the full result saved to scratch: 10,000 characters for
  a search, 15,000 for a fetched or extracted page. In one long research
  session web searches were more than half of all context. New
  `config.yaml` setting `tool_result_char_caps` sets limits by tool-name
  pattern for any tool.
- **The log says why each turn ended**: stop reason, reply and output
  token sizes, and how much reasoning the model produced (counted, not
  stored). A short reply after tool work also logs the end of the
  reasoning, so an unexpected stop can be explained rather than guessed.
- **Scanned PDF pages are read by a model with vision.** Pages with no
  text layer are rendered and converted to Markdown (equations as LaTeX,
  tables as Markdown) by a dedicated OCR profile if one is set, otherwise
  by the chat model when its profile has vision. On a mixed PDF only the
  scanned pages are converted, and `read_file` takes `ocr: true` to
  convert every page of a PDF with a garbled text layer. Without a model
  that can see, the agent is told which pages are unread, why, and what to
  change. Converted pages are cached. Pages go where the chat already
  goes; only an OCR profile on a different remote server asks first. A
  thinking OCR model that puts the page into its reasoning and returns an
  empty reply (LightOnOCR-3 on Ollama does) is asked again with reasoning
  off. New settings `ocr_backend` and `ocr_profile` (Settings, Documents). See
  [Scanned PDFs](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/documents.html#scanned-pdfs).
- **Better figure captions on multi-column PDFs, with no upload service.**
  Pages where the built-in extractor's caption pairing is uncertain are
  converted by the same vision route and re-captioned in reading order.
- **`aida documents convert FILE`** shows which model would convert a PDF's
  scanned pages, converts them (or `--pages`, `--all`) and prints the
  Markdown; `aida doctor` reports the route for the active workspace.
- **`read_file` takes `offset` and `length`** (in characters) to read a
  long file in parts, and a truncated read says where to continue.
- **A warning when the conversation can't be compacted further** (the
  current turn alone is over budget): a banner in the GUI chat and a
  `[context]` line in the CLI, instead of only the provider's length error.
  Each compaction also leaves a quiet one-line note in the GUI chat
  where it happened ("Context reduced: shortened 34 old tool results
  (~780,412 → ~606,003 tokens)"), instead of only an 8-second status-bar
  message; the CLI prints the same line.
- **`aida doctor` notes a large `max_tokens`**: more than 15 % of a
  profile's `context_window` reserved for each reply, which comes out of
  the room for history. The docs now say that `context_window` must match
  the context size the server was started with.

### Removed

- **Mistral OCR.** Its free tier is no longer usable from AIDA, and it
  uploaded documents to a third party. Scanned pages and multi-column
  captions are now handled by a vision model through the providers you
  already use (see Added). A workspace's `use_ocr` setting is ignored and
  dropped when the file is next saved; a stored Mistral key is no longer
  read (delete the `mistral-ocr` keychain entry if you like). The `ocr`
  extra is now empty and kept only so existing install commands work;
  `aida documents verify-ocr` is gone.

### Documentation

- **Local OCR model.** The documents guide recommends the 1B LightOnOCR-3 model.
  The 4B model needs about 12 GB of memory while it runs, which slows a
  machine that is also running a local chat model to a crawl.

- **Screenshots in the manual.** The
  [GUI overview](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/gui-overview.html)
  is now a window tour: an annotated screenshot of the main window with a
  numbered legend. The screenshots are generated by
  `scripts/make_doc_screenshots.py` (see `CONTRIBUTING.md`).

## [1.1.1] - 2026-11-16

Documentation release: the manual now lives on Read the Docs, and this is
the first release to publish a `stable` version of it. No config,
database or bundle format changes from 1.1.0; files from 1.1.0 load unchanged.

### Changed

- **The documentation moved to Read the Docs**, at
  <https://jilavsky-docs.readthedocs.io/projects/aida/>, as part of the
  family site with pyIrena and Bernardyn. The pages are the same, now
  grouped into Getting started, How-to guides and Reference, with search.
  The **Documentation** button and Help ▸ Documentation open it (the
  `stable` version for a release, `latest` for a development version)
  instead of the `docs/` folder on GitHub.

## [1.1.0] - 2026-11-13

Repeating workflow steps for long unattended batch jobs, provider retries
for a busy Argo proxy, skills that carry their own scripts, much faster
knowledge-base retrieval, and the fixes from the November 2026 code review
(recorded in [`planning/completed/COMPLETED.md`](https://github.com/jilavsky/aida/blob/main/planning/completed/COMPLETED.md) §13). Config
files, databases and bundles from 1.0.x load unchanged, and neither
database schema changes.

### Added

- **Workflow steps can repeat, for long batch jobs that run unattended.**
  A step with `repeat_until: "scan.done"` is sent again and again until the
  agent writes that file in the target folder (at most `max_passes` times,
  default 20). Each pass starts with a cleared context in the same
  conversation and keeps the same MCP servers, so a job tracked in a state
  file, such as a 13-batch citation watch, no longer fills the context
  window or needs someone to restart it. The run stops at a failed pass,
  after `max_passes`, or if the marker is left over from an earlier run.
  The GUI step editor has matching fields, `aida workflow show`/`validate`
  know about them, and the run manifest records each step's passes.
  Workflows without these fields load, run and save exactly as before. See
  [`docs/guides/workflows.md`](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/workflows.html#repeating-steps--long-batch-jobs-that-run-unattended).
- **AIDA now retries a busy or flaky AI provider instead of failing the
  turn.** When the ANL Argo proxy is overloaded it answers with an error
  inside an otherwise successful response — a bare "unexpected provider
  error", or an upstream "Permission ... denied on resource ..." that is
  gone seconds later. The `anthropic`/`openai` SDKs' built-in retry only
  looks at HTTP status codes, so it never saw these, and every one ended
  the turn. A transient failure (busy, overloaded, rate-limited,
  unreachable, Argo's permission-denied relay) that happens before any of
  the reply is shown is now resent up to 5 times with exponential backoff
  (~2, 4, 8, 16 s, jittered); the status bar (or the CLI) says
  "Provider busy … retrying in N s (attempt 2 of 5)", and Stop still ends
  the wait at once. Errors that a resend cannot fix — bad credentials, a
  missing model, an invalid or over-long request — are reported
  immediately as before, and a reply that already started streaming is
  never replayed. Context compaction gets a shorter budget (3 tries). See
  `aida.providers.retry`; Argo support's guidance is that clients should
  retry these errors.
- **Skills can ship their own scripts and reference files.** A folder
  skill (`~/.aida/skills/<name>/SKILL.md` plus anything next to it) can
  name its files as `{skill_dir}/scripts/...`; AIDA fills in the real path
  on each machine and tells the model which files the skill carries. The
  agent reads them and runs the scripts without the skills folder being an
  allowed folder (scripts follow the workspace's safety mode, and run in
  the target folder so outputs land with your results), but any write or
  delete in the skills folder always asks. Export/import and skill
  installation now carry the whole folder, scripts included. New guide:
  [`docs/guides/skills.md`](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/skills.html).
- **Knowledge-base retrieval is about 10–100× faster.** Vectors are loaded
  once per chat and normalised, scoring runs off the event loop, and
  several knowledge bases are queried at once. At about 12,000 chunks a
  turn's retrieval drops from about 2.4 s to about 0.03 s in pure Python,
  or a few milliseconds when NumPy is installed (used if present, never
  required).
- **The input is free as soon as the answer is complete.** In the GUI the
  conversation title is now generated after the turn; a message sent
  meanwhile waits for it.
- **Startup warnings are shown in the GUI.** A skipped knowledge base, an
  MCP server that failed to start, or more tools than the provider accepts
  now appear as a notice in the chat instead of only on a console nobody
  sees.
- **Scheduler problems are visible.** A red "⚠ Scheduler problem" button
  in the status bar (and a banner in the Schedules dialog) appears while
  the scheduler cannot poll, and clears itself.
- **Conversation search no longer stutters.** The sidebar's message search
  runs once you pause typing and looks only at your messages and the
  agent's replies, not tool output.
- **A `science` extra for the agent's scripts.**
  `pip install "aida-workbench[science]"` adds numpy, matplotlib and h5py,
  and the conda `environment.yml` now includes them. AIDA itself doesn't
  use them; scripts the agent runs do. When they are installed in AIDA's
  Python, the `run_python_script` tool tells the model they are available.
  Scripts now run with `MPLBACKEND=Agg` (unless you set a backend), so a
  `plt.show()` returns at once instead of waiting until the timeout.

### Changed

- **Minimum SDK versions raised** to `openai>=1.55.3` and
  `anthropic>=0.41`. Older releases fail with the httpx version that the
  MCP SDK installs, so the old floors only looked supported. A new CI job
  tests the declared minimums, and a Python 3.12 leg covers the version
  the package metadata already claimed.

### Fixed

- **New Chat no longer picks up the end of the previous reply.** Pressing
  New Chat (or switching workspace, or resuming a conversation) while an
  answer was still arriving could put the last fragment of that answer into
  the new, empty chat. Events already on their way from the old chat are now
  dropped once it is closed.
- **Changing the globally allowed folders in Settings now applies to the
  open chat.** Previously the running chat kept the folder access it was
  started with, so a folder just added to the global list still asked for
  permission on every access (subfolders included) until a new chat was
  started, while other settings from the same dialog applied immediately.
  The open chat's allowed folders and the folder list in its instructions
  are now rebuilt on OK, the agent is told about the change on its next
  turn, and this works for chats without a workspace too.
- **Long turns are saved completely again.** When the conversation was
  trimmed or compacted in the middle of a turn (typical of long pyIrena
  analyses), the rest of that turn, including the tool result and the final
  answer, was kept in memory only: missing from `aida.db`, from the
  Markdown record and from the conversation when resumed.
- **A locked or unreachable transcript file no longer blocks the chat.** If
  the `.md` record could not be written (open in another program on
  Windows, held by a sync client, a records folder on a dropped share),
  every message failed before the model was called. The write is now
  retried later and the turn goes ahead; the database copy was never at
  risk.
- **The scheduler keeps running after an unexpected error.** One failing
  run (an unreachable target folder, a `{}` or stray brace in a workflow
  prompt, a syntax error in a workflow file) stopped all scheduled runs for
  the rest of the session, and the run was not recorded, so it fired again
  at the next start. It is now recorded as failed and the scheduler goes on
  polling. Workflow prompts with stray braces get a message explaining
  `{{` and `}}`.
- **Pressing Stop after an answer no longer cancels the next message.** A
  Stop that arrived while the conversation title was being generated (or
  just as a turn ended) made the next message return "cancelled" at once.
- **A typo in a config file gives a clear message.** A YAML or JSON syntax
  error, or a wrong structure (a list where a mapping belongs, a `null`
  entry), used to give a traceback from every command, and on Windows
  `aida-gui` failed to start with no message at all. AIDA now names the
  file and line: in a dialog for `aida-gui`, on the terminal for `aida`,
  and as a failed check in `aida doctor`.
- **`"false"` from a local model now means false.** Native tools (file
  writes, script runs) now get their arguments repaired against the tool's
  schema the way MCP tools already did, so `overwrite: "false"` no longer
  overwrites a file, and a single string passed as a script's `args` is one
  argument rather than a list of characters.
- **A crashed MCP server is noticed.** If a server's process exits, the
  next tool call says so and explains how to restart it (MCP Servers →
  Restart), and the server shows as stopped. Before, every later call
  failed with a generic "call failed" and the server still showed as
  running.
- **Database upgrades are safe when two AIDA windows start together.**
  Each schema migration and its version bump now run in one transaction,
  so two processes upgrading the same `~/.aida` can no longer collide on
  "duplicate column", and a crash mid-upgrade rolls back cleanly. A
  database written by a newer AIDA is opened with a logged warning.
- **One MCP server failing to start or stop no longer affects the
  others.** An unexpected error while starting a server is reported for
  that server alone, and closing a chat stops every server even if one
  fails to stop.
- Smaller fixes: the per-server MCP call log is capped at 200 entries and
  large structured results are truncated in it; scripts no longer inherit
  stdin (which competed with the `aida chat` prompt); oversized MCP results
  from tools with `/` or `:` in their name are spilled to a valid file name
  instead of being lost; workflow manifests and `expect_files` checks use
  the `{user}`-expanded target folder; closing a chat closes the knowledge
  bases and database even if closing the provider fails; and
  `allowed_folders: /one/path` in `config.yaml` is read as a one-item list
  instead of being ignored.

## [1.0.1] - 2026-11-02

A small feature release on top of 1.0.0: one-click setup for Bernardyn's
plotting tools, and a Windows fix for finding MCP servers installed in
other conda environments.

### Added

- **One-click Bernardyn MCP setup**, the counterpart to `add-pyirena` for
  [Bernardyn](https://github.com/jilavsky/Bernardyn)'s five
  publication-figure tools: `aida mcp add-bernardyn` / `aida mcp
  find-bernardyn`, an **Add Bernardyn…** button in the MCP management
  dialog, and — on the first-run onboarding screen — a single button that
  adds whichever of pyIrena and Bernardyn it detected ("Add pyIrena +
  Bernardyn MCP Tools…"), each still confirming separately before
  anything is written. Detection reuses the existing sibling-conda-env
  search, so Bernardyn in its own environment (the recommended layout, as
  it pins PySide6 differently from AIDA) is found without configuration.
  The server lands in **both** `pyirena-analysis` and `bernardyn-plots`:
  five tools is ~700 tokens of schema against pyirena-mcp's ~10,200, so
  an analysis workspace gets plotting without a second setup step, while
  a figure-only workspace can take the plotting group alone. `--data-root`
  / `--output-root` set `BERNARDYN_DATA_ROOT` / `BERNARDYN_OUTPUT_ROOT`;
  the GUI button suggests the active workspace's source and target
  folders. See [`docs/guides/bernardyn.md`](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/bernardyn.html).

- **`env_discovery.launch_path`** — the cross-environment `PATH` snapshot
  that has been part of `add-pyirena` since 0.1.0b6, generalized so every
  preset can use it. Without it, a server launched from another conda
  environment cannot find its own shared libraries; on Windows that kills
  CPython at import with exit 127 and no traceback, surfacing only as
  "Connection closed". Bernardyn is especially exposed (numpy, h5py,
  PySide6, PyOpenGL are all extension modules), so its setup writes the
  snapshot too. `pyirena_setup` keeps its own tested copy unchanged.

### Fixed

- **Sibling conda environments are found on Windows** when Miniforge,
  Miniconda or Mambaforge is installed under `%LOCALAPPDATA%` (the
  installers' usual per-user location) rather than directly under
  `%USERPROFILE%`. AIDA launched from a shortcut has neither an activated
  shell `PATH` nor a useful `CONDA_PREFIX`, so `add-pyirena` /
  `add-bernardyn` detection previously came up empty. The search roots
  are also de-duplicated, keeping their order.

## [1.0.0] - 2026-10-16

**AIDA is 1.0.** All ten phases of the original plan are delivered and in
daily use at APS beamlines 12-ID/9-ID; the config formats and CLI commands
are now stable, and a breaking change to either means a new major version.
Nothing in this release is a new subsystem — it is the round that closed
the last rough edges and the review that confirmed there was no missing
feature left. What that review found, and what is still open (manual
acceptance checks that need a real beamline, a conda-forge decision, full
backup and restore), is in [`TODO.md`](https://github.com/jilavsky/aida/blob/main/TODO.md). The six weeks of work
between 0.1.0b1 and here are written up in
[`planning/completed/COMPLETED.md`](https://github.com/jilavsky/aida/blob/main/planning/completed/COMPLETED.md) §12.

### Added

- **`aida --version`.** The first question on every bug report, and there
  was no way to answer it from the CLI. `-V` works too, and both are
  handled before the config is loaded, so they still answer when a broken
  `config.yaml` is the thing you are trying to report.

- **`aida doctor` says which AIDA produced the report**, as its first
  line. The report is what gets pasted into an issue; it used to open
  with the Python version and leave the AIDA version to be asked for.

- **Skills panel in the right column.** Every skill in the skills folder
  has a checkbox; ticking or unticking applies to the running chat
  immediately (system message rebuilt, one notice on the next turn telling
  the model what changed), so one conversation can move from summarizing a
  paper to reviewing it without competing playbooks loaded at once.
  "Reload" picks up new or edited skill files; "Save to Workspace" keeps
  the selection for future chats. The selection itself isn't stored with
  the conversation — a resumed chat starts from the workspace's skills.

- **Conversations name themselves, and the name is visible while you
  chat.** User report: "unless user renames the chat, the chat name is
  start of the user question — rarely useful ... we need some kind of
  flexible chat title, which will be displayed during the chat already."
  A conversation is still named after your first line the moment you send
  it, but once the first reply lands the model replaces that with a short
  name drawn from what the conversation is actually about. The name is
  re-checked every five turns, with the model shown the current title and
  asked to keep it unless the subject has clearly moved on — so a
  conversation that wanders stops carrying the old name, and one that does
  not is left alone. It costs one small call on the profile the
  conversation is already using; `auto_title_conversations` and
  `auto_title_interval_turns` (Settings, or `config.yaml`) turn it off or
  change the cadence.

  The name now appears above the transcript, with the workspace, profile
  and user label under it. Click the ✎ there — or use the sidebar's
  **Rename…**, or `aida conversations rename` — to name it yourself, which
  switches automatic naming off for that conversation permanently. See
  [`docs/guides/organizing-conversations.md`](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/organizing-conversations.html#how-conversations-get-their-names).

### Changed

- **Release tags are now checked against the version in the tree.**
  `publish.yml` refuses to build if the tag does not match
  `pyproject.toml`'s `version`, or if that disagrees with
  `aida.__version__` — the two are maintained by hand and nothing derived
  one from the other. A release tagged `v1.0.0` from a tree still saying
  `0.2.0` would have published 0.2.0 under that tag, and PyPI does not
  allow a version to be re-uploaded. `tests/test_version_metadata.py`
  catches the same drift locally, in a second.

- **Planning documents for delivered work moved to
  `planning/completed/`**, indexed by a README there, leaving `planning/`
  holding only the design reference, the completed-work record, and the
  proposals that are still live. New at the repo root: `TODO.md`, the
  working list of what is open and what 1.0 needs. No user-facing
  behaviour; noted because every `planning/...` path in a code comment
  changed with it.

- **The Conversations column is two lines per entry, grouped by date.**
  User report: "the display in the Conversation column is not very helpful.
  Could we make it into two lines — title first and date-time/workspace
  second? Or something more ergonomic, so user can easier find what he is
  looking for." Entries now sit under **Today** / **Yesterday** /
  **Previous 7 days** / month headings, with the title on its own line and
  "when · workspace · user" dimmed underneath. Recent entries are timed
  rather than dated ("09:03", "Yesterday 17:44", "Sat 11:02"). The old
  single line led with the timestamp and workspace, so on a narrow column
  the elide ate the title — the only part worth reading.

### Fixed

- **`aida doctor` no longer reports four failures on a working install.**
  The provider form defaulted a blank "Secret ref" field to the profile's
  own name, so every profile created in the GUI claimed a secret — and a
  keyless local Ollama or LM Studio endpoint never has one stored under
  that name. Doctor's own "a profile with no secret ref needs no secret
  and is skipped" branch was unreachable from the GUI, so a perfectly
  healthy local setup showed one `[FAIL]` per local profile. Blank now
  means no secret, unless a secret value was typed alongside it. Profiles
  already saved with the old default still fail, correctly — they do
  reference a secret that does not exist — but when the endpoint is a
  local address the message now says that deleting the `secret_ref:` line
  is probably the fix, rather than only offering to store a key you do
  not have. Same bug and same fix in the embedding-profile form.

- **A conversation could be renamed to "KEEP — the current title still
  fits".** Asked whether an existing title still describes the
  conversation, the model is told to answer with exactly `KEEP`; one that
  explained itself instead had the explanation installed as the new
  title, because the sentinel was compared against the whole reply. Small
  local models do this most, and they are the ones this has to work with.
  `KEEP` is now recognized as a leading word, with a word boundary so a
  real title like "Keeping the sample cell at 40 C" still gets through.

- **`aida --help` no longer shows internal phase numbers** ("Interactive
  chat (Phase 2)"). Planning vocabulary, in user-facing output.

- **Reloading the Skills panel could flash the old checkboxes** over the
  new ones: the widgets were removed from the layout and queued for
  deletion but left parented to the panel, so they kept painting until
  the event loop caught up.

- **A non-PNG figure pulled from a document no longer crashes the next
  turn with a provider 400.** `get_document_figure` hardcoded
  `mime_type="image/png"` on every figure it handed back, regardless of
  the file's real format — so a PDF's embedded JPEG (extracted correctly,
  with a `.jpeg` filename, by `extract_pdf_figures`) was sent to the
  provider labelled as PNG. Claude's API validates the declared media type
  against the actual bytes and rejects the mismatch, and because that
  wrong `mime_type` is persisted into the conversation's artifact history,
  the failure repeated on every later turn that replayed the image. The
  mime type is now guessed from the extracted file's own extension, the
  same way every other image path in AIDA already does it.
- **`Bearer keyring:NAME` in an HTTP server's headers now works.** A
  `keyring:`/`secret:` reference was only resolved when it was the whole
  value, so the documented `"Authorization": "Bearer keyring:NAME"` sent
  that literal text as the token and the server rejected it. The reference
  may now be the last word of a value, and the text before it is kept. The
  GUI's "store secret" button for headers likewise keeps an auth scheme
  (`Bearer abc123` becomes `Bearer keyring:NAME`) instead of replacing the
  whole value and dropping `Bearer `.
- **MCP start failures name the real cause.** Every failure to connect to
  an HTTP server read "unhandled errors in a TaskGroup (1 sub-exception)",
  the `mcp` SDK's wrapper text, which hid both a rejected self-signed TLS
  certificate and an `http://` URL pointed at an HTTPS-only port. The
  message now shows the underlying exception(s), e.g. `ConnectError: [SSL:
  CERTIFICATE_VERIFY_FAILED] ...`.

## [0.2.0] - 2026-10-01

### Changed

- **The toolbar now carries only what a session actually needs; setup moved
  to a Configure menu.** User report: "the order of items in the top bar is
  not intuitive ... for a regular user the next should be all buried in some
  kind of menu, since the following are basically configuration items, each
  opening a helper screen and not something my user at the beamline uses for
  operation." **MCP Servers…**, **Knowledge Bases…**, **Providers…**,
  **Workspaces…**, **Workflows…**, **Schedules…** and **Settings…** are now
  in a new **Configure** menu beside File/View/Help, grouped by what they
  configure. What is left on the toolbar is the operating path — User,
  Workspace, Profile, New Chat, Code Editor…, and the Documentation button
  at the right-hand end. No dialog moved or changed, and `Ctrl+,` still
  opens Settings (on macOS Qt files that one under **AIDA → Settings…**,
  `⌘,`, per platform convention).
- **The MCP Servers panel lays its checkboxes out in two columns.** User
  report: "I have about 15 of them (testing and evaluating) and the list is
  getting needlessly long while the minimum width is enforced by the buttons
  and objects in the Folders layout, so we are wasting vertical space."
  Fifteen servers now take eight rows instead of fifteen. Names read *down*
  the left column and continue down the right, so an alphabetical list still
  scans alphabetically.

### Fixed

- **Stop now stops.** User report: "the Stop button seems to get stuck — I
  assume it is waiting for the provider to come back and then to stop. I
  have been staring at Working for 180 seconds and it is still going."
  Cancellation was only ever checked *between* round trips, so Stop pressed
  while the model was part-way through a long answer did nothing until the
  entire answer had streamed in. `AgentLoop` now checks it between provider
  events too and closes the stream (`contextlib.aclosing`, so the HTTP
  response is torn down immediately rather than whenever the garbage
  collector gets to it) — a model mid-answer stops within one token instead
  of minutes. The text already on screen is kept in history, every tool call
  the turn had announced is still answered, and a stream cut off before its
  first token appends nothing, so the conversation stays valid and usable.
  An **in-flight tool call is deliberately still not interrupted** — it runs
  to completion (bounded by the server's `timeout_seconds`) because killing
  it would leave an MCP server with an orphaned request and a half-written
  file with no way to tell which. One consequence worth knowing: an aborted
  round trip's token usage goes uncounted, so the cost estimate slightly
  under-reports a session you stop often.
- **Pressing Stop is visibly acknowledged.** It used to change nothing on
  screen — the label went on reading "Working… 180s — press Stop to cancel"
  for the whole wait, so a click that had registered looked exactly like one
  that had not, which is most of why the button felt stuck. It now reads
  "Stopping… 180s — finishing the current step" and the button greys out,
  since a second press genuinely does nothing. When an in-flight tool call
  is the hold-up, the label names it: "Stopping… 12s — waiting for
  pyirena_fit_unified".

- **Source and target folders added while a chat is running now apply to
  that chat.** Both halves of folder access — what the `SafetyGuard` allows
  and the `# Workspace folders` block that tells the model which paths are
  which — were computed once at session start, so a folder added in the
  workspace panel did nothing until it was saved *and* a new chat was
  started or resumed: the agent could neither read the folder nor name it,
  which is what "agent seemed really confused about the source and target —
  I had to give agent exact paths" (user report, 2026-09) looked like from
  the outside. Editing either field (or dropping a folder on the chat) now
  updates the live session's allowed roots and rewrites its system message,
  and the next message carries a short notice that the folders changed.
  **Save to Workspace** is now only about *future* chats, and the panel says
  so while a change is unsaved. MCP servers launched with their own folder
  arguments still need a restart to see the change.

### Added

- **The skills folder is reachable from the GUI.** User report: the skills
  folder "is hidden quite well in [a] normally invisible folder" — skills are
  plain Markdown you are meant to write and edit yourself, but `~/.aida/` is
  hidden in Finder and Explorer by default. **File → Open Skills Folder**
  reveals it, alongside the existing Config/Records/Scratch entries, and the
  **Skills…** browser (MCP Servers dialog) now prints the folder's full path
  with an **Open Folder** button beside it. Both create the folder first if
  it does not exist yet, since opening a missing path fails silently.
- **Schedules can reuse one chat across every fire** (`ScheduleEntry.reuse_chat`
  / `reuse_rollover_hours`, GUI "Chat reuse" combo in the Schedules dialog,
  `aida schedule add --reuse-chat --rollover-hours`). Previously every
  scheduled run started a brand-new conversation, so an hourly
  check-and-plot schedule flooded the sidebar with near-identical chats
  overnight. Opting in pins the schedule to one conversation (optionally
  retired and replaced after a configurable number of hours); a pinned
  conversation deleted from the sidebar is detected and the schedule falls
  back to a fresh chat rather than failing. Which conversation is pinned is
  machine-written state (`schedule_pins` table), never written into the
  user-edited `schedules.yaml`.
- **Cleaner, more complete conversation transcripts, plus on-demand export.**
  A long instrument-control session's auto-exported Markdown transcript used
  to dump every tool result's raw text verbatim — EPICS readbacks, JSON
  payloads — making it a poor lab-notebook record. **Settings → Transcript
  tool results** (`AppConfig.transcript_tool_results`: off/summary/full,
  default unchanged) now controls how much of that text lands in the saved
  `.md`; images and files a tool produced are always linked regardless.
  Non-image `FileArtifact`s (a saved script, a generated report) are now
  copied into the sidecar folder and linked, the same way images already
  were — previously they were invisible in the transcript. **File → Export
  Conversation As…** (and the conversations sidebar's right-click **Export…**)
  snapshots a conversation's transcript to any folder — e.g. an Obsidian
  vault — with its own tool-results choice, independent of the always-on
  background transcript in the configured Records folder; `aida
  conversations export <id> --dest DIR --tool-results {off,summary,full}` is
  the CLI equivalent.

### Fixed

- **Concurrent writes to `~/.aida`'s config files** (`mcp.json`,
  `schedules.yaml`, `config.yaml`, `providers.yaml`, `workspaces.yaml`,
  `knowledge.yaml`) are now guarded: a save takes a short cross-process
  lock and detects whether the file changed since it was loaded, raising a
  clear conflict instead of silently overwriting another AIDA instance's
  edit. Running two AIDA instances at once (e.g. one for instrument
  control, one for analysis) is an intentional, supported setup with no
  single-instance lock — this closes the one real gap in it (`PLAN.md`
  §2.1) without restricting it.
- **Deleting a conversation that a schedule had ever run against** raised a
  bare `sqlite3.IntegrityError` (`schedule_runs.conversation_id` had no
  `ON DELETE` clause) — found while testing the reuse-chat fallback above.
  Deleting such a conversation now succeeds; its run-history rows survive
  with the reference cleared, and a `schedule_pins` row is removed outright
  since a pin is meaningless without its conversation.

## [0.1.0] - 2026-09-16

First non-beta release. No design or format changes over 0.1.0b7 — this
release exists to mark the point where AIDA moved from "beta, seeking
outside testers" to daily use at the APS 12-ID/9-ID beamlines, and to fix
the `pip install aida-workbench` resolution problem that every prior
`0.1.0bN` pre-release had (see `docs/installation.md`).

### Added

- **`aida mcp add-aievaluator` / `add-epics-mcp`** — one-click presets for
  the two USAXS/12-ID instrument-status MCP servers, the same shape as
  `add-pyirena`: auto-detect the sibling conda env (including the beamline
  layout, `~/.conda/envs/<name>`), write the `mcp.json` entry, and install
  skills (aievaluator) / policy + PV-catalog files (epics-mcp) resolved from
  the package's own editable-install checkout rather than a hardcoded path
  — the same command now works unchanged on this Mac and on `usaxscontrol`.
  `add-epics-mcp` installs only the read-only `epics-mcp-user` server by
  default; `--staff` is required to also add the write-capable
  `epics-mcp-staff` server. See `planning/PLAN_INSTRUMENT_INTEGRATION.md`
  §2.3 and `aida.mcp.env_discovery` (the generalized search extracted from
  `pyirena_setup.py`).

- **Remote MCP servers over streamable-HTTP.** Until now every MCP server
  had to be a local subprocess AIDA launched itself; `PLAN.md` §2.2 parked
  the remote-HTTP case until a concrete server existed. A server entry can
  now set `"type": "http"` and `"url"` instead of `command`/`args`/`env`,
  with `headers` (supporting the same `keyring:`/`secret:` values as `env`)
  for auth — `aida mcp server add --type http --url ... --header ...` on
  the CLI, or the new Type dropdown in the GUI's Add/Edit Server form.
  Everything else (groups, skills, `disabled_tools`/`confirm_tools`, Test
  Connection, Start/Stop) works identically regardless of transport. See
  [`docs/reference/mcp-servers.md`](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/mcp-servers.html#remote-http-mcp-servers).

### Changed

- **`max_agent_iterations` default raised from 10 to 50.** The iteration cap counts provider round-trips per turn, not tool calls — a single round-trip can bundle several tool calls — so 10 was tight enough that ordinary multi-step tasks (not just long analyses) could hit "iteration cap reached" mid-task. Still fully configurable per install: Settings dialog's "Max tool-call iterations per turn", `aida chat --max-iterations N`, `/max-iterations N` mid-session, or `max_agent_iterations` in `config.yaml`.

## [0.1.0b7] - 2026-09-12

Moving a setup between machines — in whole or in part — is the theme:
`aida config export`/`import`, a dependency-aware `--only`, and path
translation so a bundle lands correctly on a machine whose conda, home
folder and OS are all different. Alongside it, the agent can edit part of
a file instead of rewriting it, and a long run of tool calls no longer
buries the conversation it belongs to.

### Added

- **Import part of a setup bundle, with its dependencies, and fix its paths
  as you go.** The bundle format shipped able to move a whole setup; this
  makes it usable for taking a *piece* of one, and for landing it on a
  machine whose folders are somewhere else.
  `aida config import BUNDLE --list` shows what a bundle holds without
  importing it, and every line it prints is a valid selector:
  `--only workspace:analysis` imports that workspace **plus everything it
  needs** — its provider profile, skills, knowledge bases, prompt file, and
  every MCP server in its `mcp_group` — because a workspace imported without
  those passes through cleanly and then fails the moment it is used. The
  closure is transitive (a schedule pulls its workflow, which pulls its
  workspace, which pulls its profile and servers) and says what it added and
  why. A reference the bundle cannot satisfy is reported, not fatal.
  `--check` runs the whole import and writes nothing, listing what would
  land and which paths do not resolve here; `--map 'FROM=TO'` corrects one,
  matching **by prefix** so a single entry redirects a whole tree
  (`--map '${HOME}/Experiments=/data/usaxs'`), with the more specific of two
  matching entries winning. In the GUI the import dialog gained a
  **Contents** tab — a checkable tree where ticking a workspace ticks its
  dependencies and explains which — and a **Paths** tab that appears only
  when something does not resolve, with an editable "Use instead" column
  that shrinks the list as it is filled in. Selectors are forgiving:
  `workspace:`, `workspaces:`, `server:`, `mcp-server:`, `kb:` and
  `embedding:` all work, repeated or comma-separated. `--no-deps` imports
  literally what was named, for someone who means it.

- **Move a whole AIDA setup to another machine: `aida config export` /
  `aida config import`, and File → Export/Import Setup… in the GUI.**
  Provider profiles, workspaces, MCP servers, knowledge-base definitions,
  schedules, workflows, skills and prompt files go into one zip that can be
  imported on a second computer or handed to a colleague. Until now this
  was manual file-by-file copying out of `~/.aida`, with no way to tell
  which parts were safe to share.
  **No secret ever enters a bundle.** Provider keys live in the OS keychain
  and are unexportable anyway, but an MCP server's `env` block is plain
  text and routinely holds an API key — those are detected and stripped,
  and the *names* of everything needing a value are listed in the import
  report as ready-to-run `aida config secret set` lines.
  **Machine-specific paths are translated rather than copied.** `${HOME}`,
  `${AIDA_HOME}` and `${CONDA_ENV:<name>}` are substituted on export and
  resolved against the target machine on import, so an `mcp.json` full of
  `/opt/miniconda3/envs/pyirena/bin/pyirena-mcp` entries lands correctly on
  a machine whose conda is elsewhere — including across platforms, where
  the same entry finds `Scripts\pyirena-mcp.exe`. An environment that
  isn't there falls back to the bare command on `PATH`, and failing that
  keeps the token and says so, rather than writing a plausible-looking path
  that does not exist.
  Personal context and private workspace notes are excluded unless
  `--include-personal`; per-screen settings (window geometry, font size,
  column widths) are never exported; general settings travel but apply only
  with `--app-settings`, so importing someone's workspaces cannot change
  your safety mode. Importing is never destructive — a name that already
  exists is skipped and reported (`--on-conflict overwrite|rename` for the
  other two behaviours), and any config file with content in it is copied
  to `<name>.bak-<timestamp>` first. The import report ends by naming what
  a bundle *cannot* carry and this machine does not have: missing conda
  envs, unreachable folders, secrets to set. See
  [`docs/guides/moving-and-sharing.md`](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/moving-and-sharing.html) and
  [`planning/completed/portability.md`](https://github.com/jilavsky/aida/blob/main/planning/completed/portability.md).

- **`edit_file`: the agent can now change part of a file instead of
  rewriting all of it.** Until now the only way to modify a file was
  `write_file` with `overwrite=true` — a full rewrite. For the workflow
  AIDA is actually built around (a user iterating on a 100-300 line
  instrument plan or reduction script, revising it repeatedly) that meant
  the model re-emitting the entire file every single turn: slow,
  expensive, and a fresh chance to drop a comment block each time.
  `edit_file` takes the exact text to replace and the text to put in its
  place, and reports a bounded unified diff of what changed — visible in
  the tool-call row, so an edit is reviewable without opening the file.
  Exact text rather than line numbers or a diff payload, deliberately:
  `read_file` emits no line numbers, and diff-format *input* is unreliable
  from the smaller local models AIDA supports. If the text matches more
  than once it changes nothing and says how many times it matched, rather
  than guessing which one was meant (`replace_all=true` opts in to all of
  them). Safety is unchanged and shared with `write_file` — same
  allowed-folders check, same per-write confirmation in `confirm` mode.
  CRLF files keep their line endings, so a one-line edit on Windows does
  not come back as a whole-file diff.

- **The Workspaces… dialog now edits `templates_dir` and
  `saved_scripts_dir`,** the last two `WorkspaceConfig` fields that were
  CLI/config-file only. `templates_dir` in particular is the field that
  teaches the model a workspace's house conventions for generated scripts
  (it surfaces each template's docstring, not its source), which makes it
  the single most useful knob for a beamline-user workspace whose whole
  purpose is authoring instrument plans — and it was the one knob those
  users' setup could not reach without a terminal. Both are folder pickers
  in a new **Scripting** group box that also collects `scripting_enabled`,
  `python_interpreter`, `command_allowlist` and the script timeout; the
  form as a whole now scrolls, so a dialog that had grown to seventeen
  rows keeps OK/Cancel reachable on a laptop screen. `quick_tasks` and
  `notes`, both edited in their own panels, remain the only fields the
  form carries across untouched.

- **The MCP Servers dialog's Tools tab now groups a large server's tools
  into collapsible categories instead of one ever-scrolling flat
  checkbox list.** Follow-up to the tool-count warning below and
  `planning/mcp_tool_scaling.md`'s Tier 1: pyIrena-mcp alone registers
  ~110 tools, and curating `disabled_tools` one checkbox at a time across
  all of them wasn't workable, even with the scroll area already added
  for exactly this problem. `aida.mcp.tool_grouping.group_tool_names` is a
  generic longest-common-prefix-then-bucket algorithm over each tool
  name's `_`-separated tokens (not a `pyirena_ctrl_`-specific regex), so
  it produces sensible categories for any MCP server with a similar
  `<namespace>_<category>_<verb>` naming habit — for pyIrena, this splits
  the ~110 tools into `ctrl/waxs`, `ctrl/sizes`, `ctrl/simple`,
  `ctrl/modeling`, `read`, and a handful of smaller categories, each with
  its own collapsible header and a tri-state "All enabled" checkbox that
  bulk-toggles the whole category in one click. A small server's tool
  list (below the grouping threshold) renders exactly as before, with no
  header at all. Deliberately only bulk-toggles the *Enabled* checkbox,
  never "Confirm before run" — that per-tool safety choice stays
  individual, since some `pyirena_ctrl_*` calls plausibly mutate live
  session/instrument-adjacent state.

- **A run of tool calls is one collapsible line in the transcript, and
  **View → Tool Calls** sets how much of it you see.** Bug report: "before
  I get real answer, there are so many tool calls, that I do not see the
  other prior parts of the chat... when I am trying to read the chat to see
  what and how we did, these tool calls are distracting". Individual rows
  were already collapsed and tightened as far as they usefully go; what was
  left was sheer count — thirty calls in a browser-automation or plotting
  turn is most of a screen, and the reply that prompted them has scrolled
  off. Consecutive calls now share one grey header line
  (`▸ 12 tool calls · 11 ✓ 1 ✗ · 8.4 s`, or the tool it is waiting on while
  the turn runs), which opens on click. **Hidden** reduces that to a bare
  `12 tool calls` stub for people reading a session rather than debugging
  it; **Expanded** shows every call, as before. The calls are recorded in
  every mode, so switching to Expanded *after* a turn goes wrong shows that
  whole turn in full with nothing re-run — which is the mode to reach for
  before sending a bug report. The choice is saved and travels in a setup
  bundle.

### Fixed

- **A workspace's prompt file is carried by a setup bundle wherever it
  lives.** `system_prompt` may name any path relative to `~/.aida`, but the
  importer only ever extracted files under `prompts/` — so a workspace
  naming, say, `team-prompts/reviewer.md` exported the file and then never
  unpacked it, and the imported workspace's system prompt silently became
  the literal string `team-prompts/reviewer.md`.

- **`aida config import --check` no longer creates anything.** It reported
  "nothing was written" while `load_settings` wrote out default config files
  and `validate_workspace` created `~/.aida/skills/`. Invisible on an
  install that already has both, wrong on a fresh one, and wrong in what it
  said either way. `validate_workspace` also gained a `skills_root`
  argument, which fixes a second latent problem: it previously looked in
  `~/.aida/skills` even when called against a different config directory.

- **The menu bar and the conversation list's "Move to User" submenu were
  built in a way PySide6 6.9.x throws away.** Both were created with Qt's
  `addMenu("Title")` overload, which builds the QMenu and parents it to
  the bar (or parent menu) — so a plain reading says the menu outlives the
  local variable holding it. On PySide6 6.9.x it does not: the binding
  gives the returned QMenu to Python's garbage collector regardless, and
  the C++ menu is destroyed as soon as `_build_menu_bar` /
  `_add_move_to_user_menu` returns, leaving actions whose `menu()` raises
  "Internal C++ object (QMenu) already deleted". Both menus are now
  constructed with an explicit parent (`QMenu(title, parent)`) and then
  added, which keeps ownership on the C++ side on every PySide6 the `gui`
  extra allows. Caught by CI on the pinned 6.9.3, not locally on 6.11 —
  6.11 does not have the bug.

- **Clicking Save Tool Permissions (or restarting a server) on Linux
  briefly flashed a burst of small windows.** Bug report: "lots of little
  screens spawned, which eventually disappear" — not destructive, but
  alarming. `_clear_tool_rows` tore down the Tools tab's row/category
  widgets with `widget.setParent(None)` followed by `deleteLater()`; a
  *visible* widget reparented to `None` briefly becomes its own top-level
  window before `deleteLater()` actually destroys it on the next event
  loop turn — one flashed, WM-decorated X11 window per torn-down widget,
  far more visible on Linux than on macOS's compositor. Saving tool
  permissions restarts the running server, which fires a status-changed
  signal for each of stop/start, each rebuilding every row and category
  header from scratch — with a large pyIrena-shaped tool list (see the
  category-grouping entry above), that added up to dozens of flashes per
  save. Fixed by hiding each widget before detaching it, so nothing is
  ever shown before it's deleted.

- **Chat error banners can now be copied.** Bug report: "I attach picture,
  I cannot copy text from the error message. It is making debugging
  problematic." `ErrorBanner`'s message `QLabel` had no text-interaction
  flags set — Qt labels default to `NoTextInteraction`, so the text behaved
  like part of a screenshot rather than selectable text, and a provider's
  full error body (the exact numbers in a 400 response, say) could only be
  read, not pasted anywhere. It now has mouse/keyboard text selection plus
  a "⧉ Copy" button, matching the copy affordance `MessageBubble` already
  had for regular replies.

- **A very large combined tool count (e.g. a big MCP group) now gets a
  warning before the request fails, not just an opaque provider 400.** Bug
  report: `aida-gui` on one Linux machine, working fine on another with
  "same version, same settings, same everything" — the actual difference
  was that pyirena-mcp (which alone registers ~110 tools) was active in
  one session's MCP group and not the other, pushing the total past the
  128-tool cap the ANL Argo gateway proxy enforces on its `tools` array
  (`Error code: 400 - ... 'array_above_max_length'`). That cap is Argo's
  own — not a documented Anthropic/OpenAI limit, so it never surfaces
  talking to a provider directly — but any provider capping the tools
  array fails the same opaque way, and nothing in AIDA said why. Once a
  session's combined tool count (native + file/document/coding/web + every
  active MCP server) crosses an advisory 100-tool threshold,
  `aida.core.session` now prints/logs a warning naming
  `McpServerConfig.disabled_tools` (Settings → Manage MCP Servers, or
  `mcp.json` directly) as the fix — the same per-tool disable mechanism
  already used to keep MCP tool counts in check for small local models.

- **Saving a provider profile's secret on a headless Linux login no longer
  crashes the GUI (or `aida config secret set`).** Bug report: `aida-gui`
  on an APS beamline control machine (`s12gate`), adding a provider
  profile, raised an uncaught `keyring.errors.KeyringLocked: Failed to
  unlock the collection!` straight out of `_on_add_provider` — the whole
  app died, and the profile the user had just filled in was lost.
  `keyring`'s Linux Secret Service backend needs a running, *unlocked*
  keyring daemon (gnome-keyring/kwallet) behind a D-Bus session; a bare
  console/SSH login to a control machine with no desktop session usually
  has no such daemon running at all, and no system package can start one
  on the user's behalf. `set_secret()` failures are now caught at both call
  sites (`aida.ui.qt.profiles_dialog`'s four Add/Edit handlers, and `aida
  config secret set`) and turned into actionable guidance
  (`aida.config.secrets.describe_keyring_error`) pointing at the
  already-documented `AIDA_SECRET_<PROFILE>` environment-variable
  fallback, which needs no keyring daemon at all — and the profile itself
  is still saved even when its secret couldn't be. See
  [`docs/getting-started/installation.md`](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/installation.html#storing-a-secret-fails-with-keyringlocked-on-headless-linux).

- **`aida-gui` and `aida doctor` no longer blame a missing PySide6 install
  when PySide6 is actually installed and just failing to import.** Bug
  report: a clean `conda env create -f environment.yml` and a passing
  `aida doctor` on an APS beamline control machine, then `aida-gui` saying
  "PySide6 isn't installed" anyway — while pyIrena's GUI, on the same
  machine, ran fine. `main_gui()`'s bare `except ImportError` around `from
  aida.ui.qt.app import main` caught every import failure in that chain,
  not just a genuinely missing package, and two distinct causes both land
  there: a missing system Qt library (headless Linux without `libGL`/
  `libxcb`/`libxkbcommon`), or — the actual cause here — a PySide6 wheel
  built against a **newer glibc than the OS has**. PySide6 6.11's Linux
  wheels need glibc 2.32+; this machine's RHEL8-class glibc 2.28 (same as
  pyIrena's working install, which is pinned to 6.10.2) doesn't have it,
  and no system package can supply a missing glibc symbol — installing
  `libGL` etc. would have done nothing. `aida-gui` and `aida doctor`'s new
  `gui` check (`aida.cli._gui_diagnosis`) now tell the two apart from the
  exception text and show the real error with cause-specific guidance
  instead of a generic "not installed" message. AIDA's `gui` extra also
  gained a `<6.11` cap (`pyproject.toml`) so a fresh install on this class
  of machine no longer resolves to the broken release at all. See
  [`docs/getting-started/installation.md`](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/getting-started/installation.html#gui-fails-to-import-on-headless-linux).

## [0.1.0b6] - 2026-09-08

### Added

- **Figures can now be pulled out of Word documents.** Bug report: "I
  attached docx file and agent stated ... the extraction tool couldn't get
  them from this docx". Only PDFs were extractable before, so every `.docx`
  came back as "no figures could be extracted" — indistinguishable from a
  document that genuinely has none. `list_document_figures` /
  `get_document_figure` now work on `.docx` too, using the standard library
  only (a `.docx` is a zip holding its pictures whole), so no new
  dependency. Captions come from the paragraph immediately before or after
  each picture; an uncaptioned one is listed as *image N* rather than given
  a number it does not have, and pasted vector art (EMF/WMF/SVG) is
  reported as skipped rather than silently dropped. Word has no page
  numbers until layout, so those entries list none.

### Fixed

- **Dropping a file anywhere in the chat window now attaches it**, exactly
  as the Attach… button does — the typing area and the transcript above it
  included. Bug report: "I think dropping the file into the message area is
  different than attaching through button", then "adding it to the chat
  history area will be useful, users may expect that to work also". Qt
  gives every text widget its own drop handling, so a file dropped on the
  prompt (or on a message) never reached the input box and was pasted into
  the prompt as a URL instead; only the thin margin around the box worked.
  Dragging *text* in from another window still types it, as before.
- **Changing the font size now resizes the conversation already on
  screen.** Bug report: "changing font changes everything except the chat
  history area." The earlier fix re-rendered each message, which was
  necessary but not sufficient: every message sets a style sheet on itself,
  and a style sheet on an ancestor stops Qt's application-font cascade from
  reaching the child — so the view kept the size it was built with and the
  re-render faithfully reproduced it. The transcript is now told the new
  font explicitly before re-rendering. The small grey role/timestamp labels
  stay at their fixed 10px by design.
- **Quitting AIDA on Windows could hang forever after killing a running
  script.** `AsyncLoopThread.stop()` (called once, right after the main
  window closes) blocked on `QThread.wait()` with no timeout. On Windows,
  `asyncio`'s `ProactorEventLoop.close()` waits for every in-flight
  overlapped I/O to report completion, and a subprocess pipe whose process
  was just force-killed via `taskkill /F` (the only way to kill a process
  tree on Windows — see `aida.coding.runner._terminate_tree`) can leave one
  such registration with no completion ever coming, hanging `close()`
  indefinitely. Surfaced as a CI job stuck for over an hour on
  windows-latest, immune to pytest's 30s per-test timeout since that hang
  was in fixture teardown, not the test body. `stop()` now gives up after
  10s and logs a warning instead of blocking the caller forever.
- **Every documented `pip install aida-workbench` command was silently
  installing the abandoned `0.0.1` snapshot, not the current beta.** Every
  release so far is a `0.1.0bN` pre-release, and pip never prefers a
  pre-release over a stable one unless asked — `0.0.1` predates the beta
  entirely, so anyone following README.md or docs/ verbatim got it with no
  error to say so. Every install command in README.md and `docs/` now
  passes `--pre`.

### Changed

- **The conversations column resizes like the session column does.** Bug
  report: "Left one is fixed width or hidden ... I cannot fit this on
  smaller screens." Nothing ever declared that column fixed — its four
  action buttons sat in one row, and a splitter cannot shrink a pane below
  its layout's minimum, so that row's width *was* the floor and collapsing
  the column entirely was the only way past it. The buttons now wrap 2x2
  and the column can be dragged down to 140px; row labels elide and carry
  the full text as a tooltip. Column widths are also remembered between
  launches now (`splitter_sizes` in `config.yaml`), and a new **View** menu
  shows/hides either side column and resets the widths — the way back for a
  column dragged all the way shut.

## [0.1.0b5] - 2026-09-05

setup for automatic link to pypi. Rerelease of b04. 

## [0.1.0b4] - 2026-09-05

Conversation organization, attached-document handling, figure tools, and an
optional OCR backend — plus a documentation pass ahead of wider use. Every
new capability here is opt-in and off by default; an install that changes
nothing behaves as 0.1.0b3 did.

### Added

- **"Allow for this chat"**: every safety-confirmation dialog/prompt now
  offers a third answer alongside Deny and Allow. Choosing it remembers
  that approval — scoped to the containing folder (or, for a shell
  command, its working directory; for an MCP per-tool confirm flag, the
  exact tool name) and to that one action kind — for the rest of the
  current conversation only, so repeated writes/deletes/commands into the
  same already-approved folder stop popping identical dialogs. Nothing is
  persisted to disk; a New Chat, a resumed conversation, a workspace
  switch, or a fresh `aida chat` process all forget it. `fetch_url` is
  deliberately excluded and keeps asking unconditionally, every time. See
  [docs/reference/safety-and-permissions.md](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/safety-and-permissions.html#allow-for-this-chat).

- **Optional Mistral OCR backend for reading figures**, off by default.
  The built-in extractor pairs an image with the caption nearest to it on
  the page, which is a guess on the two-column layouts most journals use.
  Mistral OCR returns the page in *reading order*, so a caption pairs with
  its figure as reliably on two columns as on one — which is what makes
  "show me Figure 1" trustworthy on a real paper.

  Enabled per **workspace** (`use_ocr`), not per install, because the
  answer differs: a workspace for reading vendor manuals can have it on
  while one used to review unpublished manuscripts keeps it off. Needs the
  new `ocr` extra (`pip install "aida-workbench[ocr]"` — just `httpx`, no
  vendor SDK) and an API key, stored the same way as a provider key. The
  key now has a write-only **Document OCR** field (and Clear key action) in
  Settings, while the Workspaces dialog exposes and reviews each
  workspace's `use_ocr` switch.

  **Documents are uploaded to a third-party service, and AIDA asks before
  each one** — with "Allow for this chat" available, so working through a
  stack of manuals is not a stack of dialogs. An unattended run refuses the
  upload unless the name is explicitly pre-approved with
  `--preapprove-tool mistral_ocr_upload`. A document already examined is
  never re-uploaded.

  Every failure — declined, no key, extra not installed, service down,
  timeout — falls back to the built-in extractor **and says so** in what
  the model reads, because quietly producing worse labels than expected is
  how a figure answer becomes wrong without anyone noticing. `aida doctor`
  reports the three preconditions separately and never contacts the
  service.

- **You can ask about a figure in an attached paper.** Two new tools:
  `list_document_figures` names what is in a document — label, caption,
  page — as *text only*, and `get_document_figure` returns one image by
  label. Nothing pushes pictures at the model: an unlabelled figure it
  cannot name is worse than no figure, and this way a twelve-figure paper
  costs a couple of hundred tokens to describe while the agent spends its
  vision budget on the two figures that matter.

  Labels are honest about how sure they are. A caption matched on a
  single-column page is reported as reliable; on a multi-column layout —
  where the text below an image is regularly the next column — the index
  says the labels are uncertain and to check the caption before relying on
  a figure number. An image with no caption nearby gets a positional label
  (`image 2 (page 4)`) rather than an invented one.

  Extraction happens the first time you ask, not when the document is
  attached, so a paper nobody asks a figure question about costs nothing;
  results are cached beside the document in its `.assets` folder and go
  away with the conversation like everything else there. Figures are
  available for documents **you attached** — a file the agent opened itself
  with `read_file` was never copied into the conversation, and the tool
  says so rather than reporting an empty list.

- **A conversation now keeps the documents you attach to it.** Attached
  *images* were already copied into AIDA's artifact store and survived a
  restart; the documents were not — a PDF dropped in from a Downloads
  folder that later got cleaned left the conversation discussing a paper
  nobody could open again, and the Markdown transcript held what the model
  *said* about it but not the thing itself. Attachments are now copied
  into `<records dir>/attachments/<conversation>/` alongside the text
  extracted from them, and linked from the transcript. That is the records
  folder rather than `~/.aida` on purpose: you can find, browse and clean
  these by hand.

  Only files **you** attach are copied. A file the agent opens with
  `read_file` is left where it is — it already lives in your own folders,
  and duplicating it would put a second copy of possibly-sensitive data
  somewhere you did not ask for.

  **Deleting a conversation deletes its documents.** Not tidiness: someone
  who deletes a chat holding a manuscript under review must not find that
  manuscript still in their home directory. The folder's real location is
  recorded on the conversation rather than recomputed at delete time, so
  changing the Records folder in Settings can no longer strand it — a
  latent bug that already applied to the `figures/` sidecar and is fixed
  for both. As a backstop, `aida doctor` reports attachment folders whose
  conversation is gone, and a new `aida conversations gc` removes them
  after asking. The GUI now confirms accepted attachment names in the
  status bar and provides **File → Open Conversation Folder** without
  creating empty folders for chats that have no attachments.

- Documentation caught up with the last few days: `docs/gui-overview.md`
  gains the User selector (and the toolbar's real left-to-right order), the
  Workflows/Schedules dialogs, a Menus section, and the sidebar's filter and
  right-click actions; `docs/organizing-conversations.md` gains Manage Users
  and Move to User, and its filtering section was **wrong** — it still said
  unlabelled conversations stay visible under every name, which stopped
  being true when selecting a name started meaning only that name;
  `docs/documents.md` gains the `aida documents` commands, Verify key, the
  `use_ocr` field, and — the thing that actually confused a first user —
  that *nothing* is extracted or uploaded when a document is attached, only
  when its figures are first asked for.

- **Personal context can differ per user.** `user_contexts` in
  `config.yaml` maps a user label to its own text, and Settings' **Personal
  context** box edits the active user's when there is one (the label says
  whose). It *falls back* to the install-wide `user_context` rather than
  replacing it: on a shared machine most useful framing is true for
  everyone, and only a line or two differs per person. Clearing the box
  removes that user's entry rather than storing an empty one.

- **A red Documentation button** at the right-hand end of the toolbar, in
  the same corner and colour pyIrena uses — most of this audience runs both,
  and the shape is recognisable before anything has been read. A menu entry
  alone is not discoverable enough for the one thing a brand-new user most
  needs.

- **Help ▸ Documentation** now opens the documentation index rather than the
  repository root, so the one click it exists to spend does not land a new
  user on a source tree to go hunting for a `docs/` folder. About shows the
  same link.

- **`aida documents figures FILE`** — run the real extraction against a
  file and see exactly what happened: which backend ran, what it found,
  and the reason if OCR was configured but did not run (no key, extra
  missing, workspace switch off, upload declined, or the service's own
  error). An OCR failure exits non-zero. There is also
  `aida documents verify-ocr`, the command-line twin of Settings' Verify
  key.

  This existed to answer a question nothing else could: *was my document
  actually sent to Mistral?* Every other signal was indirect — a dialog
  that only appears once the agent asks about figures, a note inside a tool
  result, a `backend` field in a JSON file — and "attach a PDF and read the
  reply carefully" is not a way to check a setup. A failing OCR call used
  to leave nothing but a line in a log file nobody was watching and figures
  quietly a little worse than expected.

- **Fixed: the extracted text was never written beside an attached
  document.** The attachments folder was documented as holding both the
  original and the text the model was given, but the text was dropped on
  the way — `keep_attachments` was called without it — so the folder held
  only the file. It now shows what the model actually received.

- `aida doctor`'s `ocr` line no longer implies a document is uploaded when
  it is attached. It says what really happens: OCR runs the first time a
  document's figures are asked for, and asks first. The GUI says the same
  in the status bar when a PDF is attached to an OCR-enabled workspace.

- **Right-click a conversation ▸ Move to User** — the repair for having the
  wrong name selected when a chat was started, which is the mistake a
  free-text label makes easy and the one thing renaming cannot fix (that
  moves everything a name owns). Works on a multi-selection too, since a
  run of chats is usually wrong together, and offers "(no user)" and a
  "New user…" prompt alongside the existing names. Relabelling deliberately
  does not touch a conversation's timestamp: it is not activity, and
  bumping it would reorder the list and change what a cleanup-older-than
  sweep would catch.

- **Settings ▸ Document OCR ▸ Verify key** checks a Mistral key against the
  service and reports what it found, **without uploading a document** — it
  lists models, the cheapest authenticated call there is. Otherwise the
  only way to test the setup would be to perform the exact action the key
  is there to be careful about. It also flags the confusing middle state: a
  valid key whose account cannot see an OCR model, where the upload would
  succeed and the OCR call fail.

- **File ▸ Manage Users…** gained **New User…**, and the toolbar's User
  box no longer acts on every keystroke. Two problems with the first cut: typing a name emitted a
  change per character — so "jan" tore down and rebuilt the session three
  times before you finished the word — and there was no way to fix a
  mistyped name once it existed. The box now commits on Return or when
  focus leaves it, shows a "type a name to add" hint, and the new dialog
  renames a label (merging, if the new name already exists — which is what
  fixing a typo means) or clears it. Clearing removes the *label*: the
  conversations stay and become visible under every user.

  **New User…** starts working under a name. Nothing is registered
  anywhere — a name exists from the moment a conversation uses it — so the
  button makes the name active and the list shows it as "no conversations
  yet — active" rather than pretending something was saved. Without it the
  dialog was a dead end with no names in use: an empty list and two greyed
  buttons. There is still no "delete user": deleting conversations stays in
  the sidebar, where it already is, rather than being duplicated somewhere
  the wrong one can be clicked.

  The toolbar now reads **User, Workspace, Provider**, left to right in the
  order the choices narrow each other, and the User box is wide enough to
  read a name (it sized itself to its widest *item*, and on a fresh install
  that is the empty "no user" entry — about two characters).

  Two behaviours were wrong and are fixed. **A name you declare no longer
  disappears** when you switch away before sending anything: a session's
  conversation row is created empty and deleted again if unused, so a name
  whose only conversation was that empty one vanished from the toolbar.
  Declared names are now remembered in `config.yaml` and unioned with the
  names the conversations carry, so the list can only ever gain a name, not
  contradict the database. And **selecting a user filters the conversation
  list to that user** — it used to also include every unlabelled
  conversation, which was meant to stop a pre-existing history vanishing
  but, since all of that history is unlabelled, made picking a name look
  like it did nothing. The sidebar filter now follows the toolbar, an
  explicit choice there survives ordinary refreshes, and a new **(no user)**
  entry reaches unlabelled conversations without having to show
  everyone's.

- **Conversations can carry a `user` label** — an organization axis for a
  shared beamline machine (where the buckets are people) or a laptop with
  several projects on it (where they are tasks). A flat, ever-growing chat
  list has no safe bulk cleanup: "delete everything older than 30 days" in
  a shared list takes conversations somebody else wanted kept. Set
  `active_user` in `config.yaml`, or pass `--user NAME` to `aida chat` /
  `aida run`, or set `$AIDA_USER` for headless and scheduled runs
  (precedence in that order, flag first). `aida conversations list` gains
  `--user` and `--all-users`.

  **This is organization, not security.** Anyone at the machine can pick
  any name; there is no password and no permission difference between
  names. Nothing changes for an install that does not set one: the column
  stays NULL, nothing is filtered, and no path gains a user segment.

  `{user}` can be written into `records_dir`, `target_folder`,
  `source_folders`, `templates_dir` and `saved_scripts_dir`, and is
  expanded to a path-safe slug of the active name (`Jan Ilavsky` →
  `jan-ilavsky`, no active user → `default`) before anything reads those
  folders — so each bucket's transcripts and scripts land in their own
  place. Resuming a conversation never re-labels it: it belongs to
  whoever created it, even if a different name is active now. The GUI now
  has an editable toolbar user picker; changing it starts a new chat. The
  sidebar can filter by user while always keeping unlabelled legacy chats
  visible and providing an **All users** escape hatch, and its text search
  now matches workspace and user as well as title. See
  [docs/guides/organizing-conversations.md](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/organizing-conversations.html).

### Fixed

- A document's images are still not extracted — every reader is text-only —
  but AIDA no longer stays **silent** about it, which was the part that
  actually misled the model. Each reader now counts the embedded images it
  dropped and says so in the text it returns ("[This document contains 7
  embedded images, which were not extracted...]"), and the PDF reader
  additionally detects the case where there was no usable text layer at all
  — a scanned paper, a photographed logbook page, a signed form — and
  reports it as a document that *could not be read* rather than handing
  back an empty-looking one. Previously a scanned PDF extracted as empty
  text with no warning, so the model could not tell it from an empty file
  and would either guess or report the attachment as blank. A repeated
  logo counts once rather than once per page, the note is appended after
  the size budget so truncation can never drop the explanation itself, and
  an ordinary text-only document with no images gets no note at all. See
  [`planning/completed/document_images.md`](https://github.com/jilavsky/aida/blob/main/planning/completed/document_images.md) for the
  richer options this is the floor of.

- Reading or attaching a real document (e.g. a multi-page PDF) silently
  handed the model well under one page of it. `read_document()` already
  truncates PDF/DOCX/XLSX/PPTX/text content to a reasonable 20,000-char
  budget, but both the `read_file` tool and the GUI's drag-and-drop/
  "Attach…" path then ran that text through `describe_for_model()`'s own,
  separate 4,000-char default on top — re-truncating it without either
  call site overriding it. In practice this meant a dropped journal paper
  arrived clipped almost immediately, and the model (correctly noticing
  the content was incomplete) would fall back to writing and running its
  own PDF-extraction script via `run_python_script` instead of just
  reading the file, costing two script-execution confirmation dialogs for
  something that should need none. Both call sites now share a single,
  larger interactive budget (100,000 chars / 150 pages) so a full paper
  reaches the model in one native `read_file` call or attachment, matching
  the pattern RAG ingestion already used for itself.

## [0.1.0b3] - 2026-09-01

### Added

- `aida doctor`'s new `max_tokens_vs_context_window` check, which fails
  specifically when a profile's `max_tokens` crowds out its own
  `context_window` — the easy-to-hit mistake of reading `max_tokens` as
  "the model's total window" and setting it to that model's full context
  size, which silently clamps every turn's history budget to the 8000-token
  floor regardless of how large `context_window` actually is.
- Tooltips on the Providers… dialog's **Max tokens** and **Context
  window** fields explaining the difference, plus a callout with the exact
  log message in `docs/providers-and-secrets.md`.
- **Workspace Notes**: a free-text notepad in the right-hand panel,
  saved with the workspace (`notes` in `workspaces.yaml`, written on the
  next save for workspaces that predate the field) and auto-saved a beat
  after you stop typing. Deliberately private — never added to the
  system prompt, not readable by any tool — so a running commentary costs
  no tokens and can't steer the model.
- The right-hand session panels (Folders, MCP Servers, Quick Tasks,
  Workspace Notes) are now collapsible, and the whole column scrolls.
  Which panels you keep collapsed is remembered between launches
  (`collapsed_panels` in `config.yaml`).
- You can type while the agent is working. Text sent mid-turn is handed to
  the running turn and delivered at its next round trip — never mid-stream
  and never between a tool call and its result — then shown in the
  transcript where it actually landed. **Stop** is now its own button
  rather than a relabelled **Send**, so both are available at once; a
  queued message the turn ends before reaching comes back to the input box
  instead of vanishing.
- The status bar's **Session total** (tokens + estimated cost) and
  **Context** labels now refresh every 30 seconds while a turn is running,
  not only when it finishes — a long tool-loop turn used to show the
  numbers from before it started. `ChatSession` already accumulated usage
  per model round trip; only the repaint was missing. The poll runs
  strictly between `turn_started` and `turn_finished`.
- A visible "working" state in the GUI while a turn is in flight: the
  Send button becomes a red **Stop** button and a live `Working… 12s`
  indicator ticks beside it. Previously the only cues were the disabled
  text box and the button's changed label, which was easy to miss.

### Fixed

- Quick tasks no longer disappear from a workspace. Editing a workspace
  in the **Workspaces…** dialog rebuilt its config from that form's own
  fields, so every field the form doesn't show was reset on OK —
  `quick_tasks` (edited in the main window's own panel) silently emptied,
  and `templates_dir`/`saved_scripts_dir` reset to unset. Those fields are
  now carried through an edit, the workspace detail panel lists the saved
  quick tasks, and a quick-task edit with no active workspace says so in
  the status bar instead of being dropped in silence.
- A model that rejects a `temperature` *value* rather than the parameter
  itself is now recovered from too ("Unsupported value: 'temperature' does
  not support 0.7 with this model. Only the default (1) value is
  supported.", from OpenAI-family models via the ANL Argo proxy). The
  recovery existed but was gated on `except APIStatusError`, and an error
  delivered *inside* an SSE stream — HTTP 200, then an error event, which
  is how that proxy reports an upstream 400 — reaches the SDK's
  status-less base error class instead. It fell through to "unexpected
  provider error" with no retry, even though the message said exactly
  which parameter to drop. Every error branch now asks, and eligibility
  depends on what the message says rather than on how the SDK wrapped it.
- A model that rejects `temperature` no longer fails the turn. Newer
  Claude models answer the parameter with a 400 ("`temperature` is
  deprecated for this model") — and the ANL Argo proxy relays that inside
  its own 200 — which surfaced as a provider error with no way to fix it
  from a profile, since the profile could only override `temperature`,
  never omit it. Both providers now drop the offending sampling parameter,
  retry the request once, and remember the rejection for the rest of the
  session; an error about anything else still surfaces unchanged.

### Changed

- AIDA no longer invents a `temperature`. A provider profile that doesn't
  set one now sends **no** temperature and lets the endpoint apply its own
  default; previously an unset field silently became 0.7 on every request.
  That invented value is the root of the whole "unsupported temperature"
  class of failure — models that fix temperature at their own default
  reject 0.7 outright, and no client can know statically which models
  those are. Profiles that *do* set a temperature are unaffected, and the
  drop-and-retry recovery still covers a value a model won't take. Set
  `temperature: 0.7` explicitly on a profile to keep the old behavior.
- The "Scratch folder" system-prompt paragraph (`build_workspace_context_block`)
  now tells the model what to do when an MCP tool rejects its scratch-folder
  path — some servers (browser-automation tools like Playwright MCP
  especially) sandbox their own separate output directory and reject a
  path built from AIDA's scratch folder outright. New
  [mcp-servers.md](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/mcp-servers.html) section on the failure mode and
  the fix.

## [0.1.0b2] - 2026-08-29

### Added

- Context-window management: token-aware history budget per provider
  profile, context-fullness display in the CLI and GUI status bar, and
  automatic + manual (`/compact`, **Compact Conversation**) conversation
  summarization when a session runs low on context. See
  [`docs/reference/context-and-limits.md`](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/reference/context-and-limits.html) and
  `planning/completed/COMPLETED.md` §6.
- One-click pyIrena MCP setup: `aida mcp add-pyirena` / `aida mcp
  find-pyirena` and an **Add pyIrena…** button in the MCP management
  dialog, which detect an installed `pyirena-mcp`, write its server
  config, and install the matching bundled skills. See
  [`docs/guides/pyirena.md`](https://jilavsky-docs.readthedocs.io/projects/aida/en/latest/guides/pyirena.html) and `planning/completed/COMPLETED.md` §4.
- Estimated tool count per MCP group in the Groups dialog, summed over
  each group's running member servers.
- `{{image:ARTIFACT_ID}}` placeholder support in `write_markdown_report`
  and `write_docx_report`, letting the model place an image at a specific
  point in a report body instead of always after it.
- **Install Bundled Skills…** button in the Skills dialog, installing
  AIDA's sample skills without needing `add-pyirena` first.
- This changelog.

### Changed

- `AnthropicProvider.ping()` (used by `aida doctor` and profile
  validation) now calls the free `models.list` endpoint instead of a
  paid 1-token completion.

### Fixed

- Five bugs from a pre-beta review round: duplicated FastMCP tool-result
  payloads counted twice against the context budget; `aida workspace
  edit` silently wiping `quick_tasks`/`script_timeout_seconds` on an
  unrelated one-flag edit; a truncated OpenAI-compatible stream producing
  an empty reply instead of the text that had already arrived; MCP
  subprocesses leaking on a startup error path other than the one that
  was handled; source folders on an unmounted share being fabricated as
  empty local directories. See `planning/completed/COMPLETED.md` §3.

## [0.1.0b1] - 2026-08-28

Initial public beta. Phases 1-9 of `PLAN.md`: config and diagnostics, the
provider layer and agent loop, MCP with typed artifacts, persistence and
workspaces, the PySide6 GUI, documents and the safety model, MCP
management UI, RAG, and coding/scripting. See the README's "What it does"
for the feature summary as of this release, and `planning/completed/COMPLETED.md`
§§1-2 for the full build history behind it.

## [0.0.1] - 2026-08-18

Earliest tagged snapshot, pre-beta.

[Unreleased]: https://github.com/jilavsky/aida/compare/v1.1.5...HEAD
[1.1.5]: https://github.com/jilavsky/aida/compare/v1.1.4...v1.1.5
[1.1.4]: https://github.com/jilavsky/aida/compare/v1.1.3...v1.1.4
[1.1.3]: https://github.com/jilavsky/aida/compare/v1.1.2...v1.1.3
[1.1.2]: https://github.com/jilavsky/aida/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/jilavsky/aida/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/jilavsky/aida/compare/v1.0.1...v1.1.0
[1.0.1]: https://github.com/jilavsky/aida/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/jilavsky/aida/compare/v0.2.0...v1.0.0
[0.2.0]: https://github.com/jilavsky/aida/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/jilavsky/aida/compare/v0.0.1b7...v0.1.0
[0.1.0b7]: https://github.com/jilavsky/aida/compare/v0.1.0b6...v0.1.0b7
[0.1.0b6]: https://github.com/jilavsky/aida/compare/v0.1.0b5...v0.1.0b6
[0.1.0b5]: https://github.com/jilavsky/aida/compare/v0.1.0b4...v0.1.0b5
[0.1.0b4]: https://github.com/jilavsky/aida/compare/v0.1.0b3...v0.1.0b4
[0.1.0b3]: https://github.com/jilavsky/aida/compare/v0.1.0b2...v0.1.0b3
[0.1.0b2]: https://github.com/jilavsky/aida/compare/v0.1.0b1...v0.1.0b2
[0.1.0b1]: https://github.com/jilavsky/aida/compare/v0.0.1...v0.1.0b1
[0.0.1]: https://github.com/jilavsky/aida/releases/tag/v0.0.1
