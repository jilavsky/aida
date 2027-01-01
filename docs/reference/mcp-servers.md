(mcp-servers)=
# MCP servers

**Related:** [workspaces.md](../guides/workspaces.md) · [safety-and-permissions.md](safety-and-permissions.md) · [context-and-limits.md](context-and-limits.md)


## Shortcut: pyIrena, Bernardyn and Matilda

If pyIrena is what you're here for, skip the manual setup below —
`aida mcp add-pyirena` (or the MCP dialog's **Add pyIrena…** button) finds
it and configures the server, its group, and its skills in one step. See
[pyirena.md](../guides/pyirena.md).

`aida mcp add-bernardyn` (or **Add Bernardyn…**) does the same for
[Bernardyn](https://github.com/jilavsky/Bernardyn)'s five publication-figure
tools — see [bernardyn.md](../guides/bernardyn.md). On the first-run onboarding
screen, one button adds whichever of the two it detects.

`aida mcp add-matilda` configures [Matilda](https://github.com/APS-USAXS/Matilda)'s
server: re-reducing USAXS/SAXS/WAXS data, instrument checks and tune scans,
with its Channel Access and data-root settings and its skills — see
[matilda.md](../guides/matilda.md). It has no GUI button yet.

The rest of this file covers adding any other MCP server by hand.

## What an MCP server is

An **MCP server** is an external process (pyIrena's tool server, an
instrument-control server, a web-search server, ...) that AIDA talks to over
the [Model Context Protocol](https://modelcontextprotocol.io/) to get extra
tools beyond AIDA's small set of built-ins. Servers are configured in
`~/.aida/mcp.json`, either by hand, via `aida mcp ...`, or via the
**MCP Servers…** dialog in the GUI.

## `mcp.json` shape

`mcp.json` starts from the same `{"mcpServers": {...}}` shape Claude Desktop
and other MCP clients use, so a config you already have elsewhere is
portable — see [Importing an existing config](#importing-an-existing-config-including-claude-desktop).
Each server entry is either a **stdio** server (the standard
`command`/`args`/`env`, launched as a local subprocess) or a **remote http**
server (`url`, optionally `headers`) — see
[Remote HTTP MCP servers](#remote-http-mcp-servers) below — plus AIDA's own
extensions that other clients simply ignore:

| Field | Standard/AIDA | Meaning |
|---|---|---|
| `command` | standard | Executable to launch (stdio transport, the default) |
| `args` | standard | Command-line arguments, in order (stdio transport) |
| `env` | standard | Environment variables passed to the subprocess (stdio transport). A value of `keyring:NAME` or `secret:NAME` defers to the OS keychain instead of a plaintext value — see [Storing secrets in the OS keychain](#storing-secrets-in-the-os-keychain) |
| `type` | AIDA | Transport: `"stdio"` (default) or `"http"` |
| `url` | AIDA | Server endpoint (http transport) |
| `headers` | AIDA | HTTP headers sent on every request (http transport), e.g. a bearer token — supports the same `keyring:NAME`/`secret:NAME` values as `env` |
| `groups` | AIDA | Named group(s) this server belongs to (see [Groups](#groups)) |
| `skills` | AIDA | Skill file names to load into context when this server is active |
| `disabled_tools` | AIDA | Tool names hidden from the model entirely (see [Per-tool permissions](#per-tool-permissions)) |
| `confirm_tools` | AIDA | Tool names that always require confirmation before a call |

% CHECK(Jan): McpServerConfig also has `timeout_seconds` (the server form's "Timeout" row, and
% the per-call bound mentioned in getting-started/gui-overview.md "Stopping a turn"); it is not in
% this table.

```json
{
  "mcpServers": {
    "pyirena-mcp": {
      "command": "/opt/conda/envs/pyirena/bin/pyirena-mcp",
      "args": [],
      "env": {},
      "groups": ["pyirena-analysis"],
      "skills": ["pyirena-usage"]
    }
  }
}
```

Any key AIDA doesn't model itself (a Claude-Desktop export routinely has
`disabled`, `autoApprove`, `cwd`, etc.) is preserved verbatim in an internal
`extra` bucket rather than discarded — loading a real-world config never
errors, and saving it back out afterward (an edit via CLI or GUI) never
silently drops fields the file already had.

## Remote HTTP MCP servers

Most MCP servers run as a local subprocess AIDA launches itself (the stdio
transport above). Some instead run as a standing service reachable over the
network — an instrument-control server on the beamline machine, say, that
several staff laptops need to reach — and speak the
[streamable-HTTP](https://modelcontextprotocol.io/) transport instead.
Point AIDA at one with `"type": "http"` and `"url"` instead of
`command`/`args`/`env`:

```json
{
  "mcpServers": {
    "usaxscontrol-instrument": {
      "type": "http",
      "url": "https://usaxscontrol.example:8765/mcp",
      "headers": {
        "Authorization": "Bearer keyring:usaxscontrol_token"
      },
      "groups": ["instrument-status"]
    }
  }
}
```

`groups`/`skills`/`disabled_tools`/`confirm_tools` and the CLI's `test`/GUI's
**Test Connection** all work identically regardless of transport — AIDA
starts, stops, and calls tools on an http server exactly the way it does a
stdio one, the only difference is *how* it connects. Equivalent CLI form:

```bash
aida mcp server add usaxscontrol-instrument \
  --type http \
  --url https://usaxscontrol.example:8765/mcp \
  --header "Authorization=Bearer keyring:usaxscontrol_token" \
  --groups instrument-status
```

The server itself is unaffected by any of this — whether AIDA (or any other
MCP client) reaches it over stdio or http is entirely the connecting
client's choice; a server that supports streamable-HTTP typically offers it
via a `--transport http` flag of its own (check that server's docs).

Adding a remote server is treated as trusting it, the same as a local one:
its tools run without asking, and the agent's tool arguments are sent to
that URL. List a tool in `confirm_tools` (see
[Per-tool permissions](#per-tool-permissions)) if you want to approve each
call.

## Adding a server via CLI

```bash
aida mcp server add pyirena-mcp \
  --command /opt/conda/envs/pyirena/bin/pyirena-mcp \
  --groups pyirena-analysis \
  --skills pyirena-usage
```

`--arg` and `--env` are repeatable flags for servers that need command-line
arguments or environment variables:

```bash
aida mcp server add bait-mcp \
  --command /opt/conda/envs/bait/bin/bait-mcp \
  --arg=--config --arg /etc/bait/instrument.yaml \
  --env BAIT_LOG_LEVEL=INFO \
  --groups instrument-control
```

An argument that itself starts with `-` is written `--arg=--config`; `--arg --config` is
rejected ("argument --arg: expected one argument").

`--header` is the http-transport equivalent of `--env` (also repeatable) —
see [Remote HTTP MCP servers](#remote-http-mcp-servers) above.

`--groups` and `--skills` each take a comma-separated list. Other useful
subcommands:

```bash
aida mcp server list                 # one line per configured server
aida mcp server show pyirena-mcp     # full config for one server
aida mcp server edit pyirena-mcp --groups pyirena-analysis,pyirena-fitting
aida mcp server rename pyirena-mcp pyirena   # also rewrites pre-approved tool names
aida mcp add-anisa                   # one-click setups: add-pyirena, add-bernardyn, add-matilda
aida mcp server remove pyirena-mcp   # prompts unless --yes is given
```

`aida mcp server edit` only changes the flags you pass — an omitted flag
leaves that field as-is. One CLI-only limitation: because `--arg`/`--env`
are repeatable flags, there's no way to explicitly clear a server's `args`
or `env` back to empty via `edit` (only to leave them unchanged, or replace
them with one or more new values) — do that from the GUI's form instead,
where zero lines simply means empty.

### Importing an existing config (including Claude Desktop)

```bash
aida mcp import ~/Library/Application\ Support/Claude/claude_desktop_config.json
```

This merges the file's servers into your existing `mcp.json` **without
clobbering anything** — a server name already configured in AIDA is left
untouched by default, and reported as skipped. To replace specific
already-configured servers with the imported version instead, name them
explicitly:

```bash
aida mcp import ~/path/to/mcp.json --overwrite pyirena-mcp,bait-mcp
```

### Testing a server

```bash
aida mcp test pyirena-mcp
```

This actually launches the server, initializes the connection, and lists
its tools — `OK — 12 tool(s), 0.34s` (or `FAILED — <error>`) rather than
just checking that the config entry exists.

### Storing secrets in the OS keychain

Any `env` value can be written as `keyring:NAME` or `secret:NAME` (both
accepted — `keyring:` reads more naturally standalone, `secret:` mirrors
provider profiles' own `secret_ref` terminology) instead of a plaintext
value. AIDA resolves it via the same `aida.config.secrets` store the model
providers use — the OS keychain, or an `AIDA_SECRET_<NAME>` environment
variable as a fallback — right before launching the server subprocess, so
the real value never sits in `mcp.json` at all. A reference to a name with
nothing stored under it fails that one server's startup with a clear
message rather than launching a subprocess that's silently missing a
credential it needs.

```bash
aida config secret set pyirena_api_key
```

then in `mcp.json`:

```json
{"env": {"PYIRENA_API_KEY": "keyring:pyirena_api_key"}}
```

The GUI's Add/Edit Server form has a **Store Value in Keychain…** button
next to the Env field (and, for an http-transport server, an identical one
next to the Headers field): pick which `KEY=VALUE` line to convert, name it
in the keychain, enter the value once, and the form swaps that line for
`KEY=keyring:name` for you.

(mcp-servers-gui)=
## Adding/editing via the GUI

**Configure → MCP Servers…** opens the `McpManagementDialog`, a
full front end over the same `mcp.json` the CLI edits (changes are saved
immediately, no separate "Save" step for most actions).

```{figure} img/mcp-servers/mcp-servers-01-dialog.png
:alt: The MCP Servers dialog. On the left the server list (pyirena stopped, usaxscontrol-instrument stopped) and below it the buttons in three headed groups, two per row: Add a server (Add Server, Import mcp.json, Add pyIrena, Add Bernardyn, Add Anisa), Selected server (Start, Stop, Restart, Test Connection, Rename, Remove) and All servers (Groups, Skills). On the right the Details, Tools and Log tabs; Details shows the pyirena server's command, env, groups and skills, with an Edit button. Numbered circles mark the parts described in the legend.

**Configure → MCP Servers…** with two configured servers, neither running.
```

1. **Server list**, with each server's live state.
2. *Add a server*: **Add Server…**, **Import mcp.json…** and the one-click
   **Add pyIrena…**, **Add Bernardyn…** and **Add Anisa…**.
3. *Selected server*: **Start / Stop / Restart**, **Rename…** and **Remove…**.
4. **Test Connection**, in the same group.
5. *All servers*: **Groups…** and **Skills…**.
6. **Details / Tools / Log** tabs for the selected server.
7. **Edit…** opens the server form.

```{figure} img/mcp-servers/mcp-servers-02-server-form.png
:alt: The Edit Server form for pyirena. Name, Type stdio, Command /opt/conda/envs/pyirena/bin/pyirena-mcp, an empty Args box, an Env box showing PYIRENA_MAX_ARRAY_POINTS=*** with Hide values ticked and a Store Value in Keychain button, a Groups checklist with pyirena-analysis ticked and a New group name box, a Skills checklist with pyirena-usage and saxs-basics ticked, and a Timeout row with an Override checkbox. (A Wait on Stop checkbox, added since, sits below it.)

**Edit…** on the `pyirena` server. Env values are hidden while **Hide values** is ticked.
```

- **Add Server…** opens a form with fields for name, a **Type** dropdown
  (stdio/http) that shows only the fields relevant to the chosen transport,
  command/args/env for stdio (or url/headers for http — both `env` and
  `headers` have a "Hide values" toggle to mask them on screen and a
  **Store Value in Keychain…** button — see
  [Storing secrets in the OS keychain](#storing-secrets-in-the-os-keychain)),
  and checkable lists for **groups** (with an inline "add a new group" box)
  and **skills**. **Edit…** opens the same form pre-filled for the selected
  server (name isn't editable once created).
- **Rename…** renames the selected server and every pre-approved tool
  name (in workflows and schedules) and tool result limit that names its
  tools (`pyirena__fit` becomes `pyirena-mcp__fit`); its groups, skills and
  tool permissions move with it. A running server is started again under
  the new name. **Remove…** first lists what still uses the server,
  including workspaces whose MCP group only this server is in.
- **Start / Stop / Restart** control the server's live subprocess for the
  current session, without restarting the whole app. Starting multiple
  servers at once (e.g. at workspace launch) launches them concurrently
  rather than one after another, so N servers cost roughly the slowest
  single handshake, not the sum of all of them; one server failing to
  start still leaves the rest running normally. If a server's process
  crashes during a chat, its next tool call tells the model (and you) that
  it has stopped, and the server shows as stopped here: select it and
  click **Restart**. In `aida chat`, start a new chat.
- **Test Connection** does the same initialize-and-list-tools check as
  `aida mcp test`, reporting tool count and timing (or the error).
- **Import mcp.json…** file-picks a config and merges it the same
  "skip conflicts unless you say otherwise" way as `aida mcp import` — if
  imported names collide with existing servers, the dialog asks whether to
  overwrite them.
% SCREENSHOT mcp-servers-03-tools-tab: the Tools tab of a running pyIrena server (Start it
% first), a few tools with Enabled / Confirm before run ticked and unticked, and the Save Tool
% Permissions button. Needs a real pyirena-mcp install.
- **Tools tab** lists every tool the server exposes (discovered by
  starting or testing the server) with two checkboxes per tool: **Enabled**
  and **Confirm before run** — the GUI equivalent of `disabled_tools` and
  `confirm_tools`. Click **Save Tool Permissions** to persist. Note: if the
  server is currently running, a permission change here only takes effect
  once the server is restarted (the dialog does this for you automatically
  after saving) — a live session already has the old tool set merged in.
- **Log tab** shows recent tool calls for the selected server (tool name,
  ok/error, duration); double-click a row to see the raw JSON (arguments,
  full result content, error message) in a copyable inspector.
- **Skills…** opens a browser over `~/.aida/skills/`: list, preview
  (rendered Markdown), open in your external editor, or create a new skill
  from a blank template. The folder's full path is printed at the top with
  an **Open Folder** button beside it — `~/.aida` is hidden in Finder and
  Explorer by default, and a skill is a plain Markdown file you are meant
  to be able to drop in, edit or delete yourself. **File → Open Skills
  Folder** in the main window does the same thing without opening this
  dialog first.
- **Groups…** opens an editor listing every group name currently in use,
  its member servers and the workspaces that use it, with **Add Group…**,
  **Rename…**, **Delete…** and **Use in Workspace…** — see below.

## Groups

A group is **not** a separately stored list — it's just a name that one or
more servers happen to list in their own `groups` field. `aida mcp group
list` (or the GUI's Groups… dialog) simply scans every configured server
and reports which group names are referenced and by whom. Renaming a
group (`aida mcp group rename <old> <new>`, or **Rename…** in Groups…)
rewrites the name in every server's `groups` list and in every workspace
and workflow that uses the group, so they keep their tools; renaming onto
an existing group merges the two. Deleting one (`aida mcp group delete
<name>`) removes it from every server's `groups` list — there is no
registry entry to update separately.

Because a group is purely derived from who references it, a group with
zero members can't be represented at all — there's nothing to "create" in
isolation. So creating one always means naming it *and* picking at least
one existing server for it in the same step:

```bash
aida mcp group add pyirena-analysis --servers pyirena-mcp,bait-mcp
```

`--servers` is a comma-separated list of already-configured server names;
an unknown name is rejected rather than silently skipped. Naming an
existing group adds the given servers to it instead of erroring. In the
GUI, the Groups… dialog's **Add Group…** button opens a small picker (a
name field plus a checklist of every configured server) — this is also
reachable one server at a time from that server's own Add/Edit form via
its inline "add a new group" box, but the Groups… dialog's version handles
several servers at once. Picking a name that already exists asks for
confirmation before adding the checked servers to it.

A [workspace](../guides/workspaces.md) picks exactly one group via
`WorkspaceConfig.mcp_group`; every server listing that group name is
started and offered to the model for that workspace's sessions. The
sentinel value `"none"` (the default) means no MCP servers/tools at all for
that workspace, not a group literally named "none".

To set it from the MCP dialog, select the group in **Groups…** and click
**Use in Workspace…**, then pick the workspace (the one open in the window
is offered first). Only the workspace's MCP group is saved; nothing else
in it changes. It applies from that workspace's next conversation, so
click **New Chat** to use it now. The workspace editor sets the same
field.

The rationale for grouping rather than "just turn on every configured
server everywhere": every tool's schema is sent on every request (pyIrena's
28 tools alone are ~5,500 tokens), which overloads a small local model's
context and tool-selection ability when most of those tools are irrelevant to the task at hand. Grouping lets
each workspace opt into only the servers/tools it actually needs.

## Per-tool permissions

Independent of groups, each server has two tool-level lists:

- **`disabled_tools`** — the model never even sees these tools' schemas.
  A disabled tool is invisible, not merely refused if called.
- **`confirm_tools`** — every call to one of these tools requires an
  explicit confirmation first, regardless of the workspace's safety mode
  (`relaxed` or `confirm` — see [safety-and-permissions.md](safety-and-permissions.md)).
  Useful for a tool whose risk isn't about the filesystem at all, e.g. a
  write to instrument hardware.

  In `aida-gui` the confirmation names the tool and lists its arguments in
  a table, one row each, with the values in bold, so for a PV write the PV
  name and the value are the first things you read. Text values are shown
  without quotes, exactly as the model sent them; numbers, `true`/`false`
  and `null` as the server receives them. **Deny** is the default.
  **Allow for This Chat** stops asking about that tool, with any
  arguments, until the chat ends. The terminal (`aida chat`) still shows
  the call on one line.

**Wait on Stop** (a checkbox in the server's form, `wait_on_stop: true`
in `mcp.json`) decides what Stop does during one of the server's calls.
Off (the default), Stop ends the turn at once and leaves the call running
in the background; how it ended shows in the status bar and the Log tab
when it does. On, Stop waits for the call to finish, which is what an
instrument needs: leaving a call running never stops the server's work,
and the next command should not go to an instrument that is still busy.
Tools in `confirm_tools` are always waited for. The one-click EPICS staff
and Matilda setups turn Wait on Stop on.

CLI: `aida mcp server disable-tool <server> <tool>` / `enable-tool` /
`confirm-tool` / `unconfirm-tool`. GUI: the Tools tab's two checkboxes per
tool, described above.

## Setting up web search

There is deliberately **no built-in `web_search` tool** in AIDA. Instead,
point a workspace's `mcp_group` at a community web-search MCP server —
Brave Search, Tavily, or similar, using your own account/API key — exactly
the same way you'd add and group any other MCP server described above. The
exact `--command`/`--arg` values depend on which search server you install
(check its own docs), but the shape is the same as any other server, e.g.:

```text
aida mcp server add brave-search \
  --command npx \
  --arg -y --arg <the search server's package name> \
  --env BRAVE_API_KEY=your-key-here \
  --groups web-search
```

Then set `mcp_group: web-search` on the workspace(s) that should have it
(see [workspaces.md](../guides/workspaces.md)).

This is different from `fetch_url`, which **is** a small built-in tool (no
MCP server needed) that fetches a page's readable text — but it always
requires confirmation on every single call, with no per-workspace on/off
switch, since sending a URL out to the network is exactly the kind of
action [safety-and-permissions.md](safety-and-permissions.md) always asks
about.

## Servers with their own file sandbox (e.g. Playwright)

AIDA gives every MCP server a shared **scratch folder** (`~/.aida/tmp` by
default) as its process working directory, and tells the model to prefer
building absolute paths there for a tool's file arguments (screenshots,
downloads, saved snapshots) — see
[context-and-limits.md](context-and-limits.md). Most servers just write
wherever they're told and this is enough.

Browser-automation servers like Playwright MCP are the common exception:
they're typically configured with their *own* `--output-dir` (or
equivalent) as a security sandbox, independent of AIDA's scratch folder
entirely. If the model passes an absolute scratch-folder path to one of
these, you'll see the tool call fail with something like:

```
File access denied: /Users/you/.aida/tmp/whatever.yml is outside allowed
roots. Allowed roots: /path/to/your/output-dir, /path/to/your/output-dir/.playwright-mcp
```

That error is coming from the server itself, not AIDA's own safety model —
there's nothing to add to `allowed_folders` in `config.yaml` for it. Two
ways to fix it:

- **Tell the model where to save, in the conversation** — "save that to
  `<your configured output-dir>`" (or a bare filename with no directory;
  most such servers resolve a relative path against their own configured
  output dir, not AIDA's scratch folder). One message is usually enough to
  get past it.
- **Point the server's own output-dir at your workspace's target/temp
  folder** when you configure it, if you'd rather AIDA's scratch-folder
  advice and the server's sandbox agree — check that server's own docs for
  the exact flag/env var (Playwright MCP uses `--output-dir`).

## Full example

See [`examples/config/mcp.json`](https://github.com/jilavsky/aida/blob/main/examples/config/mcp.json) in the repo
for a fully commented, complete `mcp.json` covering a pyIrena analysis
server and an instrument-control server, each in their own group.
