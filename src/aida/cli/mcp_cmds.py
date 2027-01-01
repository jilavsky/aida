"""``aida mcp`` — manage MCP servers, groups, and per-tool permissions
without hand-editing ``mcp.json`` (Phase 7, planning/completed/phase07_mcp_management.md).

Mirrors ``aida.cli.workspace_cmds``'s exact pattern: each subcommand handler
loads settings, mutates, saves, prints a plain result, and returns 0/1 —
no exceptions escape ``main()``. ``new``/``edit`` (here: ``add``/``edit``)
share the same "``defaults=True`` for add, ``defaults=False`` (unset flag =
unchanged) for edit" flag-building helper as workspaces.

One CLI-specific limitation, not present in the GUI dialog that will also
edit these fields: ``--arg``/``--env`` are repeatable flags, so there is no
way to explicitly set a server's ``args``/``env`` to *empty* via ``edit`` —
only to leave them unchanged (no flags given) or replace them (one or more
given). Not required by any Phase 7 acceptance criterion; the GUI's
multi-line text fields have no such ambiguity (zero lines = empty).
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from aida.config.paths import ensure_scratch_dir, install_bundled_skills, install_skills_from
from aida.config.settings import McpServerConfig, Settings, load_settings, save_mcp_config
from aida.mcp.aievaluator_setup import (
    DEFAULT_SERVER_NAME as AIEVALUATOR_DEFAULT_NAME,
)
from aida.mcp.aievaluator_setup import (
    DEFAULT_SKILLS as AIEVALUATOR_SKILLS,
)
from aida.mcp.aievaluator_setup import (
    AievaluatorMcpCandidate,
    aievaluator_server_config,
    find_aievaluator_mcp,
    find_aievaluator_skills_dir,
)
from aida.mcp.anisa_setup import DEFAULT_GROUPS as ANISA_GROUPS
from aida.mcp.anisa_setup import DEFAULT_SERVER_NAME as ANISA_DEFAULT_NAME
from aida.mcp.anisa_setup import anisa_server_config, anisa_version, find_anisa_mcp
from aida.mcp.bernardyn_setup import (
    DEFAULT_GROUPS as BERNARDYN_GROUPS,
)
from aida.mcp.bernardyn_setup import (
    DEFAULT_SERVER_NAME as BERNARDYN_DEFAULT_NAME,
)
from aida.mcp.bernardyn_setup import (
    bernardyn_server_config,
    bernardyn_version,
    find_bernardyn_mcp,
)
from aida.mcp.config_io import merge_mcp_config
from aida.mcp.env_discovery import ScriptCandidate, resolve_ca_addr_list
from aida.mcp.epics_mcp_setup import (
    STAFF_SERVER_NAME,
    USER_SERVER_NAME,
    epics_mcp_server_configs,
    find_epics_mcp,
    find_epics_mcp_examples_dir,
    install_epics_mcp_policies,
)
from aida.mcp.groups import add_group, delete_group, known_group_names, resolve_group
from aida.mcp.manager import McpManager
from aida.mcp.matilda_setup import (
    DEFAULT_GROUPS as MATILDA_GROUPS,
)
from aida.mcp.matilda_setup import (
    DEFAULT_SERVER_NAME as MATILDA_DEFAULT_NAME,
)
from aida.mcp.matilda_setup import (
    DEFAULT_SKILLS as MATILDA_SKILLS,
)
from aida.mcp.matilda_setup import (
    find_matilda_mcp,
    find_matilda_skills_dir,
    matilda_server_config,
    matilda_version,
)
from aida.mcp.pyirena_setup import (
    DEFAULT_GROUP,
    DEFAULT_SERVER_NAME,
    DEFAULT_SKILLS,
    find_pyirena_mcp,
    pyirena_server_config,
    pyirena_version,
)


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _parse_kv_pairs(pairs: list[str], *, flag: str) -> dict[str, str]:
    """Parse repeatable ``KEY=VALUE`` flag values — shared by ``--env`` and
    ``--header``, which have the identical shape."""
    result: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise ValueError(f"{flag} expects KEY=VALUE, got {pair!r}")
        result[key] = value
    return result


def _get_server(settings: Settings, name: str) -> McpServerConfig | None:
    return settings.mcp.servers.get(name)


def _print_server(server: McpServerConfig) -> None:
    print(f"name:           {server.name}")
    print(f"type:           {server.type}")
    if server.type == "http":
        print(f"url:            {server.url}")
        print(f"headers:        {', '.join(f'{k}=***' for k in server.headers) or '(none)'}")
    else:
        print(f"command:        {server.command}")
        print(f"args:           {' '.join(server.args) or '(none)'}")
        print(f"env:            {', '.join(f'{k}=***' for k in server.env) or '(none)'}")
    print(f"groups:         {', '.join(server.groups) or '(none)'}")
    print(f"skills:         {', '.join(server.skills) or '(none)'}")
    print(f"disabled_tools: {', '.join(server.disabled_tools) or '(none)'}")
    print(f"confirm_tools:  {', '.join(server.confirm_tools) or '(none)'}")
    if server.extra:
        print(f"extra (unrecognized keys preserved as-is): {', '.join(server.extra)}")


# --- server subcommands ------------------------------------------------------


def cmd_server_list(_args: argparse.Namespace) -> int:
    settings = load_settings()
    if not settings.mcp.servers:
        print("No MCP servers configured.")
        return 0
    for name, server in sorted(settings.mcp.servers.items()):
        target = server.url if server.type == "http" else server.command
        print(
            f"{name:<20} type={server.type:<6} target={target or '(none)':<30} "
            f"groups={','.join(server.groups) or '(none)':<20} "
            f"disabled_tools={len(server.disabled_tools)} confirm_tools={len(server.confirm_tools)}"
        )
    return 0


def cmd_server_show(args: argparse.Namespace) -> int:
    settings = load_settings()
    server = _get_server(settings, args.name)
    if server is None:
        print(
            f"Unknown MCP server {args.name!r}. Configured: {', '.join(sorted(settings.mcp.servers)) or '(none)'}"
        )
        return 1
    _print_server(server)
    return 0


def cmd_server_add(args: argparse.Namespace) -> int:
    settings = load_settings()
    if _get_server(settings, args.name) is not None:
        print(f"MCP server {args.name!r} already exists — use `aida mcp server edit` to change it.")
        return 1
    try:
        env = _parse_kv_pairs(args.env_list or [], flag="--env")
        headers = _parse_kv_pairs(args.header_list or [], flag="--header")
    except ValueError as exc:
        print(str(exc))
        return 1

    server = McpServerConfig(
        name=args.name,
        command=args.command or "",
        args=list(args.args_list or []),
        env=env,
        type=args.type,
        url=args.url or "",
        headers=headers,
        groups=_split_csv(args.groups or ""),
        skills=_split_csv(args.skills or ""),
    )
    settings.mcp.servers[args.name] = server
    save_mcp_config(settings.mcp)
    print(f"Added MCP server {args.name!r}.")
    return 0


def cmd_server_edit(args: argparse.Namespace) -> int:
    settings = load_settings()
    existing = _get_server(settings, args.name)
    if existing is None:
        print(f"Unknown MCP server {args.name!r} — use `aida mcp server add` to create it.")
        return 1
    try:
        env = (
            _parse_kv_pairs(args.env_list, flag="--env")
            if args.env_list is not None
            else existing.env
        )
        headers = (
            _parse_kv_pairs(args.header_list, flag="--header")
            if args.header_list is not None
            else existing.headers
        )
    except ValueError as exc:
        print(str(exc))
        return 1

    updated = McpServerConfig(
        name=args.name,
        command=args.command if args.command is not None else existing.command,
        args=list(args.args_list) if args.args_list is not None else existing.args,
        env=env,
        type=args.type if args.type is not None else existing.type,
        url=args.url if args.url is not None else existing.url,
        headers=headers,
        groups=_split_csv(args.groups) if args.groups is not None else existing.groups,
        skills=_split_csv(args.skills) if args.skills is not None else existing.skills,
        disabled_tools=existing.disabled_tools,
        confirm_tools=existing.confirm_tools,
        extra=existing.extra,
    )
    settings.mcp.servers[args.name] = updated
    save_mcp_config(settings.mcp)
    print(f"Updated MCP server {args.name!r}.")
    return 0


def cmd_server_remove(args: argparse.Namespace) -> int:
    settings = load_settings()
    if _get_server(settings, args.name) is None:
        print(f"Unknown MCP server {args.name!r}.")
        return 1
    if not args.yes:
        answer = input(f"Remove MCP server {args.name!r}? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Aborted.")
            return 1
    del settings.mcp.servers[args.name]
    save_mcp_config(settings.mcp)
    print(f"Removed MCP server {args.name!r}.")
    return 0


def _toggle_tool(args: argparse.Namespace, *, field: str, add: bool, verb: str) -> int:
    settings = load_settings()
    server = _get_server(settings, args.name)
    if server is None:
        print(f"Unknown MCP server {args.name!r}.")
        return 1
    tools: list[str] = getattr(server, field)
    if add:
        if args.tool not in tools:
            tools.append(args.tool)
    else:
        if args.tool in tools:
            tools.remove(args.tool)
    save_mcp_config(settings.mcp)
    print(f"{verb} {args.tool!r} on {args.name!r}.")
    return 0


def cmd_server_disable_tool(args: argparse.Namespace) -> int:
    return _toggle_tool(args, field="disabled_tools", add=True, verb="Disabled tool")


def cmd_server_enable_tool(args: argparse.Namespace) -> int:
    return _toggle_tool(args, field="disabled_tools", add=False, verb="Enabled tool")


def cmd_server_confirm_tool(args: argparse.Namespace) -> int:
    return _toggle_tool(
        args, field="confirm_tools", add=True, verb="Marked confirm-before-run for tool"
    )


def cmd_server_unconfirm_tool(args: argparse.Namespace) -> int:
    return _toggle_tool(
        args, field="confirm_tools", add=False, verb="Cleared confirm-before-run for tool"
    )


# --- group subcommands -------------------------------------------------------


def cmd_group_list(_args: argparse.Namespace) -> int:
    settings = load_settings()
    names = known_group_names(settings.mcp)
    if not names:
        print("No groups referenced by any configured server.")
        return 0
    for name in names:
        members = sorted(s.name for s in resolve_group(settings.mcp, name))
        print(f"{name:<20} servers: {', '.join(members)}")
    return 0


def cmd_group_add(args: argparse.Namespace) -> int:
    settings = load_settings()
    server_names = _split_csv(args.servers)
    if not server_names:
        print(
            "--servers must name at least one existing server — a group with zero members can't be created."
        )
        return 1
    unknown = [name for name in server_names if name not in settings.mcp.servers]
    if unknown:
        print(f"Unknown server name(s): {', '.join(unknown)}")
        return 1
    updated = add_group(settings.mcp, args.name, server_names)
    save_mcp_config(settings.mcp)
    if updated == 0:
        print(
            f"Group {args.name!r} already includes all of: {', '.join(server_names)} — nothing to do."
        )
        return 0
    print(f"Added group {args.name!r} to {updated} of {len(server_names)} requested server(s).")
    return 0


def _print_rename_result(old: str, new: str, result) -> int:
    print(f"Renamed {old!r} -> {new.strip()!r}.")
    for ref in result.references:
        print(f"  also updated: {ref}")
    for failure in result.failed:
        print(f"  NOT updated (still uses {old!r}): {failure}")
    return 1 if result.failed else 0


def cmd_group_rename(args: argparse.Namespace) -> int:
    """Rename a group on every server, and in every workspace and workflow
    that uses it (``aida.core.renames.rename_mcp_group``)."""
    from aida.config.store import ConfigStore
    from aida.core.renames import RenameError, rename_mcp_group

    try:
        result = rename_mcp_group(ConfigStore(), args.old, args.new)
    except RenameError as exc:
        print(str(exc))
        return 1
    return _print_rename_result(args.old, args.new, result)


def cmd_server_rename(args: argparse.Namespace) -> int:
    """Rename a server, and every pre-approved tool and tool result limit
    that names its tools (``aida.core.renames.rename_server``)."""
    from aida.config.store import ConfigStore
    from aida.core.renames import RenameError, rename_server

    try:
        result = rename_server(ConfigStore(), args.old, args.new)
    except RenameError as exc:
        print(str(exc))
        return 1
    return _print_rename_result(args.old, args.new, result)


def cmd_group_delete(args: argparse.Namespace) -> int:
    settings = load_settings()
    updated = delete_group(settings.mcp, args.name)
    if updated == 0:
        print(f"Group {args.name!r} isn't referenced by any server — nothing to delete.")
        return 1
    save_mcp_config(settings.mcp)
    print(f"Deleted group {args.name!r} from {updated} server(s).")
    return 0


# --- import / test ------------------------------------------------------------


def cmd_import(args: argparse.Namespace) -> int:
    path = Path(args.path).expanduser()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"Could not read {path}: {exc}")
        return 1
    except ValueError as exc:
        print(f"{path} is not valid JSON: {exc}")
        return 1

    settings = load_settings()
    overwrite = set(_split_csv(args.overwrite or ""))
    result = merge_mcp_config(settings.mcp, raw, overwrite=overwrite)
    save_mcp_config(result.config)

    print(f"Imported from {path}:")
    print(f"  added:       {', '.join(result.added) or '(none)'}")
    print(f"  overwritten: {', '.join(result.overwritten) or '(none)'}")
    if result.skipped:
        print(
            f"  skipped (already configured — pass --overwrite {','.join(result.skipped)} to replace):"
        )
        print(f"    {', '.join(result.skipped)}")
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    settings = load_settings()
    server = _get_server(settings, args.name)
    if server is None:
        print(f"Unknown MCP server {args.name!r}.")
        return 1

    manager = McpManager([], scratch_dir=ensure_scratch_dir(settings.app.scratch_dir))
    result = asyncio.run(manager.test_connection(server))
    if result.ok:
        print(f"OK — {result.tool_count} tool(s), {result.elapsed_seconds:.2f}s")
        return 0
    print(f"FAILED — {result.error}")
    return 1


# --- argparse wiring -----------------------------------------------------------


def _add_server_field_args(parser: argparse.ArgumentParser, *, defaults: bool) -> None:
    parser.add_argument(
        "--type",
        choices=["stdio", "http"],
        default="stdio" if defaults else None,
        help="Transport: 'stdio' (local subprocess, default) or 'http' (remote streamable-HTTP server)",
    )
    parser.add_argument(
        "--command", default="" if defaults else None, help="Executable to launch (stdio transport)"
    )
    parser.add_argument(
        "--arg",
        dest="args_list",
        action="append",
        default=None,
        help="One command-line argument, in order (repeatable, e.g. --arg --stdio)",
    )
    parser.add_argument(
        "--env",
        dest="env_list",
        action="append",
        default=None,
        help="KEY=VALUE environment variable (repeatable, stdio transport)",
    )
    parser.add_argument(
        "--url", default="" if defaults else None, help="Server endpoint URL (http transport)"
    )
    parser.add_argument(
        "--header",
        dest="header_list",
        action="append",
        default=None,
        help="KEY=VALUE HTTP header, e.g. Authorization=Bearer keyring:my_token (repeatable, http transport)",
    )
    parser.add_argument(
        "--groups", default="" if defaults else None, help="Comma-separated group names"
    )
    parser.add_argument(
        "--skills", default="" if defaults else None, help="Comma-separated skill names"
    )


def cmd_add_pyirena(args: argparse.Namespace) -> int:
    """``aida mcp add-pyirena`` — find pyirena-mcp and configure it in one
    step. Configuring an MCP server by hand is the hardest thing a new AIDA
    user faces, and pyIrena is the one server this audience is guaranteed to
    want; everything about wiring it up is mechanical (see
    ``aida.mcp.pyirena_setup``). Still an explicit command, never automatic:
    an MCP server is code AIDA launches on the user's machine."""
    settings = load_settings()

    if args.command:
        from aida.mcp.pyirena_setup import PyirenaMcpCandidate

        candidate = PyirenaMcpCandidate(command=args.command, source="given with --command")
    else:
        candidates = find_pyirena_mcp()
        if not candidates:
            print("Could not find pyirena-mcp on this machine.")
            print()
            print("Install pyIrena's MCP server, either alongside AIDA:")
            print('    pip install "pyirena[mcp]"')
            print("or in its own conda environment (AIDA talks to it over stdio, so they")
            print("do not have to share an interpreter) — then re-run this command, or")
            print("point it straight at the executable:")
            print("    aida mcp add-pyirena --command /path/to/envs/pyirena/bin/pyirena-mcp")
            return 1
        if len(candidates) > 1 and not args.first:
            print(f"Found {len(candidates)} pyirena-mcp installations:")
            for index, found in enumerate(candidates, start=1):
                print(f"  {index}. {found.display}")
            print()
            print("The first is used by default. Re-run with --first to accept it, or with")
            print("--command PATH to choose a different one.")
            return 1
        candidate = candidates[0]

    existing = _get_server(settings, args.name)
    if existing is not None and not args.force:
        print(
            f"An MCP server named {args.name!r} is already configured (command: {existing.command})."
        )
        print("Re-run with --force to replace it, or --name OTHER to add a second one.")
        return 1

    server = pyirena_server_config(
        candidate,
        name=args.name,
        data_root=args.data_root or None,
        group=args.group,
        skills=DEFAULT_SKILLS,
    )
    settings.mcp.servers[server.name] = server
    save_mcp_config(settings.mcp)

    version = pyirena_version(candidate)
    print(f"Configured MCP server {server.name!r}{f' (pyIrena {version})' if version else ''}.")
    print(f"  command: {' '.join([server.command, *server.args])}")
    print(f"  source:  {candidate.source}")
    print(f"  group:   {args.group or '(none)'}")
    if server.env:
        print(f"  env:     {', '.join(f'{k}={v}' for k, v in server.env.items())}")

    installed = install_bundled_skills(DEFAULT_SKILLS)
    if installed:
        print(f"  skills:  installed {', '.join(installed)} into your skills folder")

    print()
    print("Next: point a workspace at it —")
    print(f"    aida workspace edit <workspace> --mcp-group {args.group}")
    print(f"Then check it starts:  aida mcp test {server.name}")
    if not args.data_root:
        print()
        print("Tip: --data-root DIR sets PYIRENA_DATA_ROOT, restricting every file")
        print("pyirena-mcp can touch to that subtree. pyIrena recommends it whenever")
        print("the server is exposed to an AI agent; your workspace's source folder is")
        print("usually the right value.")
    return 0


