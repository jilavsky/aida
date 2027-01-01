(providers-and-secrets)=
# Providers and secrets

**Related:** [installation.md](../getting-started/installation.md) · [workspaces.md](../guides/workspaces.md) · [knowledge-bases.md](../guides/knowledge-bases.md) · [context-and-limits.md](context-and-limits.md)

A **provider profile** tells AIDA how to reach one LLM endpoint: a name, a
`kind`, a `base_url`, a `model`, and a `secret_ref` pointing at the OS
keychain (never a raw key). Profiles live in `~/.aida/providers.yaml`, and a
workspace picks one by name (see [workspaces.md](../guides/workspaces.md)).

(providers-and-secrets-fields)=
## Provider profile fields

Each entry under `profiles:` in `providers.yaml` has:

| Field | Meaning |
|---|---|
| `kind` | `"openai_compat"` or `"anthropic"` (default `"openai_compat"`) |
| `base_url` | Endpoint URL, or `null`/omitted to use the SDK's default |
| `model` | Model name/id passed to the provider |
| `secret_ref` | Name of a keychain entry (see [Secrets](#secrets)), or `null` if the endpoint needs no key |
| `capability_notes` | Free-text note to yourself (e.g. "small local model — prefer lean MCP groups") |
| `max_tokens` | Cap on the reply length, in tokens. Omit/`null` to use the provider default — **note that Anthropic's default is 4096**, which a long generated report will hit (you'll see a "reply hit the max-tokens limit" notice when it does). **Do not set this to your model's total context size** — see the callout below the table |
| `temperature` | Sampling temperature. Omit/`null` for AIDA's default of `0.7` |
| `supports_vision` | `true` lets AIDA send images to this model — plot PNGs that MCP tools return, and image files you attach in the GUI. Defaults to `false`, because a model that can't accept images errors out the moment a tool returns one. Turn it on for any vision-capable model (Claude, GPT-4o-class, a local vision model) |
| `usd_per_m_input` / `usd_per_m_output` | Your actual price per million tokens, used for the session cost estimate. Set both to `0` for a free local model so the estimate stops pretending it costs anything; omit them and a generic default rate is used |
| `context_window` | The model's TOTAL context window, in tokens. Omit/`null` to fall back to `config.yaml`'s global `max_context_tokens` (see [context-and-limits.md](context-and-limits.md)). **Not the same field as `max_tokens` above** — `max_tokens` caps the *output* this profile generates; `context_window` is the model's total window that the output, the conversation history, and every enabled MCP server's tool schemas all have to fit inside together |

% CHECK(Jan): "All six are optional" — the table has ten rows (kind … context_window); which six?
All six are optional and can be set per profile — that's the point of
having several profiles for the same endpoint (a cheap fast one and a
careful long-output one, say).

> **Common mistake: `max_tokens` set to the model's full context size.**
> `max_tokens` is *only* how many tokens this reply is allowed to generate
> — a good value is usually 4096-16000. It is easy to misread as "the
> model's total window" and set it to that instead (e.g. `max_tokens:
> 262000` on a 262k-context model). That single mistake breaks history
> budgeting unconditionally: `aida.core.context.history_budget` computes
> `context_window * 0.85 - max_tokens - tool_schema_tokens`, so once
> `max_tokens` alone is close to or larger than the window, the result is
> negative before any tool schema is even counted, and you'll see this in
> the logs on every turn:
>
> ```
> WARNING  aida.context: context budget clamped to the 8000-token floor:
> context_window=250000, reserved_output_tokens=262000, tool_schema_tokens=7815
> leaves only -57315 — consider a leaner MCP group or a larger context_window
> ```
>
> If you see that warning, check `max_tokens` first — a "leaner MCP group
> or larger context_window" rarely fixes it if `reserved_output_tokens`
> (which comes straight from `max_tokens`) is the real problem.
> `aida doctor`'s `max_tokens_vs_context_window` check catches this
> configuration and fails specifically on it.

```yaml
profiles:
  argo-claude-long:
    kind: anthropic
    base_url: "https://apps.inside.anl.gov/argoapi/"
    model: "claude-sonnet"
    secret_ref: "argo-claude"
    max_tokens: 16000           # long reports need the headroom
    temperature: 0.2            # analysis, not prose
    supports_vision: true       # let it actually look at the plots
    usd_per_m_input: 3.0
    usd_per_m_output: 15.0
    context_window: 200000      # Claude's real window — see context-and-limits.md
```

### Vision: letting the model see the plots

With `supports_vision: true`, an `ImageArtifact` a tool returns (a pyIrena
fit or residuals plot, for instance) is attached to the tool result the
model reads, so it can judge the fit rather than only reporting numbers.
Images you attach or drag into the GUI's input box are sent the same way.
Two limits worth knowing:

- Only the few most recent images are attached (a recency cap), and they're
  downscaled to bound token cost — that needs the `docs` extra (Pillow);
  without it the original-size bytes are sent.
- Tool-result images are only sent for `kind: anthropic`. OpenAI's
  chat-completions API rejects multi-part content on `tool` messages, so on
  `openai_compat` profiles only *your* attachments are sent as images.

`kind` only picks the wire protocol — OpenAI, Ollama, LM Studio, Unsloth
Desktop, or any other OpenAI-compatible server are all `kind: openai_compat`,
distinguished from each other by `base_url`/`model`, not by `kind`.

### `openai_compat` example — local Ollama model

```yaml
profiles:
  ollama-qwen:
    kind: openai_compat
    base_url: "http://localhost:11434/v1"
    model: "qwen2.5:14b"
    secret_ref: null            # local endpoints often need no key
    capability_notes: "small local model — prefer lean MCP groups"
```

### `anthropic` example — Claude via the ANL Argo proxy

```yaml
profiles:
  argo-claude:
    kind: anthropic
    base_url: "https://apps.inside.anl.gov/argoapi/"
    model: "claude-sonnet"
    secret_ref: "argo-claude"   # holds your ANL username, not an API key
    capability_notes: "cloud model via institutional proxy"
```

Claude direct (no proxy) is the same `kind: anthropic` shape with
`base_url: null` (SDK default) and `secret_ref` pointing at a keychain entry
holding your Anthropic API key instead of an ANL username.

### `OpenRouter` example — OpenRouter free random AI (NOT SECURE OR PRIVATE)

```yaml
profiles:
  openRouter:
    kind: openai_compat
    base_url: "https://openrouter.ai/api/v1"
    model: "openrouter/free"
    secret_ref: "openrouter"   # holds your openrouter API key - see below
    capability_notes: "Random free model, not secure or private"
```

Openrouter is AI providers proxy providing selection of paid and free AI models.
To test capabilities, you can use Aida with this model - with varying results. 
Go to https://openrouter.ai and setup free account and key API key, configure 
through GUI "Secret ref."="opnerouter" and "Secret value"= your_key.
% CHECK(Jan): "opnerouter" looks like a typo for the secret_ref "openrouter" used in the YAML above.
OpenRouter forwards your requests to random free model offered by providers. 
Works, but occasionally tool calling fails depending on model used.  
*Remember, your data are stored and used for training!!!!*

(providers-and-secrets-embedding)=
## Embedding profiles

Embedding profiles have the exact same shape (`kind`, `base_url`, `model`,
`secret_ref`, `capability_notes`) but live under a separate
`embedding_profiles:` key in `providers.yaml`, because turning text into
vectors is a different capability than chat. They're only needed for RAG
knowledge bases — see [knowledge-bases.md](../guides/knowledge-bases.md). Today only
`kind: openai_compat` is implemented (there's no `anthropic` embeddings kind
— Anthropic has no first-party embeddings API):

```yaml
embedding_profiles:
  ollama-embed:
    kind: openai_compat
    base_url: "http://localhost:11434/v1"
    model: "nomic-embed-text"
    secret_ref: null
    capability_notes: "local embeddings — no data leaves the machine"
```

(secrets)=
## Secrets

`providers.yaml` **never** stores a raw secret — only a `secret_ref` name.
The actual API key or ANL username is resolved at runtime, in this order:

1. An `AIDA_SECRET_<PROFILE>` environment variable, where `<PROFILE>` is the
   profile name upper-cased with `-` turned into `_` (e.g. `secret_ref:
   argo-claude` → `AIDA_SECRET_ARGO_CLAUDE`). Checked first, so it always
   wins — useful for headless/CI use where there's no OS keychain session.
2. The OS keychain (via the `keyring` package), under the service name
   `aida`. On a console/SSH login to a Linux machine with no desktop
   session (common on beamline control machines), storing a secret this way
   can fail with a locked/unavailable keyring — see
   [installation.md](../getting-started/installation.md#storing-a-secret-fails-with-keyringlocked-on-headless-linux)
   for the fix (option 1, above, sidesteps it entirely).

To store a secret in the keychain, run:

```bash
aida config secret set argo-claude <your-ANL-username>
```

Then set that profile's `secret_ref: argo-claude` in `providers.yaml` (the
name, not the value).

To check whether a secret is set — this only reports `set`/`not set`, it
never prints the value itself:

```bash
aida config secret get argo-claude
```

To remove a stored secret:

```bash
aida config secret delete argo-claude
```

**Hard rule:** `providers.yaml` only ever stores a `secret_ref` name.
Pasting a real API key or username directly into `providers.yaml` defeats
the whole point of this design — don't do it.

(providers-and-secrets-gui)=
## GUI: editing profiles

The **Providers** dialog (**Configure → Providers…**) has two tabs — Provider
Profiles and Embedding Profiles — and each supports **Add**, **Edit**,
**Remove**, and **Test** against the corresponding half of
`providers.yaml`. "Test" performs the same live reachability check `aida
doctor` does, for the one profile you are editing.

**Rename…** (Provider Profiles tab) renames a profile and every place that
names it: the workspaces and workflows that use it, the page conversion
profile in Settings, and the profile AIDA starts with next time. A chat
that is running on it keeps running under the new name. Afterwards AIDA
lists what it updated; a file it could not write is named, as it still
uses the old name. Conversations keep the name they were recorded with.
Embedding profiles have no Rename: a knowledge base's index records the
profile it was built with, and a new name there would rebuild it.
**Remove…** lists the workspaces, workflows and settings that still use
the profile before it asks.

```{figure} img/providers-and-secrets/providers-and-secrets-01-providers-dialog.png
:alt: The Providers dialog. Two tabs, Provider Profiles and Embedding Profiles; on the left the list with claude-direct and local-ollama, under it the Add, Edit, Remove and Test buttons; on the right the Details box for claude-direct showing kind anthropic, model, secret_ref claude-direct and supports_vision True. Numbered circles mark the parts described in the legend.

The Providers dialog with two profiles.
```

1. **Provider Profiles / Embedding Profiles** tabs: the `profiles:` and `embedding_profiles:`
   halves of `providers.yaml`.
2. **Profile list**; the selected profile's fields are shown under **Details**.
3. **Add… / Edit… / Remove…** (the Provider Profiles tab also has
   **Rename…**; not in this picture).
4. **Test**: the live reachability check.

```{figure} img/providers-and-secrets/providers-and-secrets-02-profile-form.png
:alt: The Edit Provider Profile form for claude-direct. Fields Name, Kind (anthropic), Base URL (empty, SDK default), Model, Secret ref (claude-direct), Secret value (empty, placeholder says leave blank to keep the existing keychain secret), Capability notes, then Max tokens, Temperature, Input cost, Output cost and Context window, each with an Override checkbox, and a Vision checkbox (ticked).

**Edit…** on `claude-direct`. Each optional numeric field has an **Override** box; unticked
means the field is unset and its default applies.
```

Hand-editing `~/.aida/providers.yaml` still works and is still the
documented source of truth for anything the dialog does not cover. Secrets
never appear in either place: the dialog stores a `secret_ref` exactly as
the file format does, and the values themselves are set with `aida config
secret set/get/delete` (above) or through the OS keychain.

% CHECK(Jan): the form also has a **Secret value** field ("leave blank to keep the existing
% keychain secret") that stores the value in the keychain on OK, so the GUI can set secrets
% itself; the paragraph above suggests it cannot. The OpenRouter section already uses it.

## Full example

Rather than re-deriving every field, see
[`examples/config/providers.yaml`](https://github.com/jilavsky/aida/blob/main/examples/config/providers.yaml) in the
repo for a fully commented example covering local (Ollama), direct Claude,
and Argo-proxied profiles for both `profiles:` and `embedding_profiles:`.

(providers-and-secrets-checking)=
## Checking a profile actually works

`aida doctor` does a live reachability check against every configured
provider profile (not just "is it present in the file") — run it after
adding or editing a profile to confirm AIDA can actually reach it. For an
Anthropic profile this check is free: it calls the models-list endpoint
rather than sending a real (paid) completion, so running `doctor` — or
re-validating a profile in the Providers… dialog — doesn't cost anything.

```bash
aida doctor
```
