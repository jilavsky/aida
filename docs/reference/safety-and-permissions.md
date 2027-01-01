(safety-and-permissions)=
# Safety and permissions

**Related:** [workspaces.md](../guides/workspaces.md) · [coding-and-scripting.md](../guides/coding-and-scripting.md) · [mcp-servers.md](mcp-servers.md)

(safety-and-permissions-model)=
## The mental model

Every native file operation, script run, and shell command goes through a
`SafetyGuard` before it touches anything. The guard's decisions come down to
one question first, then a second one:

1. **Is the path inside the "allowed folders" set?** That set is the union
   of:
   - the current workspace's own `source_folders` and `target_folder`
     (configuring a folder for a workspace is what makes it allowed for that
     workspace),
   - any folders listed in `~/.aida/config.yaml`'s `allowed_folders` (global,
     applies to every workspace), and
   - AIDA's own `~/.aida/artifacts/` folder — always allowed, in every
     workspace, regardless of config. That's where generated files (PNGs,
     etc.) land; it's AIDA's own output area, not your data. The *rest* of
     `~/.aida/` (`config.yaml`, secret references, the SQLite DB) is **not**
     in the allowed set and stays gated like any other outside path.
2. **If it's inside that set, what does the workspace's `safety` mode say?**

One more folder has its own rule: **`~/.aida/skills/` is read-only** for
the agent. It may read files there and run a skill's scripts (subject to
the mode, like any script run) without the folder being in the allowed
set, but every write or delete there asks, in both modes, so the agent
cannot quietly rewrite its own instructions or code. See
[skills.md](../guides/skills.md#what-the-agent-may-do-with-skill-files).

**Reads are never gated inside the allowed set**, in either mode — if a
folder is configured as a source/target folder (or globally allowed), the
agent can read files there without asking. Only *writes*, *deletes*, and
*script/command runs* are subject to the mode below. A read of a path
**outside** the allowed set still asks for confirmation, same as a write
would.

(safety-and-permissions-modes)=
## `safety: confirm` vs `safety: relaxed`

Each workspace has a `safety` setting (`WorkspaceConfig.safety`) — the
default for new workspaces is `confirm`, and `~/.aida/config.yaml`'s
`default_safety_mode` sets that default. This only affects mutating actions
**inside** the workspace's allowed folders:

The GUI calls them **Ask before changes (confirm)** and **Work without
asking (relaxed)**; `workspaces.yaml` and `config.yaml` keep the short words.
While relaxed mode is on, the status bar shows a **Work without asking
(relaxed)** badge.

- **`confirm`** (default): every write, delete, or script run inside an
  allowed folder pops a confirmation prompt (a real terminal prompt in the
  CLI, a modal dialog in the GUI) before it happens. You approve or deny each
  one individually. A shell command on the allowed commands runs without
  asking here too (see the command allowlist below).
- **`relaxed`**: the same actions proceed without asking, as long as they're
  inside the allowed folders. Switching a workspace to `relaxed` shows a
  one-time warning the first time it's enabled, reminding you that deletes
  still go to `_trash` (recoverable) but overwrites are not undo-able — so
  make sure the folders you've relaxed are backed up.

Independently of the mode, `write_file`, `copy_file`, and `move_file` all
refuse to replace a file that already exists unless the call passes
`overwrite=true`. That refusal is about *clobbering*, not permissions: it
applies in `relaxed` mode too, because an overwritten file has no `_trash`
copy to recover from.

`edit_file` — which replaces one exact block of text inside an existing
file rather than rewriting the whole thing — is gated exactly like
`write_file`: same allowed-folders check, same per-write confirmation in
`confirm` mode, and "Allow for this chat" covers both, since both are
writes. It has a refusal of its own on top: if the text to replace matches
more than once it changes nothing and says so, rather than guessing which
occurrence was meant.

(safety-and-permissions-allow-for-chat)=
## "Allow for this chat"

```{figure} img/safety-and-permissions/safety-and-permissions-01-confirm-dialog.png
:alt: A confirmation dialog with a question-mark icon asking Write /private/tmp/aida-docs/results/usaxs-2026-11/unified-rg-table.csv? and three buttons: Allow, Allow for This Chat, Deny.

The GUI's confirmation for a write into the workspace's target folder in a `confirm`-mode
workspace. **Deny** is the default button. (On macOS `/tmp` is shown as `/private/tmp`:
AIDA resolves the real path before asking.)
```

% CHECK(Jan): the third button and the CLI's `a` answer appear only when the request can be
% remembered (never for fetch_url, as said below; the CLI prompt is then `[y/N]`), so "every
% confirmation … offers a third answer" is slightly too strong.
Every confirmation dialog/prompt offers a third answer alongside Deny and
Allow: **"Allow for this chat"** (CLI: answer `a` at the `[y/N/a]` prompt).
It exists because a `confirm`-mode workspace pops a fresh, identical-looking
dialog for every single write into the same folder — five scratch files
written to the same already-allowed folder is five dialogs — which is
exactly the kind of repetition that trains people to stop reading and just
click "Yes." Choosing "Allow for this chat" remembers that specific
approval for the rest of the current conversation only:

- **Scope is the containing folder, not the exact file** — approving a
  write into `~/Documents/Aida/temp/` covers the next differently-named
  file written into that same folder too, but not a subfolder of it and
  not a sibling folder.
- **Scope is per action** — approving a write to a folder never silently
  approves a delete or a read there; each action kind remembers
  separately.
- **Shell commands** (`run_command`) are scoped by the command's working
  directory, not by the exact command text — a bigger grant than the
  file-safety gates above, deliberately: approving one command from a
  directory also stops asking about *different* commands run from that
  same directory for the rest of the chat. The GUI button says so: for a
  command it reads **Allow in This Folder**, and its tooltip says it lasts
  until the chat ends.
- **MCP per-tool "confirm before run" flags** are scoped by the exact tool
  name — approving one call silences only that specific tool, not every
  tool on that server.
- **Applies whether the path was inside an allowed folder or not** — a
  dropped/attached file from outside every allowed folder can also be
  "allowed for this chat," which then covers other files in that same
  outside folder too, for the rest of the conversation.
- **Never persisted, never crosses a chat boundary.** It lives only in
  memory for as long as the current `SafetyGuard`/session does — starting
  a New Chat, resuming a different conversation, switching workspace, or
  starting a fresh `aida chat` process all forget it completely. Nothing
  in `workspaces.yaml` or `config.yaml` changes.
- **`fetch_url` is excluded and always asks**, with no exceptions — see
  below. This is enforced at two independent points (the URL fetcher never
  attaches a rememberable scope to its confirmation, and the remembering
  layer only ever caches an explicit allowlist of action kinds that does
  not include `fetch_url`), specifically so this guarantee can't be
  accidentally broken by a future change to one of those two places alone.

(safety-and-permissions-always-asks)=
## What *always* asks, regardless of mode

This is the part that matters most, because it's independent of whether the
workspace is `relaxed` or `confirm`:

- **Any path outside the allowed-folders set** — a read, write, delete, or
  script run touching a path that isn't under a source/target folder, a
  globally-allowed folder, or `~/.aida/artifacts/` always asks first, even in
  a fully `relaxed` workspace.
- **`run_command` (raw shell commands)** — a command runs without asking
  only when all of these hold: its working directory is inside the allowed
  folders, the command matches the command allowlist (below), and no
  argument the pattern's `*` accepted names a path outside the allowed
  folders. Then it runs without asking in `confirm` mode too: listing a
  command is your consent for it. If any one fails, it always asks,
  regardless of mode.
- **`fetch_url`** — every single call asks for confirmation, unconditionally,
  in every mode, for every workspace. There's no per-workspace toggle to turn
  this off: no folder concept applies to a URL, so this is the one place
  AIDA always surfaces the "this is about to leave your machine" moment.

(Running a script that already lives in an allowed folder, via
`run_python_script`, is different from `run_command` — see
[coding-and-scripting.md](../guides/coding-and-scripting.md) for that distinction and
when to use which.)

## Deletes go to `_trash`, not gone

When the agent deletes a file, it's moved into a `_trash` subfolder created
at the root of whichever allowed folder contains it — not permanently
removed. You can recover a deleted file from there. This can be turned off
per session (`trash_enabled=False`), which makes deletes permanent instead;
that's not something you'd normally configure by hand.

(safety-and-permissions-allowlist)=
## The command allowlist

`run_command` also checks the command text itself against a **command
allowlist** — a short, user-editable list of command patterns considered
safe to run without extra scrutiny. Matching is deliberately simple: no
shell parsing, no globs or regexes, just a token-prefix comparison after
both the pattern and the command are split the way a shell would split them
(`shlex`):

- `git status` — an exact match. Only literally `git status` matches.
- `git log *` — a trailing `*` means "this prefix, plus any further
  arguments." `git log`, `git log -5`, and `git log --oneline main` all
  match; `git log --oneline -- file.py` also matches (everything after the
  fixed prefix is free).

A command that doesn't match any pattern simply isn't allowlisted — it isn't
an error, it just means `run_command` always asks for confirmation for that
invocation (per the always-confirm rule above).

An allowed pattern covers the workspace's folders only. Every argument the
`*` accepted is read as a path relative to the folder the command runs in:
a plain word (`status`, `-la`, `HEAD~1`, `*.log`) stays inside and passes,
but an absolute path, a `~` path, a `..` that climbs out, or a link that
points outside makes the command ask, naming the path. So with `cat *`
allowed, `cat notes.txt` runs without asking and `cat ~/.ssh/config` asks.
The value of an option is checked too (`--file=/etc/passwd`,
`-I/usr/include`). Words a pattern spells out are your consent: with
`cat /etc/hosts` allowed exactly, that command runs. A path outside is asked
about every time, never remembered for the chat; to stop it asking, add its
folder to the workspace's folders. The check reads arguments, not the
program's behaviour, so a search pattern that starts with `/` asks too.

**Add Read-Only Commands…** (in the drop-down of the **Security** section's
**Add** button, and under the allowed commands in the workspace editor and
**Settings**) offers a checklist of commands that only read, whatever their
arguments: `ls *`, `cat *`, `head *`, `tail *`, `grep *`, `wc *`, `du *`,
`h5ls *`, `git status`, `git log *`, `git diff *`, `conda list *`,
`pip list` and others (on Windows, `where *` and `findstr *` instead of the
Unix tools). Ticked ones are added to the list.

The allowlist is configured in two places that get unioned together:

- globally, in `~/.aida/config.yaml`'s `command_allowlist` (applies to every
  workspace), and