def cmd_find_pyirena(_args: argparse.Namespace) -> int:
    """``aida mcp find-pyirena`` — report what would be found, change
    nothing. Separated from ``add-pyirena`` so "is it installed, and which
    one would you pick?" is answerable without writing to ``mcp.json``."""
    candidates = find_pyirena_mcp()
    if not candidates:
        print("No pyirena-mcp installation found.")
        print('Install it with:  pip install "pyirena[mcp]"')
        return 1
    print(f"Found {len(candidates)} pyirena-mcp installation(s), best first:")
    for index, candidate in enumerate(candidates, start=1):
        version = pyirena_version(candidate)
        suffix = f" — pyIrena {version}" if version else ""
        print(f"  {index}. {candidate.display}{suffix}")
    print()
    print("Configure the first one with:  aida mcp add-pyirena")
    return 0


def cmd_add_aievaluator(args: argparse.Namespace) -> int:
    """``aida mcp add-aievaluator`` — find aievaluator-mcp and configure it
    in one step, same shape as ``add-pyirena`` (see
    ``aida.mcp.aievaluator_setup``). aievaluator is USAXS/12-ID
    instrument-status checks (beam, energy, flux, tunes, fitness reports)
    over EPICS; AIDA launches its MCP server as a stdio subprocess in its
    own conda env, never importing it directly."""
    settings = load_settings()

    if args.command:
        candidate: ScriptCandidate = AievaluatorMcpCandidate(
            command=args.command, source="given with --command"
        )
    else:
        candidates = find_aievaluator_mcp()
        if not candidates:
            print("Could not find aievaluator-mcp on this machine.")
            print()
            print("Install aievaluator's MCP server, either alongside AIDA:")
            print('    pip install "aievaluator[mcp]"')
            print("or in its own conda environment (AIDA talks to it over stdio, so they")
            print("do not have to share an interpreter) — then re-run this command, or")
            print("point it straight at the executable:")
            print(
                "    aida mcp add-aievaluator --command "
                "/path/to/envs/aievaluator/bin/aievaluator-mcp"
            )
            return 1
        if len(candidates) > 1 and not args.first:
            print(f"Found {len(candidates)} aievaluator-mcp installations:")
            for index, found in enumerate(candidates, start=1):
                print(f"  {index}. {found.display}")
            print()
            print("The first is used by default. Re-run with --first to accept it, or with")
            print("--command PATH to choose a different one.")
            return 1
        candidate = candidates[0]

    existing = _get_server(settings, args.name)
    if existing is not None and not args.force:
        print(
            f"An MCP server named {args.name!r} is already configured (command: {existing.command})."
        )
        print("Re-run with --force to replace it, or --name OTHER to add a second one.")
        return 1

    ca_addr_list = resolve_ca_addr_list(args.epics_addr or None)
    server = aievaluator_server_config(
        candidate,
        name=args.name,
        ca_addr_list=ca_addr_list,
        ca_auto_addr_list=args.epics_auto_addr_list,
    )
    settings.mcp.servers[server.name] = server
    save_mcp_config(settings.mcp)

    print(f"Configured MCP server {server.name!r}.")
    print(f"  command: {' '.join([server.command, *server.args])}")
    print(f"  source:  {candidate.source}")
    print(f"  groups:  {', '.join(server.groups) or '(none)'}")
    if server.env:
        print(f"  env:     {', '.join(f'{k}={v}' for k, v in server.env.items())}")
    else:
        print("  env:     (none — set EPICS_CA_ADDR_LIST or every PV read will fail to connect)")

    skills_source = (
        Path(args.skills_dir).expanduser()
        if args.skills_dir
        else find_aievaluator_skills_dir(candidate)
    )
    if skills_source is not None:
        installed = install_skills_from(skills_source, AIEVALUATOR_SKILLS)
        if installed:
            print(f"  skills:  installed {', '.join(installed)} into your skills folder")
    else:
        print("  skills:  could not locate aievaluator's skills/ folder — copy manually, or")
        print("           re-run with --skills-dir /path/to/aievaluator/skills")

    print()
    print("Next: point a workspace at it —")
    print("    aida workspace edit <workspace> --mcp-group instrument-status")
    print(f"Then check it starts:  aida mcp test {server.name}")
    if not ca_addr_list:
        print()
        print("Tip: pass --epics-addr HOST:PORT (or export EPICS_CA_ADDR_LIST before running")
        print("this command) so aievaluator-mcp can actually reach Channel Access.")
    return 0


