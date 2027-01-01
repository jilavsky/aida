(knowledge-bases)=
# Knowledge bases (RAG)

**Related:** [providers-and-secrets.md](../reference/providers-and-secrets.md) · [workspaces.md](workspaces.md)

A **knowledge base** is a named set of folders/files that AIDA chunks,
embeds, and stores in a local SQLite index so the agent can retrieve
relevant passages during a chat turn instead of relying only on what's in
its context window. Knowledge bases live in `~/.aida/knowledge.yaml`; a
workspace opts into using specific ones by name.

(knowledge-bases-prerequisite)=
## Prerequisite: an embedding profile

Before you can create a knowledge base you need at least one **embedding
profile** configured in `providers.yaml` (`embedding_profiles:`) — see
[providers-and-secrets.md](../reference/providers-and-secrets.md#embedding-profiles). The
GUI's Add dialog refuses to open without one ("Configure an embedding
profile in providers.yaml (embedding_profiles:) first."), and the CLI's
`build`/`update`/`query` commands all fail with a clear message if the
knowledge base's `embedding_profile` is unset or names a profile that
doesn't exist.

(knowledge-bases-create)=
## Creating a knowledge base

### CLI

```bash
aida kb add usaxs-notes \
    --source-folders "~/Documents/USAXS_notes,~/Documents/USAXS_notes/glossary.md" \
    --embedding-profile ollama-embed \
    --chunk-size 1000 \
    --chunk-overlap 150
```

- `--source-folders` — comma-separated list of folders and/or individual
  files (see [What gets indexed](#what-gets-indexed) below).
- `--embedding-profile` — name of an embedding profile from
  `providers.yaml`.
- `--chunk-size` (default `1000`) — max characters per chunk.
- `--chunk-overlap` (default `150`) — characters of trailing context carried
  into the next chunk. It must be **smaller than** `--chunk-size`: chunking
  advances by `chunk_size - chunk_overlap` characters at a time, so an equal
  or larger overlap would never make progress. `add`/`edit` refuse such a
  pair, and the GUI's overlap field is capped at the chunk size it's next
  to.

Other CLI subcommands:

```bash
aida kb list                 # names, folder count, embedding profile, chunk count
aida kb show <name>          # full field dump for one knowledge base
aida kb edit <name> [flags]  # same flags as add; an unset flag leaves that field unchanged
aida kb remove <name> [--yes] [--delete-index]
```

`remove` only deletes the entry from `knowledge.yaml` by default — its
SQLite index file is left on disk. Pass `--delete-index` to also delete
that file; without it, `--yes` skips the confirmation prompt but still
leaves the index behind.

(knowledge-bases-gui)=
### GUI

```{figure} img/knowledge-bases/knowledge-bases-01-dialog.png
:alt: The Knowledge Bases dialog. On the left a list with one entry, usaxs-notes with 0 chunks, and the buttons Add, Edit, Remove, Rebuild and Update; on the right a Details box with its source folder, embedding profile ollama-embed, chunk size 1000, chunk overlap 150 and indexed chunks 0.

**Configure → Knowledge Bases…** with one knowledge base, not yet built.
```

Open **Configure → Knowledge Bases…** to launch the knowledge
management dialog, then click **Add…**. The form has the same fields as the
CLI: name, source folders, an embedding profile dropdown, chunk size, and
chunk overlap. Source folders is a list of folders and individual files:
**Add Folder…** and **Add Files…** open pickers, **Type a Path** adds a row
to type or paste into, and folders or files dropped from Finder or Explorer
are added. As with the CLI, Add is
blocked with a warning dialog if no embedding profile is configured yet.

```{figure} img/knowledge-bases/knowledge-bases-02-add-form.png
:alt: The knowledge base form with name usaxs-notes, a source folders list holding one folder with Add Folder…, Add Files…, Type a Path and Remove buttons beside it, the embedding profile dropdown set to ollama-embed, chunk size 1000 and chunk overlap 150.

The form behind **Add…** and **Edit…** (here editing `usaxs-notes`).
```

A source folder pasted as a `file://` URI (for example Obsidian's "Copy as
URI" action), in quotes, or with shell backslash escapes (`Mobile\ Documents`)
is saved as the plain path it names. This applies to the CLI's
`--source-folders` and to the GUI's source-folders field.

(knowledge-bases-indexed)=
## What gets indexed

Each entry in `source_folders` can be either a whole folder (walked
recursively) or the path to one individual file — indexing "just this one
file" doesn't require making a folder for it. An Obsidian vault is just a
folder of `.md` files here; there's no separate "vault" source type.

The file extensions actually walked and indexed (`INGESTIBLE_SUFFIXES` in
`aida.knowledge.rag.ingest`) are:

```
.md  .markdown  .txt  .rst  .py  .pdf  .docx  .pptx
```

`.md`/`.markdown` files get heading-aware Markdown chunking; everything else
is chunked as plain text. Other formats `read_document` supports elsewhere
in AIDA (images, spreadsheets) are deliberately excluded here — there's
nothing for an embedding to act on in them.

(knowledge-bases-build)=
## Building the index

Two ways to (re-)index a knowledge base, both in the CLI and the GUI:

- **Full rebuild** — `aida kb build <name>` (CLI) or the **Rebuild** button
  (GUI): re-chunks and re-embeds every discovered file regardless of
  whether it changed, and prunes anything indexed that's no longer
  discovered.
- **Incremental update** — `aida kb update <name>` (CLI) or the **Update**
  button (GUI): skips any file whose modification time already matches
  what's indexed, so unchanged files aren't re-embedded; new/changed files
  are (re-)ingested and files no longer found are pruned.

A file is removed from the index when it was deleted from a source that
could be read, or when it is no longer under any of the knowledge base's
sources (you removed a folder, or narrowed a folder to one file). A file
under a source that cannot be reached now (an unplugged drive, a dropped
network share) is kept, so the index still works offline, and reported as
not re-checked. The same holds for a subfolder AIDA may not list: its
files are kept, and the folder is named in a warning, since new files in
it cannot be found until you fix its permissions.

The index never mixes two embedding models. When the embedding profile,
the profile's model, the chunk size or the chunk overlap has changed since
the index was built, the next Update or Rebuild builds a new index beside
the old one, from every file, and replaces the old one only when the new
one is complete. Until then the old index keeps answering queries,
including in chats that are open. It is replaced in one step, so a chat
never sees half of each, and open chats use the new one from their next
question.

If the new index cannot be completed, the old one is kept unchanged and
the build fails with the reason: it was cancelled, the embedding endpoint
did not answer (a remote server that is down, a local one not started),
a file could not be embedded, or a source folder was missing or could not
be listed (a new index without those files would lose them). Run
**Update** again once that is fixed. A file that cannot be read at all (a
damaged PDF) is skipped as in any pass and does not stop the build.

Both report the same counts — files added, updated, removed, and skipped
(unreadable files, recorded rather than aborting the whole pass), plus the
total chunk count written that pass. Both also flag any configured source
folder/file that doesn't currently resolve to a real, readable path (a
typo, a deleted folder, a cloud-synced placeholder mount, or an
un-normalized URI) — CLI as a `WARNING` line, GUI as a popup — instead of
silently indexing zero files with no explanation.

% CHECK(Jan): not run, needs an embedding model (`kb build`, `kb update` and `kb query` below).
% Without one configured they stop with "references unknown embedding profile", as described.
```bash
aida kb build usaxs-notes
aida kb update usaxs-notes
```

(knowledge-bases-query)=
## Debugging retrieval

To see what passages a question would retrieve without spending a real
chat turn:

```bash
aida kb query usaxs-notes "how do I subtract dark current?" --top-k 5
```

This embeds the question, scores it against every stored chunk by cosine
similarity, and prints each result's source path, heading (if any),
similarity score, and text — the same retrieval path the agent uses during
a chat turn, run standalone.

**Speed.** In a chat, each knowledge base's vectors are loaded once and
kept in memory (reloaded automatically when the index is rebuilt), and the
scoring runs off the GUI's event loop, so retrieval adds well under a
second per turn even at around 12,000 chunks. If NumPy is installed in
AIDA's environment (it is whenever pyIrena is), it is used and retrieval
takes a few milliseconds; without it AIDA uses a pure-Python fallback that
gives the same results. NumPy is not required.

(knowledge-bases-panel)=
## Updating from the main window

The **Knowledge Bases** section of the session column lists the active
workspace's knowledge bases with their chunk counts. **Update** indexes new
and changed files and drops deleted ones; **Rebuild** re-indexes every file
from scratch, and asks first, since with a remote embedding profile it sends
every file again. One build runs at a time. While it runs, the section
counts the files ("Updating usaxs-notes… 12 of 340 files"; an Update counts
only new and changed files) and offers **Cancel**, which stops at once:
the file being embedded is not kept, the files already indexed stay
indexed, and the next **Update** carries on from there. A knowledge base
already being built, from this section or from **Knowledge Bases…**, is
not started a second time; the status line says so. The result (files added, updated,
removed) is shown when it finishes. **Knowledge Bases…** opens the full
dialog, which shows the same count and a **Cancel** button for a build
started there.

(knowledge-bases-workspace)=
## Attaching a knowledge base to a workspace

% CHECK(Jan): the Workspaces dialog's Add/Edit form now has a "Knowledge bases" tick list (see
% the screenshot on guides/workspaces.md), so "CLI/config-file only" and "the workspace GUI's
% editable fields don't include knowledge_bases" look out of date. (The Folders panel indeed
% has no such control.)
A workspace searches only the knowledge bases named in its
`knowledge_bases` list (see [workspaces.md](workspaces.md)). This link is
**CLI/config-file only today** — the knowledge management dialog manages
knowledge bases themselves (add/edit/remove/build/update) but has no
control for assigning one to a workspace, and the workspace GUI's editable
fields don't include `knowledge_bases` either. Set it with:

```bash
aida workspace edit usaxs-review --knowledge-bases usaxs-notes,another-kb
```

or by hand-editing the workspace's `knowledge_bases:` entry in
`workspaces.yaml`.

(knowledge-bases-chat)=
## What you see in chat

When a workspace's knowledge base(s) contribute passages to a turn, the
chat view shows a collapsed row: **"📚 Retrieved N passage(s) from M
knowledge base(s)"**. Clicking its **Details** button expands it to show,
per passage, the source file name, heading (if any), similarity score, and
the retrieved text — grouped by which knowledge base it came from.

```{figure} img/knowledge-bases/knowledge-bases-03-retrieval.png
:alt: The retrieval row expanded. Header: Retrieved 2 passage(s) from 1 knowledge base(s), with a Details button. Below, from knowledge base usaxs-notes, two passages, each with file name, heading, score and text.

The retrieval row after **Details**, with two example passages from `usaxs-notes`.
```

(knowledge-bases-mismatch)=
## Caveat: embedding profile mismatches aren't comparable

An index is tied to the embedding profile it was built with. If you query a
knowledge base whose `embedding_profile` in `knowledge.yaml` no longer
matches the profile actually used to build its stored vectors, AIDA refuses
to compare them (`EmbeddingProfileMismatchError`) rather than returning a
meaningless similarity score — two different embedding models produce
vector spaces that aren't comparable to each other. In chat this is treated
as "no retrieval this turn" rather than a hard failure; the CLI/GUI report
it explicitly and the fix is the same either way: rebuild the knowledge
base (`aida kb build <name>`) so its index matches the profile currently
configured.