- per-workspace, in that workspace's own `command_allowlist`.

To edit the per-workspace list, use `aida workspace edit NAME
--command-allowlist "git status,git log *"` (comma-separated patterns) or
the **Security** section of the GUI's session column — see
[workspaces.md](../guides/workspaces.md) for the full editing workflow.

A command's confirmation in the GUI shows the command in fixed-width type,
the folder it would run in, and why it asks: the command is not on the
allowed commands, or the folder is outside the workspace's folders. Its
buttons are **Deny**, **Allow** (this once), **Allow in This Folder** (this
and any other command in that folder, until the chat ends) and, in a
workspace chat, **Always Allow…**. Always Allow… is not offered for a
command outside the workspace's folders, since no pattern stops that one
from asking. An allowed command that names a path outside the folders is
asked about with that path listed, and offers only **Deny** and **Allow**.

When a command asks for confirmation in a workspace chat, the dialog also
offers **Always Allow…**. It suggests a pattern for the command
(`git log --oneline -5` becomes `git log *`), lets you edit it, then adds it
to the workspace's allowed commands, applies it to the running chat and
saves it to `workspaces.yaml` at once. The command runs that time too.
Cancel the pattern box to get the original question back. A command run
outside the workspace folders still asks, allowed or not.

For a program whose arguments decide what it does, the suggestion is the
exact command instead: shells and interpreters (`bash -c …`,
`python x.py`, `awk`, `sqlite3`), programs that run other programs (`sudo`,
`env`, `xargs`, `make`, `conda run`, `uv run`, `npm run`, `docker run`),
programs that delete, write or overwrite any file their arguments name
(`rm`, `mv`, `find`, `sed`, `curl`, `wget`, `cp`, `ln`, `tar`, `unzip`,
`git clean`), and subcommands that change an environment or a repository
(`pip install`, `conda install`, `git config`, `git branch`, `git stash`).
`python *` or `curl *` would let the agent do almost anything. If you widen
such a pattern with `*`, or enter a bare `*`, AIDA explains what it would
allow and asks before saving it. It asks the same wherever you type a
pattern: in Always Allow…, the **Security** section, the workspace editor
and **Settings**.

