(anisa)=
# Anisa and AIDA

**Related:** [pyirena.md](pyirena.md) · [bernardyn.md](bernardyn.md) · [mcp-servers.md](../reference/mcp-servers.md) · [workspaces.md](workspaces.md)

[Anisa](https://github.com/jilavsky/Anisa) models and fits small-angle
scattering from populations of anisotropic spheroids measured along several
directions of Q. Its MCP server (`anisa-mcp`) gives the agent nine tools, all
named `anisa_…`:

| Tool | Use |
|---|---|
| `anisa_list_files` | Find Anisa projects (`*.anisa.json`) and results (`*.anisa.h5`) |
| `anisa_describe` | A project's populations, directions and which parameters are fitted |
| `anisa_calculate` | Chi-squared of the current model |
| `anisa_fit` | Fit, write a results file, and return every parameter with its error |
| `anisa_anisotropy` | I(angle) at a fixed \|Q\| against the measured cuts |
| `anisa_read_results` | Read a saved fit |
| `anisa_export_bernardyn` | Export for plotting in [Bernardyn](bernardyn.md) |
| `anisa_list_test_systems`, `anisa_write_test_system` | Synthetic data with known truth, to try the tools without data |

The server tells the model the usual order (find, describe, calculate, fit)
and the units: Q in Å⁻¹, intensity in cm⁻¹, radius in Å. AIDA does not
import Anisa; it starts `anisa-mcp` as a separate program and talks to it
over MCP, so Anisa can live in its own conda environment.

(anisa-setup)=
## Setting it up

```bash
pip install "anisa[mcp]"     # if you don't have it already
aida mcp add-anisa           # finds it and configures AIDA in one step
aida mcp test anisa          # confirms it starts and lists its tools
```

In the GUI, the same thing is **Add Anisa…** in **MCP Servers…** (under
*Add a server*). AIDA shows the command it found, the version and the
groups, and adds the server only when you confirm. On the first-run
onboarding screen, Anisa is added by the same button as pyIrena and
Bernardyn when it is installed.

If Anisa is somewhere detection does not look, or there are several
installations:

```bash
aida mcp find-anisa    # report what would be found, change nothing
aida mcp add-anisa --command /path/to/envs/anisa/bin/anisa-mcp
aida mcp add-anisa --first    # several found: use the first without asking
```

Detection looks in the same places as for pyIrena: AIDA's own environment,
`PATH`, `python -m anisa.mcp.server`, then sibling conda and mamba
environments (see [pyirena.md](pyirena.md#where-it-looks)).

(anisa-configures)=
## What it configures

- **Groups `pyirena-analysis` and `anisa`.** Anisa depends on pyIrena and
  fits the same kind of data, and nine tools cost little next to pyIrena's,
  so a workspace already using `pyirena-analysis` gets Anisa without a
  second step. Use the `anisa` group for a workspace that wants only
  Anisa. Change either with `--groups` or in the server's form.
- **`ANISA_DATA_ROOT`**, the folder tree every file the server reads or
  writes must be in: projects, the data files they refer to, and fit
  results. The GUI sets it to the open workspace's first source folder;
  the CLI sets it with `--data-root`. Without it, Anisa uses its working
  directory, which for a server AIDA starts is not a folder you chose.
- **Stop** leaves an Anisa call running in the background and reports how
  it ended (see [Stopping a turn](../getting-started/gui-overview.md#stopping-a-turn)):
  a fit writes its results file either way.