def cmd_find_aievaluator(_args: argparse.Namespace) -> int:
    """``aida mcp find-aievaluator`` — report what would be found, change
    nothing."""
    candidates = find_aievaluator_mcp()
    if not candidates:
        print("No aievaluator-mcp installation found.")
        print('Install it with:  pip install "aievaluator[mcp]"')
        return 1
    print(f"Found {len(candidates)} aievaluator-mcp installation(s), best first:")
    for index, candidate in enumerate(candidates, start=1):
        print(f"  {index}. {candidate.display}")
    print()
    print("Configure the first one with:  aida mcp add-aievaluator")
    return 0


def cmd_add_matilda(args: argparse.Namespace) -> int:
    """``aida mcp add-matilda`` — find matilda-mcp and configure it in one
    step, same shape as ``add-aievaluator`` (see ``aida.mcp.matilda_setup``).
    Matilda re-reduces USAXS/SAXS/WAXS data (copies only), checks the 12-ID-E
    instrument over EPICS and reads tune scans from Tiled; AIDA launches its
    MCP server as a stdio subprocess in its own conda env."""
    settings = load_settings()

    if args.command:
        candidate = ScriptCandidate(command=args.command, source="given with --command")
    else:
        candidates = find_matilda_mcp()
        if not candidates:
            print("Could not find matilda-mcp on this machine.")
            print()
            print("Install Matilda with its MCP extra, in its own conda environment or")
            print("alongside AIDA (AIDA talks to it over stdio either way):")
            print('    pip install -e "/path/to/Matilda[mcp,epics]"')
            print("then re-run this command, or point it straight at the executable:")
            print("    aida mcp add-matilda --command /path/to/envs/matilda/bin/matilda-mcp")
            return 1
        if len(candidates) > 1 and not args.first:
            print(f"Found {len(candidates)} matilda-mcp installations:")
            for index, found in enumerate(candidates, start=1):
                print(f"  {index}. {found.display}")
            print()
            print("The first is used by default. Re-run with --first to accept it, or with")
            print("--command PATH to choose a different one.")
            return 1
        candidate = candidates[0]

    existing = _get_server(settings, args.name)
    if existing is not None and not args.force:
        print(
            f"An MCP server named {args.name!r} is already configured (command: {existing.command})."
        )
        print("Re-run with --force to replace it, or --name OTHER to add a second one.")
        return 1

    ca_addr_list = resolve_ca_addr_list(args.epics_addr or None)
    groups = [g.strip() for g in args.groups.split(",") if g.strip()]
    server = matilda_server_config(
        candidate,
        name=args.name,
        ca_addr_list=ca_addr_list,
        ca_auto_addr_list=args.epics_auto_addr_list,
        data_root=args.data_root or None,
        output_root=args.output_root or None,
        groups=groups,
    )
    settings.mcp.servers[server.name] = server
    save_mcp_config(settings.mcp)

    version = matilda_version(candidate)
    print(f"Configured MCP server {server.name!r}{f' (Matilda {version})' if version else ''}.")
    print(f"  command: {' '.join([server.command, *server.args])}")
    print(f"  source:  {candidate.source}")
    print(f"  groups:  {', '.join(server.groups) or '(none)'}")
    print(f"  confirm: {', '.join(server.confirm_tools)} (AIDA asks before every call)")
    if server.env:
        print(f"  env:     {', '.join(f'{k}={v}' for k, v in server.env.items())}")

    skills_source = (
        Path(args.skills_dir).expanduser()
        if args.skills_dir
        else find_matilda_skills_dir(candidate)
    )
    if skills_source is not None:
        installed = install_skills_from(skills_source, MATILDA_SKILLS)
        if installed:
            print(f"  skills:  installed {', '.join(installed)} into your skills folder")
        else:
            print("  skills:  already in your skills folder (never overwritten)")
    else:
        print("  skills:  could not locate Matilda's skills folder (matilda/skills/ in the")
        print("           package) — update Matilda, or re-run with --skills-dir PATH")

    print()
    print("Next: point a workspace at it —")
    print(
        f"    aida workspace edit <workspace> --mcp-group {server.groups[0] if server.groups else 'none'}"
    )
    print(f"Then check it starts:  aida mcp test {server.name}")
    if not ca_addr_list:
        print()
        print("Tip: pass --epics-addr HOST:PORT (or export EPICS_CA_ADDR_LIST before running")
        print("this command) so the instrument tools can reach Channel Access.")
    if not args.data_root:
        print()
        print("Tip: --data-root DIR sets MATILDA_DATA_ROOT, which keeps every file Matilda")
        print("reads and every re-reduced copy it writes inside DIR. Use the user or")
        print("experiment folder: copies go to a sibling '<folder>_rereduced' folder.")
    return 0


