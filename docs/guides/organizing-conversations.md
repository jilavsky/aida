(organizing-conversations)=
# Organizing conversations

**This is organization, not security.** AIDA's user names are labels for
separating conversations on a shared beamline machine, or projects on one
person's laptop. Anyone using the same OS account can pick any name. There is
no password, no permission boundary, and nothing prevents one name from
reading another name's files.

(organizing-conversations-active-user)=
## Pick the active user

In `aida-gui`, use the editable **User** box in the toolbar. Choose a name
used before or type a new one. Changing it starts a new conversation; it
never relabels the conversation already open.

For terminal and unattended use:

% CHECK(Jan): `aida chat --user` not run, needs a model. `aida run my-workflow --user …` fails
% as written: `aida run` needs `--workspace W` and takes a prompt, not a workflow name ("the
% following arguments are required: --workspace"), and `aida workflow run` has no `--user`
% option. Meant `aida run --workspace W "prompt" --user "…"`?
```bash
aida chat --user "Jan Ilavsky"
aida run my-workflow --user "Jan Ilavsky"
export AIDA_USER="Jan Ilavsky"
```

You can also set `active_user` in `~/.aida/config.yaml`. Resolution order is
the command-line `--user`, then `$AIDA_USER`, then `active_user`. A blank
value means no user label.

(organizing-conversations-names)=
## How conversations get their names

The moment you send the first message, the conversation is named after the
first line of it. That is a placeholder, and usually a poor one — "can you
look at the file I just put in the target folder and".

Once the first reply lands, the model replaces it with a short name drawn
from what the conversation is actually about ("Background subtraction for
AgBehenate"). After that the name is re-checked every five turns: the model
is shown the current title and asked to keep it unless the subject has
clearly moved on, so an ongoing conversation is not renamed for the sake of
slightly better wording.

It costs one small model call, on the profile the conversation is already
using. In the GUI the current name sits above the transcript; `aida chat`
prints a `[title]` line when it changes.

**A name you type is permanent.** Renaming — the ✎ above the transcript,
the sidebar's **Rename…**, or `aida conversations rename` — switches
automatic naming off for that conversation for good. There is no "unlock":
renaming again is one.

Both knobs live in Settings, or in `~/.aida/config.yaml`:

```yaml
auto_title_conversations: true   # false turns the whole thing off
auto_title_interval_turns: 5     # how often an existing name is re-checked
```

Turn it off for a metered endpoint, or for a local model slow enough that
the extra round trip at the end of a turn is noticeable. Conversations then
keep the first-line placeholder until you rename them.

(organizing-conversations-find)=
## Find conversations

```{figure} img/organizing-conversations/organizing-conversations-01-sidebar.png
:alt: The conversations sidebar with the user filter set to All users (circle 1) and the search box (circle 2) above a list grouped under Today, Yesterday and October 2026. Each entry shows a title, then the time, workspace and user label, for example 09:03, saxs-analysis, usaxs-team. The first entry, the conversation open in the window, has a coloured bar at its left edge. The last entry has no user label. Resume, Delete, Rename and Clean Up buttons at the bottom.

The sidebar with **All users** selected in the filter (1); the search box (2) is above the list.
```

Conversations are listed under date headings — **Today**, **Yesterday**,
**Previous 7 days**, then by month — two lines each: the title, then when
it was last used, its workspace and its user label.

The sidebar search matches the visible title and workspace as well as the
user label, and the text of your messages and the agent's replies (tool
results are not searched). Once any conversation
carries a label, a filter above the list narrows it to one name.

Selecting a name shows **only** that name's conversations. Conversations
with no label — including all history from before user labels existed — are
reached with the **(no user)** entry, and **All users** always restores the
complete list. The filter follows the toolbar's User box when you switch
users, and otherwise leaves whatever you picked alone.

The CLI equivalent is:

```bash
aida conversations list --user "Jan Ilavsky"
aida conversations list --all-users
```

The conversation open in the window has a coloured bar at the left edge of
its row, and its tooltip says "open in this window". A new conversation
appears in the list after its first reply.

(organizing-conversations-pin-archive)=
## Pin and archive conversations

Right-click a conversation (or several) to keep it in view or put it away:

- **Pin to Top** lists it under **Pinned**, above **Today**, however long
  ago it was last used. Use it for work you come back to over days or
  weeks, such as planning a run of user visits. **Unpin** puts it back in
  its date group.
- **Archive** hides it from the list without deleting anything. Its
  record, files and history stay as they were, and it can still be
  resumed. When anything is archived, a **Show archived (N)** box appears
  under the list. Tick it to list archived conversations in their usual
  date group, dimmed, with **Archived** before the time. With the box
  ticked, archiving a conversation leaves it where it is; only its look
  changes. A search always includes archived conversations, so a
  finished one can be found again by its title or content. **Unarchive**
  brings it back.

A conversation is either pinned or archived, not both: archiving a pinned
one unpins it, and pinning an archived one brings it back. Like moving to
another user, neither changes the conversation's timestamp.

**Clean Up… never deletes a pinned or archived conversation**, however
old. Deleting one yourself still works; the confirmation says it is pinned
or archived. `aida conversations list` marks them `(pinned)` or
`(archived)`.

(organizing-conversations-fix)=
## Fix a mistake

Nothing validates a typed name, so `Jan`, `jan` and `Jam` are three
different labels. Two repairs, for the two different mistakes:

- **File → Manage Users…** lists every label with its conversation count.
  **Rename or Merge…** moves *all* of one label's conversations to another
  name; if that name already exists the two are merged, which is what
  fixing a typo means. **Clear Label…** removes the label — the
  conversations stay and become visible under every name. There is no
  "delete user": deleting conversations is the sidebar's job.
  **New User…** starts using a name (the same thing as typing one in the
  toolbar).
- **Right-click a conversation → Move to User** moves just the
  conversations you selected. This is the repair for having had the wrong
  name active when a chat was started — the one thing renaming cannot fix,
  since renaming moves everything a label owns. It works on a
  multi-selection, and offers **(no user)** and **New user…** alongside the
  existing names.

```{figure} img/organizing-conversations/organizing-conversations-02-manage-users.png
:alt: The Manage Users dialog: an explanation that labels group conversations and are not security, a list with saxs-student, 1 conversation, and usaxs-team, 3 conversations, active, selected; buttons New User, Rename or Merge and Clear Label, and Close.

**File → Manage Users…** with two labels; `usaxs-team` is the active one.
```

```{figure} img/organizing-conversations/organizing-conversations-03-move-to-user.png
:alt: The right-click menu of a conversation in the sidebar, with Resume, Rename, Export, Pin to Top, Archive, Move to User and Delete, next to the Move to User submenu listing saxs-student, usaxs-team, (no user) and New user.

Right-click a conversation: **Move to User** offers the known names, **(no user)** and
**New user…**.
```

Neither changes a conversation's timestamp: relabelling is not activity, so
it will not reorder the list or change what **Clean Up…** would catch.

(organizing-conversations-personal-context)=
## Personal context per user

**Settings → Personal context** is the sentence or two the model always
sees. With a user selected the box edits *that user's* text — the label
says whose — and anyone without their own falls back to the text saved
with no user selected. That fallback is deliberate: on a shared machine
most of the useful framing ("this is the USAXS instrument, these are the
detectors") is true for everyone, and only a line or two differs per
person.

Clearing the box removes that user's entry rather than saving an empty
one, so they fall back to the shared text again. In `config.yaml`:

```yaml
user_context: "This is the USAXS instrument at APS 9-ID."
user_contexts:
  "Jan Ilavsky": "Jan runs the beamline and writes the analysis code."
```

(organizing-conversations-files)=
## Separate files by user

Write `{user}` in any of these configured paths:

- `AppConfig.records_dir`
- workspace `target_folder`
- workspace `saved_scripts_dir`
- workspace `templates_dir`
- workspace `source_folders`

AIDA replaces it with a path-safe slug before using the path. For example,
`Jan Ilavsky` becomes `jan-ilavsky`; with no active name it becomes
`default`.

```yaml
saved_scripts_dir: "~/Documents/Aida/scripts/{user}"
```

This keeps files tidy, but it is not access control. Anyone with access to
the shared OS account can select another label and browse files permitted to
that account. Use separate OS accounts and filesystem permissions when
confidentiality is required.
