(workspaces)=
# Workspaces

> **Status: 1.1.3.** In daily use at APS beamlines 12-ID/9-ID. Config
> formats and CLI commands are stable: from here, a breaking change to
> either means a new major version, and every change is dated in
> [`CHANGELOG.md`](https://github.com/jilavsky/aida/blob/main/CHANGELOG.md). See [`TODO.md`](https://github.com/jilavsky/aida/blob/main/TODO.md) for what
> is still open.

**Related:** [safety-and-permissions.md](../reference/safety-and-permissions.md) · [mcp-servers.md](../reference/mcp-servers.md) · [coding-and-scripting.md](coding-and-scripting.md) · [knowledge-bases.md](knowledge-bases.md)

(workspaces-what)=
## What a workspace is

A workspace is a named bundle of everything AIDA needs to work on one
project: which provider profile to talk to, which folders it can read from
and write to, which MCP servers and skills are available, which knowledge
bases it can search, how cautious it should be about writes/deletes/commands,
and how it's allowed to run Python/shell scripts. Instead of re-specifying
all of that on every session, you pick one workspace by name and get the
whole environment at once.

Workspaces live in `~/.aida/workspaces.yaml`, keyed by name. You can manage
them with the `aida workspace` CLI or, for the parts that already have an
editor, from the GUI's **Configure** menu.

(workspaces-fields)=
## Fields

| Field | Default | What it does |
|---|---|---|
| `profile` | `None` | Provider profile name from `providers.yaml` this workspace uses. |
| `source_folders` | `[]` | Folders this workspace may read from. |
| `target_folder` | `None` | Folder this workspace writes results into. |
| `sidecar_folder_name` | `"figures"` | Subfolder under `target_folder` where generated report images get copied (Obsidian-style attachments folder). |
| `mcp_group` | `"none"` | Named MCP server group from `mcp.json` enabled for this workspace — see [mcp-servers.md](../reference/mcp-servers.md). |
| `skills` | `[]` | Skill names available to this workspace. See [skills.md](skills.md). |
| `system_prompt` | `None` | Extra system prompt text appended for this workspace. |
| `safety` | `"confirm"` | `"confirm"` (ask before every write/delete) or `"relaxed"` (only asks for actions outside the workspace's allowed folders) — see [safety-and-permissions.md](../reference/safety-and-permissions.md). |
| `knowledge_bases` | `[]` | Names into `knowledge.yaml`'s knowledge bases this workspace can search — see [knowledge-bases.md](knowledge-bases.md). |
| `command_allowlist` | `[]` | Shell/Python invocations `run_command` may run without confirmation, unioned with `config.yaml`'s global list — see [safety-and-permissions.md](../reference/safety-and-permissions.md). |
| `python_interpreter` | `None` | Path to a conda/venv `python` executable used for `run_python_script`; `None` uses whatever AIDA itself runs under — see [coding-and-scripting.md](coding-and-scripting.md). |
| `scripting_enabled` | `True` | On/off switch for `run_python_script`/`run_command` in this workspace — see [coding-and-scripting.md](coding-and-scripting.md). |
| `templates_dir` | `None` | Folder of `.py` code templates offered to this workspace; `None` means no templates — see [coding-and-scripting.md](coding-and-scripting.md). |
| `saved_scripts_dir` | `None` | Where the Code Editor saves scripts; `None` defaults to `<target_folder>/saved_scripts` — see [coding-and-scripting.md](coding-and-scripting.md). |
| `quick_tasks` | `[]` | Up to ten named prompt templates for this workspace's routine jobs, shown in the GUI's **Quick Tasks** panel — see [gui-overview.md](../getting-started/gui-overview.md). Each entry is a `name`/`text` pair; managed from the panel's right-click menu, no CLI flag. |
% CHECK(Jan): the table has no row for `notes` (the "Workspace Notes" panel), a WorkspaceConfig field.
| `script_timeout_seconds` | `30.0` | Seconds a `run_python_script`/`run_command` invocation gets before its subprocess is killed — a true per-workspace ceiling (a model-requested longer timeout is capped at this, not honored unbounded) — see [coding-and-scripting.md](coding-and-scripting.md). |

(workspaces-cli)=
## CLI usage

```bash
aida workspace list                 # names + profile + mcp_group, one line each
aida workspace show <name>          # full field dump + validation warnings
aida workspace new <name> [flags]   # create — refuses if the name already exists
aida workspace edit <name> [flags]  # update — requires the name to already exist
```

`new` and `edit` share the same flags (`--profile`, `--source-folders`,
`--target-folder`, `--sidecar-folder-name`, `--mcp-group`, `--skills`,
`--knowledge-bases`, `--system-prompt`, `--safety`, `--command-allowlist`,
`--python-interpreter`, `--scripting-enabled`/`--no-scripting-enabled`,
`--templates-dir`, `--saved-scripts-dir`), but they behave differently for a
flag you don't pass: on `new`, an unset flag falls back to that field's real
default (e.g. `safety` becomes `"confirm"`, `scripting_enabled` becomes
`True`); on `edit`, an unset flag leaves the existing value untouched — only
the flags you actually pass get changed.

`script_timeout_seconds` and `quick_tasks` have no `new`/`edit` flag (and
`aida workspace show` doesn't print them). `new` therefore creates a
workspace with the defaults for both; `edit` **preserves** whatever they
were set to, along with any other field you didn't pass a flag for. Set
them from the GUI — the **Workspaces…** dialog for the timeout, the Quick
Tasks panel for the tasks — or by editing `workspaces.yaml` directly.

Example — create a workspace with a couple of flags, then tweak one field
afterward:

```bash
aida workspace new usaxs-review \
    --profile argo-claude \
    --source-folders "/Volumes/data/USAXS_2026_08" \
    --target-folder "~/Documents/Aida/usaxs-review" \
    --safety relaxed

# later, just change the safety mode — everything else stays as-is
aida workspace edit usaxs-review --safety confirm
```

(workspaces-gui)=
## GUI usage

The toolbar's **workspace selector** dropdown lists every configured
workspace plus a `(no workspace)` option. Picking a different one always
starts a new conversation, and asks for confirmation first — switching
workspaces mid-conversation isn't supported.

Two sections of the session column edit the active workspace:

**Folders**

- **Source folders** (the agent reads them) — one row per folder; a long
  path is shortened in the middle, with the full path in its tooltip, and
  the row's **✕** removes it. **Add…** opens a folder picker; its menu also
  lists the folders your other workspaces use. Folders dropped on the
  section from Finder or Explorer are added too.
- **Target folder** (the agent writes there) — with **Change…**.

Right-click a folder to open it in Finder or Explorer, or to copy its path.
A folder that cannot be reached now (a drive or share that is not mounted,
a mistyped path) is marked ⚠.

**Security**

- **Safety mode** — **Ask before changes (confirm)** or **Work without
  asking (relaxed)** (see
  [safety-and-permissions.md](../reference/safety-and-permissions.md)).
  Switching to relaxed shows the same one-time warning as the workspace
  editor; cancel it and nothing changes. While relaxed mode is on, the
  status bar shows **Work without asking (relaxed)** in orange; click it to
  open this section.
- **Allow running scripts and commands** — off, the agent has no
  `run_python_script` or `run_command` in this workspace.
- **Python** — the interpreter `run_python_script` uses. **Choose ▼**
  lists the Python environments found on this computer, such as every
  conda environment beside the one AIDA runs under, and ends with
  **Browse for a File…** for any other Python. **Test** runs the interpreter and shows
  its version and whether pyIrena imports there ("Python 3.12.4 · pyIrena
  1.3.1"). The workspace editor's Python field works the same way.
- **Allowed commands** — the `run_command` patterns that need no
  confirmation. **Add** starts a new row, a double-click edits a row, and
  **Remove** (or Delete) drops the selected rows. Commands allowed in every
  workspace (Settings) are listed below, read-only.

The sidecar folder name is set in the workspace editor
(**Configure → Workspaces… → Edit…**).

A source or target folder you add here takes effect in the **running chat
immediately**: the agent is allowed to read and write there, and it is told
the new paths (they appear in its `# Workspace folders` instructions), so
you can say "the data is in the source folder" rather than pasting full
paths. A one-line notice on the next message tells it the folders changed,
and the panel shows *Applied to this chat* until you save.

Everything in **Security** works the same way: a command you add stops
needing confirmation in the running chat straight away, the next script
runs with the new interpreter, a safety-mode switch applies from the next
tool call, and the agent is told about each change.

Saving is about *future* chats: nothing is written to `workspaces.yaml`
until you click **Save to Workspace**, in either section; the two save
together, and they write only the Folders and Security settings you
changed in this window. A setting saved meanwhile from another AIDA window
or **Configure → Workspaces…** is kept, and the sections and the running
chat take it in (the status bar says which); edits to the folder list or
the allowed commands on both sides are combined. Only a setting changed to
different values in both places is asked about: **Save Mine**, **Keep the
Saved** or **Cancel**. A new chat starts from the saved workspace. **New Chat** and switching workspace
say so when there are unsaved changes, which are then discarded; so is
closing the app. The one exception is **Always Allow…** on a command's
confirmation dialog, which saves that one pattern at once (see
[safety-and-permissions.md](../reference/safety-and-permissions.md)).

The other sections save on their own and only their own part of the
workspace: notes and quick tasks as you change them, skills with their
**Save to Workspace**. None of them saves an unsaved Folders or Security
change along the way. A change you make to the active workspace in
**Configure → Workspaces…** shows in the Folders and Security sections
when the dialog closes and applies to the running chat, next to any
unsaved changes the sections hold to other settings. AIDA asks which to
keep only when the dialog and the sections set the same setting
differently.

One limit: MCP servers that were started with folder paths of their own
(`--output-dir`-style arguments) keep the paths they were launched with
until they are restarted. AIDA's own file, document and script tools pick
up the new folders right away.

(workspaces-dialog)=
### The Workspaces dialog

```{figure} img/workspaces/workspaces-01-management.png
:alt: The Workspaces dialog. On the left a list with notebook and saxs-analysis, saxs-analysis selected, and the buttons Add, Edit and Remove; on the right a Details box listing every field of saxs-analysis, from profile local-ollama and its folders to quick_tasks and notes.

**Configure → Workspaces…**: every saved workspace, with all fields of the selected one.
```

Separately, **Configure → Workspaces…** opens the Workspace
Management dialog — Add…/Edit…/Remove… against the full list of saved
workspaces, persisted immediately (no "Save to Workspace" step). Its
Add/Edit form covers every field the Folders and Security sections have no control for
at all: `profile`, `mcp_group`, `skills`, `knowledge_bases`,
`system_prompt`, `safety`, and a **Scripting** group holding
`scripting_enabled`, `python_interpreter`, `command_allowlist`, the
**Script/command timeout** spinner (1-3600s) for `script_timeout_seconds`,
and folder pickers for `templates_dir` and `saved_scripts_dir`.

```{figure} img/workspaces/workspaces-02-edit-form.png
:alt: The Edit Workspace form for saxs-analysis, scrolled to the top. Fields for name, profile, source folders as a list with Add Folder…, Type a Path and Remove buttons, target folder, sidecar folder name, MCP group, skills and knowledge bases as tick lists, safety mode, system prompt with a Use a File Reference button, and the Scripting group with enabled, Python interpreter, command allowlist, script and command timeout and templates folder. OK and Cancel at the bottom.

**Edit…** on `saxs-analysis`: the form scrolls; OK and Cancel stay visible.
```

The only two fields it does not edit are `quick_tasks` and `notes`, each of
which has its own panel in the main window; both survive an edit here
untouched.

**Source folders** in the form is a list: **Add Folder…** opens a folder
picker, **Type a Path** adds a row to type into (for a `{user}` placeholder,
say), **Remove** drops the selected rows, and folders dropped from Finder or
Explorer are added. Double-click a row to edit it.

You can paste folder paths into the form exactly as you copied them. When
you press OK, AIDA removes the extras that copying adds: surrounding quotes
(Windows Explorer's "Copy as path"), shell backslash escapes on macOS and
Linux (`Mobile\ Documents` becomes `Mobile Documents`), and a `file://`
prefix. This applies to the source and target folders, the Python
interpreter and both scripting folders, and also to `aida workspace new`
and `aida workspace edit`. If a workspace saved before this still holds
such a path, its "not currently reachable" warning names the cleaned path.
Open the workspace with **Edit…** and press OK to save it.

(workspaces-example)=
## Full example

See [`examples/config/workspaces.yaml`](https://github.com/jilavsky/aida/blob/main/examples/config/workspaces.yaml)
for a fully commented, worked example with two workspaces.