def cmd_find_matilda(_args: argparse.Namespace) -> int:
    """``aida mcp find-matilda`` — report what would be found, change nothing."""
    candidates = find_matilda_mcp()
    if not candidates:
        print("No matilda-mcp installation found.")
        print('Install it with:  pip install -e "/path/to/Matilda[mcp,epics]"')
        return 1
    print(f"Found {len(candidates)} matilda-mcp installation(s), best first:")
    for index, candidate in enumerate(candidates, start=1):
        version = matilda_version(candidate)
        suffix = f" — Matilda {version}" if version else ""
        print(f"  {index}. {candidate.display}{suffix}")
    print()
    print("Configure the first one with:  aida mcp add-matilda")
    return 0


def cmd_add_bernardyn(args: argparse.Namespace) -> int:
    """``aida mcp add-bernardyn`` — find bernardyn-mcp and configure it in
    one step, same shape as ``add-pyirena`` (see
    ``aida.mcp.bernardyn_setup``). Bernardyn is the publication-figure half
    of the same workflow: five tools that turn a fit result or a data file
    into a portable plot package. AIDA launches it as a stdio subprocess in
    its own conda env, never importing it — its PySide6 pin is not AIDA's."""
    settings = load_settings()

    if args.command:
        candidate = ScriptCandidate(command=args.command, source="given with --command")
    else:
        candidates = find_bernardyn_mcp()
        if not candidates:
            print("Could not find bernardyn-mcp on this machine.")
            print()
            print("Install Bernardyn's MCP server, either alongside AIDA:")
            print('    pip install "bernardyn[mcp]"')
            print("or in its own conda environment (AIDA talks to it over stdio, so they")
            print("do not have to share an interpreter — and Bernardyn pins PySide6")
            print("differently, so a separate env is usually the better layout) — then")
            print("re-run this command, or point it straight at the executable:")
            print("    aida mcp add-bernardyn --command /path/to/envs/bernardyn/bin/bernardyn-mcp")
            return 1
        if len(candidates) > 1 and not args.first:
            print(f"Found {len(candidates)} bernardyn-mcp installations:")
            for index, found in enumerate(candidates, start=1):
                print(f"  {index}. {found.display}")
            print()
            print("The first is used by default. Re-run with --first to accept it, or with")
            print("--command PATH to choose a different one.")
            return 1
        candidate = candidates[0]

    existing = _get_server(settings, args.name)
    if existing is not None and not args.force:
        print(
            f"An MCP server named {args.name!r} is already configured (command: {existing.command})."
        )
        print("Re-run with --force to replace it, or --name OTHER to add a second one.")
        return 1

    groups = [g.strip() for g in args.groups.split(",") if g.strip()]
    server = bernardyn_server_config(
        candidate,
        name=args.name,
        data_root=args.data_root or None,
        output_root=args.output_root or None,
        groups=groups,
    )
    settings.mcp.servers[server.name] = server
    save_mcp_config(settings.mcp)

    version = bernardyn_version(candidate)
    print(f"Configured MCP server {server.name!r}{f' (Bernardyn {version})' if version else ''}.")
    print(f"  command: {' '.join([server.command, *server.args])}")
    print(f"  source:  {candidate.source}")
    print(f"  groups:  {', '.join(server.groups) or '(none)'}")
    if server.env:
        print(f"  env:     {', '.join(f'{k}={v}' for k, v in server.env.items())}")

    print()
    print("Next: point a workspace at it —")
    print(
        f"    aida workspace edit <workspace> --mcp-group {server.groups[0] if server.groups else 'none'}"
    )
    print(f"Then check it starts:  aida mcp test {server.name}")
    if not args.output_root:
        print()
        print("Tip: --output-root DIR sets BERNARDYN_OUTPUT_ROOT, where created plot")
        print("packages and preview images land. Without it they go to a temporary")
        print("bernardyn-mcp cache, which is easy to lose track of; your workspace's")
        print("target folder is usually the right value.")
    if not args.data_root:
        print()
        print("Tip: --data-root DIR sets BERNARDYN_DATA_ROOT, restricting every file")
        print("bernardyn-mcp may read to that subtree — your workspace's source folder.")
    return 0