```{warning}
The path check reads a command's arguments; it cannot know what a program
does with them. A program that reads a list of files from a file, or
follows its own configuration, can still reach outside the folders. Keep
allowed commands to ones that only read, or to fixed, known invocations.
```

Allowed commands changed in **Settings** (the ones allowed in every
workspace) apply to the running chat as soon as you click OK.

See [coding-and-scripting.md](../guides/coding-and-scripting.md) for guidance on
*when* to reach for the allowlist versus not: it's meant for a short list of
fixed, known-safe invocations (`git status`, a specific lint/test command,
etc.), not for ad hoc one-off shell commands. For "run some Python I don't
want to hand-approve every time," `run_python_script` is the better tool —
it isn't allowlist-gated at all (the file just needs to live in an allowed
folder, subject to the same relaxed/confirm rule as any other write).

## Practical guidance

- **Start new workspaces in `confirm` mode** (the default) until you trust
  what the agent tends to do with that workspace's folders.
- **Switch to `relaxed`** only for a workspace/folder you're genuinely
  comfortable letting the agent write to, move files in, or delete from
  without a prompt each time — e.g. a scratch analysis folder you don't mind
  it iterating on freely. Back up anything important there first, since
  overwrites in `relaxed` mode aren't recoverable the way deletes are.
- Keep the command allowlist short and specific. A wildcard pattern like
  `git log *` is fine for a read-only command family; avoid allowlisting
  anything that writes or deletes on its own.
- Remember that `fetch_url` will ask every time no matter what — that's by
  design, not a bug to work around.
