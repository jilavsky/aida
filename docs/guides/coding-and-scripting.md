(coding-and-scripting)=
# Coding and scripting

> **Status: 1.1.4.** In daily use at APS beamlines 12-ID/9-ID. Config
> formats and CLI commands are stable: from here, a breaking change to
> either means a new major version, and every change is dated in
> [`CHANGELOG.md`](https://github.com/jilavsky/aida/blob/main/CHANGELOG.md). See [`TODO.md`](https://github.com/jilavsky/aida/blob/main/TODO.md) for what
> is still open.

**Related:** [safety-and-permissions.md](../reference/safety-and-permissions.md) · [workspaces.md](workspaces.md)

(coding-and-scripting-pieces)=
## The pieces

A workspace controls whether the agent can run code at all, and how, through
six `WorkspaceConfig` fields:

| Field | Default | What it does |
|---|---|---|
| `scripting_enabled` | `True` | Master on/off switch for `run_python_script`/`run_command` in this workspace. |
| `python_interpreter` | `None` | Path to the `python` executable `run_python_script` runs with. `None` uses whatever AIDA itself runs under. |
| `templates_dir` | `None` | A flat folder of `.py` files whose docstrings get surfaced to the model as house-convention templates. |
| `saved_scripts_dir` | `None` | Where the Code Editor's Save/Save As write to. `None` defaults to `<target_folder>/saved_scripts`. |
| `command_allowlist` | `[]` | Command patterns `run_command` may run without asking — see [safety-and-permissions.md](../reference/safety-and-permissions.md). |
| `script_timeout_seconds` | `30.0` | Seconds a `run_python_script`/`run_command` invocation (or a Code Editor **Run**) gets before its subprocess is killed — see below. |

(coding-and-scripting-enabled)=
## `scripting_enabled` — the master switch

`scripting_enabled` defaults to `True`. Set it to `False` for a workspace
that shouldn't be able to run anything at all — when it's off,
`run_python_script` and `run_command` aren't just refused, they aren't even
registered as tools for that session, so the model never sees them offered.

```bash
aida workspace edit <name> --no-scripting-enabled   # turn scripting off
aida workspace edit <name> --scripting-enabled      # turn it back on
```

In the GUI it's the **Enabled** checkbox at the top of the **Workspaces…**
dialog's **Scripting** group.

```{figure} img/coding-and-scripting/coding-and-scripting-03-scripting-group.png
:alt: The Scripting group of the workspace form: an Enabled checkbox labelled "Allow running scripts/commands in this workspace", a Python interpreter field with a Browse… button, a Command allowlist box, a Script/command timeout spinner set to 30 s, and Templates folder and Saved scripts folder fields, each with Browse….

The **Scripting** group of a workspace in **Configure → Workspaces…**: all six fields from the
table above.
```

(coding-and-scripting-interpreter)=
## `python_interpreter` — which Python runs your scripts

`python_interpreter` is a **direct path to a conda or venv environment's own
`python` executable** — for example:

```
~/miniconda3/envs/aievaluator/bin/python
```

It is deliberately **not** a conda environment *name*. Pointing AIDA at a
name would mean shelling into `conda activate` first, which is fragile and
platform-dependent; a direct path to the interpreter binary works the same
way everywhere and needs no shell activation step. Leave it unset (`None`)
and `run_python_script` uses whatever interpreter AIDA's own process is
running under (`sys.executable`). Installing AIDA with the `science` extra
(the conda `environment.yml` does this) puts numpy, matplotlib and h5py in
that environment, which covers most quick analysis and plotting scripts;
when they are present, the tool description tells the model so. For your
instrument or analysis packages, point `python_interpreter` at their
environment.

Scripts run with `MPLBACKEND=Agg` unless you set a backend yourself, so a
`plt.show()` does not open a window and wait; figures are saved with
`savefig`.

Set it with:

```bash
aida workspace edit <name> --python-interpreter ~/miniconda3/envs/aievaluator/bin/python
```

or, in the GUI, the **Python** field (with a **Browse…** picker) in the
session column's **Security** section — see [workspaces.md](workspaces.md)
for the full panel. **Browse…** opens in the folder of the interpreter
already set, or of the Python AIDA itself runs under; with conda, the other
environments are two folders up from there (`envs/<name>/bin/python`, or
`envs\<name>\python.exe` on Windows). Both the Code Editor's
Run button and the model's own `run_python_script` calls use this same
interpreter.

(coding-and-scripting-timeout)=
## `script_timeout_seconds` — killing runaway scripts

Every `run_python_script`/`run_command` invocation runs as a real subprocess
under a timeout. `script_timeout_seconds` sets that ceiling for the
workspace and defaults to **30 seconds**. On timeout the subprocess is
killed (`Process.kill()`) and the tool result reports `TIMED OUT — process
was killed` with `is_error=True`; stdout/stderr aren't included in that
result — the process is killed mid-`communicate()`, so whatever it had
already written isn't reliably recoverable at that point.

The model can also ask for a longer timeout on an individual call, via each
tool's `timeout` argument (for one long-running reduction script, say) —
but that request is **capped at the workspace's `script_timeout_seconds`**,
not honored unbounded; omitting it just uses the workspace default. So
`script_timeout_seconds` is a true per-workspace ceiling, not merely a
default.

There's no `aida workspace edit` flag for this field (and `aida workspace
show` doesn't print it either) — set it via the GUI's **Script/command
timeout** spinner (1-3600s) in the Workspace Management dialog, or by
editing `workspaces.yaml` directly. The Code Editor's **Run** button uses
the same workspace-configured value.

(coding-and-scripting-which-tool)=
## `run_python_script` vs `run_command` — which to use

This is the part that causes real confusion, so it's worth stating plainly:

**`run_python_script` is not gated by the command allowlist at all.** It only
goes through the normal folder-safety check (is the script inside an
allowed folder, and does the workspace's `confirm`/`relaxed` mode allow
running it) — the same rule that governs any other write or delete. It runs
a real subprocess (`asyncio.create_subprocess_exec`, never a shell) with a
timeout (see `script_timeout_seconds` above), using the workspace's
`python_interpreter`.

**`run_command` is gated by both** folder containment *and* the command
allowlist (see [safety-and-permissions.md](../reference/safety-and-permissions.md) for
the full allowlist syntax) — both conditions have to hold before the
workspace's `confirm`/`relaxed` mode even applies; if either fails, it
always asks first.

**`run_command` has no shell.** It runs one program with its arguments, so
`cd`, `&&`, `||`, `|`, `;`, `>`, `<`, `$(...)`, backticks and shell keywords
(`for`, `while`, `if`, `export`) do not work there. A command that uses
them is refused before anything runs, with a message telling the model to
use the `cwd` argument for the folder, to run steps as separate calls, or
to write a Python script and run it with `run_python_script`. Without that
check, `cd folder && make` ran macOS's `/usr/bin/cd` with junk arguments,
exited 0 and did nothing. Quoted arguments such as `grep "a|b" notes.txt`
are fine.

So:

- **Use `run_python_script`** for ad hoc, one-off Python — checking data,
  running an analysis snippet, probing what's importable. Each of these is
  different every time, so pre-allowlisting every variant doesn't make
  sense; this tool exists precisely so the model doesn't need a command
  allowlisted for every one-liner it wants to try.
- **Use `run_command`** (plus the allowlist) for a short, fixed, reusable
  list of program invocations you're comfortable pre-approving —
  `git status`, `git log *`, a named test/lint/analysis script. It is not
  meant to launder arbitrary Python through the allowlist: trying to
  allowlist every `python3 -c "..."` invocation you might want doesn't
  scale, and `run_python_script` is the tool built for that case instead.

AIDA tells the model this directly at session start (it lists the
configured interpreter and the current allowlist in the system context) so
the model doesn't resort to ad hoc shell probes — a bug seen in practice
before this context existed, where the model would try `run_command`
with a raw `python3 -c "..."` just to find out what interpreter/packages
were available, triggering a confirmation prompt for something
`run_python_script` could have answered without one.

(coding-and-scripting-skill-scripts)=
## Scripts shipped with a skill

A folder skill can carry tested scripts (`~/.aida/skills/<name>/scripts/`).
The agent runs them with `run_python_script` like any other script, with
two differences: they run with the workspace's target folder as the
working directory (so outputs land with your results, not in the skill),
and the skills folder doesn't need to be an allowed folder. See
[skills.md](skills.md#shipping-code-with-a-skill).

(coding-and-scripting-templates)=
## `templates_dir` — house conventions for generated scripts

`templates_dir` points at a flat folder of plain `.py` files (not recursive
— files directly under the folder). For each file, AIDA reads its module
docstring and surfaces a compact list of **name + docstring** (not the full
source) to the model, so it follows your house conventions when writing
instrument functions. A template file that fails to parse is silently
skipped rather than breaking the whole session.

Set it in the GUI's **Workspaces…** dialog, under **Scripting → Templates
folder**, or from the CLI:

```bash
aida workspace edit <name> --templates-dir ~/bits-usaxs/templates
```

or edit `workspaces.yaml` by hand.

(coding-and-scripting-saved-scripts)=
## `saved_scripts_dir` — where the Code Editor saves

`saved_scripts_dir` is where the Code Editor's Save/Save As write scripts.
Leave it unset and it defaults to `<target_folder>/saved_scripts`. Set it
explicitly if you want saved scripts to live somewhere other than under the
workspace's target folder:

```bash
aida workspace edit <name> --saved-scripts-dir ~/bits-usaxs/scripts
```

Like `templates_dir`, it also sits in the **Workspaces…** dialog's
**Scripting** group.

(coding-and-scripting-code-editor)=
## The Code Editor dialog

% CHECK(Jan): there are more ways in than the two listed: the dialog's own "Open…" button loads
% an existing file, and a file artifact in the chat has an "Open in Code Editor" button that opens
% the real file (Save and Run then act on it in place).
Open it two ways:

- **Toolbar → "Code Editor…"** — opens a blank editor.
- **"</> Open in Editor"** button on a chat message — appears at the top
  right of any assistant message that contains a fenced code block, and
  pre-fills the editor with that block's content (only the first fenced
  block in the message, if there's more than one).

```{figure} img/coding-and-scripting/coding-and-scripting-01-open-in-editor.png
:alt: An assistant message containing a short Python script. At its top right, next to Copy, a flat button reads "</> Open in Editor", marked with circle 1.

An assistant reply with a code block: (1) **</> Open in Editor** copies the block into a new
editor.
```

Once open:

- **Save** writes to the current file if one's already been chosen;
  otherwise it behaves like Save As.
- **Save As…** opens a native file picker, defaulting to the workspace's
  resolved `saved_scripts_dir`.
- **Run** saves your latest edits first, then executes the script with the
  workspace's configured `python_interpreter` as a real subprocess (with a
  timeout — the workspace's `script_timeout_seconds`, 30 seconds by
  default), streaming exit code, stdout, and stderr back into the output
  pane below the editor.
- **Kill** stops a script that's currently running.

```{figure} img/coding-and-scripting/coding-and-scripting-02-code-editor.png
:alt: The Code Editor dialog. The editor shows a syntax-highlighted script that lists HDF5 files; below it the buttons Open…, Save, Save As…, Run and a greyed-out Kill; at the bottom the output pane reads exit code 0, the duration, and stdout listing three .h5 files with their sizes. Circles mark the editor (1), Run (2) and the output pane (3).

The Code Editor after **Run**: (1) the script, saved in the workspace's `saved_scripts` folder,
(2) **Run**, (3) exit code, duration and output. **Kill** is enabled only while a script runs.
```

Running from the Code Editor uses the same execution path
(`run_python_script`'s underlying runner) as the model's own tool calls, so
what you see running here behaves the same way it would in a chat turn.