def cmd_add_anisa(args: argparse.Namespace) -> int:
    """``aida mcp add-anisa`` — find anisa-mcp and configure it in one step,
    same shape as ``add-bernardyn`` (see ``aida.mcp.anisa_setup``). Anisa
    fits small-angle scattering from anisotropic spheroids measured along
    several directions; AIDA launches it as a stdio subprocess, never
    importing it."""
    settings = load_settings()

    if args.command:
        candidate = ScriptCandidate(command=args.command, source="given with --command")
    else:
        candidates = find_anisa_mcp()
        if not candidates:
            print("Could not find anisa-mcp on this machine.")
            print()
            print("Install Anisa's MCP server, either alongside AIDA:")
            print('    pip install "anisa[mcp]"')
            print("or in its own conda environment (AIDA talks to it over stdio, so they")
            print("do not have to share an interpreter) — then re-run this command, or")
            print("point it straight at the executable:")
            print("    aida mcp add-anisa --command /path/to/envs/anisa/bin/anisa-mcp")
            return 1
        if len(candidates) > 1 and not args.first:
            print(f"Found {len(candidates)} anisa-mcp installations:")
            for index, found in enumerate(candidates, start=1):
                print(f"  {index}. {found.display}")
            print()
            print("The first is used by default. Re-run with --first to accept it, or with")
            print("--command PATH to choose a different one.")
            return 1
        candidate = candidates[0]

    existing = _get_server(settings, args.name)
    if existing is not None and not args.force:
        print(
            f"An MCP server named {args.name!r} is already configured (command: {existing.command})."
        )
        print("Re-run with --force to replace it, or --name OTHER to add a second one.")
        return 1

    groups = [g.strip() for g in args.groups.split(",") if g.strip()]
    server = anisa_server_config(
        candidate, name=args.name, data_root=args.data_root or None, groups=groups
    )
    settings.mcp.servers[server.name] = server
    save_mcp_config(settings.mcp)

    version = anisa_version(candidate)
    print(f"Configured MCP server {server.name!r}{f' (Anisa {version})' if version else ''}.")
    print(f"  command: {' '.join([server.command, *server.args])}")
    print(f"  source:  {candidate.source}")
    print(f"  groups:  {', '.join(server.groups) or '(none)'}")
    if server.env:
        print(f"  env:     {', '.join(f'{k}={v}' for k, v in server.env.items())}")
    print()
    print("Next: point a workspace at it —")
    print(
        f"    aida workspace edit <workspace> --mcp-group {server.groups[0] if server.groups else 'none'}"
    )
    print(f"Then check it starts:  aida mcp test {server.name}")
    if not args.data_root:
        print()
        print("Tip: --data-root DIR sets ANISA_DATA_ROOT, the folder tree every file")
        print("anisa-mcp reads or writes must be in; without it that is the server's")
        print("working directory. Your workspace's source folder is usually right.")
    return 0


