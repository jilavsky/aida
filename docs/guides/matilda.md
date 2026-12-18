(matilda)=
# Matilda and AIDA

**Related:** [pyirena.md](pyirena.md) · [bernardyn.md](bernardyn.md) · [mcp-servers.md](../reference/mcp-servers.md) · [workspaces.md](workspaces.md)

[Matilda](https://github.com/APS-USAXS/Matilda) reduces the USAXS, SAXS and
WAXS data of APS 12-ID-E. Its MCP server (`matilda-mcp`) lets the agent
re-reduce a user's data, check the instrument, and read tune scans:

| Group | Tool | Use |
|---|---|---|
| Discovery | `matilda_list_files`, `matilda_inspect_file`, `matilda_find_blanks` | What the scans are, how they were reduced, which blanks fit |
| Reduce | `matilda_describe_parameters`, `matilda_reduce` | Re-reduce with another blank, thickness, transmission, Qmin or desmearing method |
| Review | `matilda_compare_reductions` | What changed between the original and the re-reduced copy, and where in Q |
| Instrument | `matilda_instrument_status`, `matilda_fitness_report` | Beam, energy, flux, the front-to-back fitness report (live EPICS, read-only) |
| Scans | `matilda_list_scans` | Recent tune and find scans with good/bad verdicts (Tiled) |

`matilda_reduce` is the only tool that writes. It never changes the
originals: it copies each scan file and its blank into a sibling
`<folder>_rereduced` folder and reduces the copy, and the copy records that
an AI agent reduced it and why.

AIDA does not import Matilda. It launches `matilda-mcp` as a subprocess and
speaks MCP over stdio, so Matilda can live in its own conda environment.

---

(matilda-setup)=
## Setting it up

```bash
pip install -e "/path/to/Matilda[mcp,epics]"     # in Matilda's environment
aida mcp add-matilda --epics-addr "HOST:PORT" --data-root /path/to/USAXS_data
aida mcp test matilda                            # confirms it starts and lists its tools
```

`--epics-addr` is the Channel Access gateway, or gateways separated by
spaces, that the instrument tools use. Without it the instrument tools
report every PV as unreachable. AIDA does not pass your shell's environment
to MCP servers, so `EPICS_CA_ADDR_LIST` has to be in the server's
configuration. If your shell already sets it, the command picks it up.

If Matilda lives somewhere detection doesn't look, point at it directly:

```bash
aida mcp find-matilda    # report what would be found, change nothing
aida mcp add-matilda --command /path/to/envs/matilda/bin/matilda-mcp
```

Detection order is the same as pyIrena's (AIDA's own environment, `PATH`,
`python -m matilda.mcp.server`, then sibling conda/mamba environments); see
[pyirena.md](pyirena.md#where-it-looks). There is no GUI button for Matilda
yet; use the command, then manage the server in **MCP Servers…** as usual.

(matilda-configures)=
## What `add-matilda` configures

| Setting | Value | Why |
|---|---|---|
| `command` | The absolute path to `matilda-mcp` | A GUI app inherits no shell `PATH`. |
| `groups` | `matilda`, `pyirena-analysis`, `instrument-status` | `matilda` for a workspace that only re-reduces or checks the instrument; `pyirena-analysis` because re-reduced copies go straight to pyIrena's merge and fit tools; `instrument-status` because Matilda carries the instrument checks. Override with `--groups`. |
| `confirm_tools` | `matilda_reduce` | AIDA asks you before every re-reduction, whatever the workspace's safety mode. |
| `skills` | `matilda-usage`, `usaxs-rereduction` | Installed from Matilda's package into `~/.aida/skills/`. A skill you already have is never overwritten. |
| `EPICS_CA_ADDR_LIST`, `EPICS_CA_AUTO_ADDR_LIST` | From `--epics-addr` (or your shell), and `NO` | So the instrument tools reach the IOCs through the gateway only. |
| `MATILDA_DATA_ROOT` | Only with `--data-root DIR` | Every file Matilda reads and every copy it writes must stay inside DIR. Use the user or experiment folder: copies go next to the technique folder, into `<folder>_rereduced`. |
| `MATILDA_OUTPUT_ROOT` | Only with `--output-root DIR` | Put the re-reduced copies there instead of next to the originals. |
| `env.PATH` | The server's own environment prefix, first | A cross-environment stdio server otherwise can't find its shared libraries (fatal on Windows). |

Matilda also ships a `usaxs-instrument` skill. It is not attached by
default, because aievaluator installs a skill with the same name, which
Matilda is replacing.

(matilda-workspace)=
## Enabling it in a workspace

```bash
aida workspace edit my-analysis   --mcp-group pyirena-analysis    # with pyIrena (and Bernardyn)
aida workspace edit my-reduction  --mcp-group matilda             # Matilda only
aida workspace edit beam-check    --mcp-group instrument-status   # instrument status
```

(matilda-what-good-looks-like)=
## What good looks like

```
[mcp] matilda: 9 tool(s)
```

Then ask for something concrete:

> The sample in `S12_0042.h5` looks over-subtracted at high Q. Which blanks
> could I use instead?

The agent inspects the file, lists candidate blanks, proposes one, and
waits for your agreement. AIDA then asks you to confirm `matilda_reduce`.
Afterwards the agent compares the copy with the original.

(matilda-troubleshooting)=
## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Instrument results say `unreachable` | No Channel Access route: `EPICS_CA_ADDR_LIST` missing or wrong in the server's `env` | `aida mcp add-matilda --epics-addr "HOST:PORT" --force` |
| Changed the server's `env`, nothing changed | The running server still has the old environment | Restart AIDA |
| `PATH_OUTSIDE_ROOT` | The file, or the `<folder>_rereduced` copy, is outside `MATILDA_DATA_ROOT` | Set the data root to the user or experiment folder (`--data-root DIR --force`) |
| `No module named 'mcp'` | Matilda installed without its MCP extra | `pip install -e "/path/to/Matilda[mcp]"` in that environment |
| Server configured, but the model has no Matilda tools | The workspace's `mcp_group` doesn't include it | `aida workspace edit W --mcp-group matilda` |
| `skills: could not locate Matilda's skills folder` | Matilda older than the version that ships `matilda/skills/` | Update Matilda, or `--skills-dir PATH` |