def cmd_find_anisa(_args: argparse.Namespace) -> int:
    """``aida mcp find-anisa`` — report what would be found, change nothing."""
    candidates = find_anisa_mcp()
    if not candidates:
        print("No anisa-mcp installation found.")
        print('Install it with:  pip install "anisa[mcp]"')
        return 1
    print(f"Found {len(candidates)} anisa-mcp installation(s), best first:")
    for index, candidate in enumerate(candidates, start=1):
        version = anisa_version(candidate)
        suffix = f" — Anisa {version}" if version else ""
        print(f"  {index}. {candidate.display}{suffix}")
    print()
    print("Configure the first one with:  aida mcp add-anisa")
    return 0


def cmd_find_bernardyn(_args: argparse.Namespace) -> int:
    """``aida mcp find-bernardyn`` — report what would be found, change
    nothing."""
    candidates = find_bernardyn_mcp()
    if not candidates:
        print("No bernardyn-mcp installation found.")
        print('Install it with:  pip install "bernardyn[mcp]"')
        return 1
    print(f"Found {len(candidates)} bernardyn-mcp installation(s), best first:")
    for index, candidate in enumerate(candidates, start=1):
        version = bernardyn_version(candidate)
        suffix = f" — Bernardyn {version}" if version else ""
        print(f"  {index}. {candidate.display}{suffix}")
    print()
    print("Configure the first one with:  aida mcp add-bernardyn")
    return 0


def cmd_add_epics_mcp(args: argparse.Namespace) -> int:
    """``aida mcp add-epics-mcp`` — find epics-mcp and configure it in one
    step. Installs only the read-only ``epics-mcp-user`` server by default;
    ``--staff`` also installs the write-capable ``epics-mcp-staff`` server.
    Read ``planning/PLAN_INSTRUMENT_INTEGRATION.md`` §4 before using
    ``--staff`` anywhere near a live instrument — its write rules are
    marked ``TODO(verify)`` against the real PVs."""
    settings = load_settings()

    if args.command:
        candidate = ScriptCandidate(command=args.command, source="given with --command")
    else:
        candidates = find_epics_mcp()
        if not candidates:
            print("Could not find epics-mcp on this machine.")
            print()
            print("Install it in its own conda environment (AIDA talks to it over stdio, so")
            print("they do not have to share an interpreter) — then re-run this command, or")
            print("point it straight at the executable:")
            print("    aida mcp add-epics-mcp --command /path/to/envs/epics-mcp/bin/epics-mcp")
            return 1
        if len(candidates) > 1 and not args.first:
            print(f"Found {len(candidates)} epics-mcp installations:")
            for index, found in enumerate(candidates, start=1):
                print(f"  {index}. {found.display}")
            print()
            print("The first is used by default. Re-run with --first to accept it, or with")
            print("--command PATH to choose a different one.")
            return 1
        candidate = candidates[0]

    names_to_add = [USER_SERVER_NAME, *([STAFF_SERVER_NAME] if args.staff else [])]
    clobbered = [name for name in names_to_add if _get_server(settings, name) is not None]
    if clobbered and not args.force:
        print(f"MCP server(s) already configured: {', '.join(clobbered)}.")
        print("Re-run with --force to replace them, or remove them first.")
        return 1

    examples_dir = (
        Path(args.examples_dir).expanduser()
        if args.examples_dir
        else find_epics_mcp_examples_dir(candidate)
    )
    if examples_dir is not None:
        install_epics_mcp_policies(examples_dir, include_staff=args.staff)
    else:
        print("Could not locate epics-mcp's examples/ folder to install policy files —")
        print("copy them manually (see epics-mcp's README), or re-run with")
        print("--examples-dir /path/to/epics-mcp/examples.")
        print()

    ca_addr_list = resolve_ca_addr_list(args.epics_addr or None)
    configs = epics_mcp_server_configs(
        candidate,
        ca_addr_list=ca_addr_list,
        ca_auto_addr_list=args.epics_auto_addr_list,
        include_staff=args.staff,
    )
    for server in configs.values():
        settings.mcp.servers[server.name] = server
    save_mcp_config(settings.mcp)

    for server in configs.values():
        print(f"Configured MCP server {server.name!r}.")
        print(f"  command: {' '.join([server.command, *server.args])}")
        print(f"  groups:  {', '.join(server.groups) or '(none)'}")
        if server.confirm_tools:
            print(f"  confirm: {', '.join(server.confirm_tools)}")

    print()
    print("Next: point a workspace at it —")
    print("    aida workspace edit <workspace> --mcp-group instrument-status")
    print(f"Then check it starts:  aida mcp test {USER_SERVER_NAME}")
    if not ca_addr_list:
        print()
        print("Tip: pass --epics-addr HOST:PORT (or export EPICS_CA_ADDR_LIST before running")
        print("this command) so epics-mcp can actually reach Channel Access.")
    if not args.staff:
        print()
        print("Read-only only. Add --staff once the write rules in usaxs-staff.yaml are")
        print("verified against the live instrument (see PLAN_INSTRUMENT_INTEGRATION.md §4).")
    return 0


def cmd_find_epics_mcp(_args: argparse.Namespace) -> int:
    """``aida mcp find-epics-mcp`` — report what would be found, change
    nothing."""
    candidates = find_epics_mcp()
    if not candidates:
        print("No epics-mcp installation found.")
        return 1
    print(f"Found {len(candidates)} epics-mcp installation(s), best first:")
    for index, candidate in enumerate(candidates, start=1):
        print(f"  {index}. {candidate.display}")
    print()
    print("Configure the first one with:  aida mcp add-epics-mcp")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aida mcp")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    server = sub.add_parser("server", help="Manage MCP server configs and per-tool permissions")
    server_sub = server.add_subparsers(dest="server_subcommand", required=True)

    server_sub.add_parser("list", help="List configured MCP servers")

    show = server_sub.add_parser("show", help="Show one server's full configuration")
    show.add_argument("name")

    add = server_sub.add_parser("add", help="Add a new MCP server")
    add.add_argument("name")
    _add_server_field_args(add, defaults=True)

    edit = server_sub.add_parser(
        "edit", help="Update fields of an existing server (unset flags are left as-is)"
    )
    edit.add_argument("name")
    _add_server_field_args(edit, defaults=False)

    server_rename = server_sub.add_parser(
        "rename", help="Rename a server and the pre-approved tools that name it"
    )
    server_rename.add_argument("old")
    server_rename.add_argument("new")
    remove = server_sub.add_parser("remove", help="Remove a server")
    remove.add_argument("name")
    remove.add_argument("--yes", action="store_true", help="Skip the confirmation prompt")

    for sub_name, handler_desc in [
        ("disable-tool", "the model never sees this tool's schema"),
        ("enable-tool", "undo disable-tool"),
        (
            "confirm-tool",
            "require approval before every call to this tool, even in a relaxed workspace",
        ),
        ("unconfirm-tool", "undo confirm-tool"),
    ]:
        p = server_sub.add_parser(sub_name, help=handler_desc)
        p.add_argument("name", help="Server name")
        p.add_argument("tool", help="Tool name (unnamespaced — as the server itself calls it)")

    group = sub.add_parser(
        "group", help="Manage MCP server groups (derived from each server's own groups: list)"
    )
    group_sub = group.add_subparsers(dest="group_subcommand", required=True)
    group_sub.add_parser("list", help="List every group and its member servers")
    group_add = group_sub.add_parser(
        "add", help="Create (or add members to) a group — a group with zero members can't exist"
    )
    group_add.add_argument("name")
    group_add.add_argument(
        "--servers", required=True, help="Comma-separated names of existing servers to add"
    )
    rename = group_sub.add_parser(
        "rename", help="Rename a group on every server, workspace and workflow that uses it"
    )
    rename.add_argument("old")
    rename.add_argument("new")
    delete = group_sub.add_parser(
        "delete", help="Remove a group from every server that references it"
    )
    delete.add_argument("name")

    import_parser = sub.add_parser(
        "import",
        help="Import servers from a standard mcp.json-shaped file (merge without clobbering)",
    )
    import_parser.add_argument("path", help="Path to a mcp.json (or Claude Desktop config) file")
    import_parser.add_argument(
        "--overwrite",
        default="",
        help="Comma-separated server names to replace on conflict (default: skip conflicts)",
    )

    test = sub.add_parser(
        "test", help="Test-connect to one configured server: initialize + list tools, report timing"
    )
    test.add_argument("name")

    sub.add_parser(
        "find-pyirena", help="Report where pyirena-mcp is installed, without changing anything"
    )

    add_pyirena = sub.add_parser(
        "add-pyirena", help="Find pyIrena's MCP server and configure it in one step"
    )
    add_pyirena.add_argument(
        "--command", default="", help="Path to pyirena-mcp, skipping auto-detection"
    )
    add_pyirena.add_argument(
        "--data-root",
        default="",
        help="Sets PYIRENA_DATA_ROOT — restricts every file pyirena-mcp may touch to this subtree (recommended)",
    )
    add_pyirena.add_argument("--name", default=DEFAULT_SERVER_NAME, help="Server name in mcp.json")
    add_pyirena.add_argument("--group", default=DEFAULT_GROUP, help="MCP group to put it in")
    add_pyirena.add_argument(
        "--first",
        action="store_true",
        help="Accept the first candidate without asking when several are found",
    )
    add_pyirena.add_argument(
        "--force", action="store_true", help="Replace an existing server config with the same name"
    )

    sub.add_parser(
        "find-aievaluator",
        help="Report where aievaluator-mcp is installed, without changing anything",
    )

    add_aievaluator = sub.add_parser(
        "add-aievaluator", help="Find aievaluator's MCP server and configure it in one step"
    )
    add_aievaluator.add_argument(
        "--command", default="", help="Path to aievaluator-mcp, skipping auto-detection"
    )
    add_aievaluator.add_argument(
        "--epics-addr",
        default="",
        help="Sets EPICS_CA_ADDR_LIST. Falls back to $EPICS_CA_ADDR_LIST if unset",
    )
    add_aievaluator.add_argument(
        "--epics-auto-addr-list", default="NO", help="Sets EPICS_CA_AUTO_ADDR_LIST (default: NO)"
    )
    add_aievaluator.add_argument(
        "--name", default=AIEVALUATOR_DEFAULT_NAME, help="Server name in mcp.json"
    )
    add_aievaluator.add_argument(
        "--skills-dir",
        default="",
        help="Path to aievaluator's skills/ folder, skipping auto-detection",
    )
    add_aievaluator.add_argument(
        "--first",
        action="store_true",
        help="Accept the first candidate without asking when several are found",
    )
    add_aievaluator.add_argument(
        "--force", action="store_true", help="Replace an existing server config with the same name"
    )

    sub.add_parser(
        "find-matilda",
        help="Report where matilda-mcp is installed, without changing anything",
    )

    add_matilda = sub.add_parser(
        "add-matilda", help="Find Matilda's MCP server and configure it in one step"
    )
    add_matilda.add_argument(
        "--command", default="", help="Path to matilda-mcp, skipping auto-detection"
    )
    add_matilda.add_argument(
        "--epics-addr",
        default="",
        help="Sets EPICS_CA_ADDR_LIST. Falls back to $EPICS_CA_ADDR_LIST if unset",
    )
    add_matilda.add_argument(
        "--epics-auto-addr-list", default="NO", help="Sets EPICS_CA_AUTO_ADDR_LIST (default: NO)"
    )
    add_matilda.add_argument(
        "--data-root",
        default="",
        help="Sets MATILDA_DATA_ROOT — reads and re-reduced copies stay inside it (recommended)",
    )
    add_matilda.add_argument(
        "--output-root",
        default="",
        help="Sets MATILDA_OUTPUT_ROOT — re-reduced copies go here instead of next to the data",
    )
    add_matilda.add_argument(
        "--groups",
        default=",".join(MATILDA_GROUPS),
        help=f"Comma-separated MCP groups (default: {','.join(MATILDA_GROUPS)})",
    )
    add_matilda.add_argument("--name", default=MATILDA_DEFAULT_NAME, help="Server name in mcp.json")
    add_matilda.add_argument(
        "--skills-dir",
        default="",
        help="Path to Matilda's skills folder, skipping auto-detection",
    )
    add_matilda.add_argument(
        "--first",
        action="store_true",
        help="Accept the first candidate without asking when several are found",
    )
    add_matilda.add_argument(
        "--force", action="store_true", help="Replace an existing server config with the same name"
    )

    sub.add_parser(
        "find-bernardyn",
        help="Report where bernardyn-mcp is installed, without changing anything",
    )

    add_bernardyn = sub.add_parser(
        "add-bernardyn", help="Find Bernardyn's MCP server and configure it in one step"
    )
    add_bernardyn.add_argument(
        "--command", default="", help="Path to bernardyn-mcp, skipping auto-detection"
    )
    add_bernardyn.add_argument(
        "--data-root",
        default="",
        help="Sets BERNARDYN_DATA_ROOT — restricts every file bernardyn-mcp may read to this subtree",
    )
    add_bernardyn.add_argument(
        "--output-root",
        default="",
        help="Sets BERNARDYN_OUTPUT_ROOT — where plot packages and previews are written (default: a temp cache)",
    )
    add_bernardyn.add_argument(
        "--name", default=BERNARDYN_DEFAULT_NAME, help="Server name in mcp.json"
    )
    add_bernardyn.add_argument(
        "--groups",
        default=",".join(BERNARDYN_GROUPS),
        help="Comma-separated MCP groups to put it in",
    )
    add_bernardyn.add_argument(
        "--first",
        action="store_true",
        help="Accept the first candidate without asking when several are found",
    )
    add_bernardyn.add_argument(
        "--force", action="store_true", help="Replace an existing server config with the same name"
    )

    sub.add_parser(
        "find-anisa", help="Report where anisa-mcp is installed, without changing anything"
    )
    add_anisa = sub.add_parser(
        "add-anisa", help="Find Anisa's MCP server and configure it in one step"
    )
    add_anisa.add_argument(
        "--command", default="", help="Path to anisa-mcp, skipping auto-detection"
    )
    add_anisa.add_argument(
        "--data-root",
        default="",
        help="Sets ANISA_DATA_ROOT — the folder tree every file anisa-mcp reads or writes is in",
    )
    add_anisa.add_argument("--name", default=ANISA_DEFAULT_NAME, help="Server name in mcp.json")
    add_anisa.add_argument(
        "--groups",
        default=",".join(ANISA_GROUPS),
        help="Comma-separated MCP groups to put it in",
    )
    add_anisa.add_argument(
        "--first",
        action="store_true",
        help="Accept the first candidate without asking when several are found",
    )
    add_anisa.add_argument(
        "--force", action="store_true", help="Replace an existing server config with the same name"
    )

    sub.add_parser(
        "find-epics-mcp", help="Report where epics-mcp is installed, without changing anything"
    )

    add_epics_mcp = sub.add_parser(
        "add-epics-mcp", help="Find epics-mcp and configure it in one step (read-only by default)"
    )
    add_epics_mcp.add_argument(
        "--command", default="", help="Path to epics-mcp, skipping auto-detection"
    )
    add_epics_mcp.add_argument(
        "--epics-addr",
        default="",
        help="Sets EPICS_CA_ADDR_LIST. Falls back to $EPICS_CA_ADDR_LIST if unset",
    )
    add_epics_mcp.add_argument(
        "--epics-auto-addr-list", default="NO", help="Sets EPICS_CA_AUTO_ADDR_LIST (default: NO)"
    )
    add_epics_mcp.add_argument(
        "--staff",
        action="store_true",
        help="Also configure the write-capable epics-mcp-staff server (default: read-only only)",
    )
    add_epics_mcp.add_argument(
        "--examples-dir",
        default="",
        help="Path to epics-mcp's examples/ folder (policy YAML + PV catalog), skipping auto-detection",
    )
    add_epics_mcp.add_argument(
        "--first",
        action="store_true",
        help="Accept the first candidate without asking when several are found",
    )
    add_epics_mcp.add_argument(
        "--force",
        action="store_true",
        help="Replace existing server config(s) with the same name(s)",
    )

    return parser


_SERVER_HANDLERS = {
    "list": cmd_server_list,
    "show": cmd_server_show,
    "add": cmd_server_add,
    "edit": cmd_server_edit,
    "remove": cmd_server_remove,
    "rename": cmd_server_rename,
    "disable-tool": cmd_server_disable_tool,
    "enable-tool": cmd_server_enable_tool,
    "confirm-tool": cmd_server_confirm_tool,
    "unconfirm-tool": cmd_server_unconfirm_tool,
}

_GROUP_HANDLERS = {
    "list": cmd_group_list,
    "add": cmd_group_add,
    "rename": cmd_group_rename,
    "delete": cmd_group_delete,
}


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv or [])

    if args.subcommand == "server":
        return _SERVER_HANDLERS[args.server_subcommand](args)
    if args.subcommand == "group":
        return _GROUP_HANDLERS[args.group_subcommand](args)
    if args.subcommand == "import":
        return cmd_import(args)
    if args.subcommand == "add-pyirena":
        return cmd_add_pyirena(args)
    if args.subcommand == "find-pyirena":
        return cmd_find_pyirena(args)
    if args.subcommand == "add-aievaluator":
        return cmd_add_aievaluator(args)
    if args.subcommand == "find-aievaluator":
        return cmd_find_aievaluator(args)
    if args.subcommand == "add-matilda":
        return cmd_add_matilda(args)
    if args.subcommand == "find-matilda":
        return cmd_find_matilda(args)
    if args.subcommand == "add-anisa":
        return cmd_add_anisa(args)
    if args.subcommand == "find-anisa":
        return cmd_find_anisa(args)
    if args.subcommand == "add-bernardyn":
        return cmd_add_bernardyn(args)
    if args.subcommand == "find-bernardyn":
        return cmd_find_bernardyn(args)
    if args.subcommand == "add-epics-mcp":
        return cmd_add_epics_mcp(args)
    if args.subcommand == "find-epics-mcp":
        return cmd_find_epics_mcp(args)
    return cmd_test(args)
