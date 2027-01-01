"""Stop ends a running script or command (``AgentLoop.INTERRUPTIBLE_TOOLS``)
instead of waiting for it to finish or time out."""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path

import pytest

from aida.core.agent import (
    CANCELLED_TOOL_RESULT,
    DETACHED_TOOL_RESULT,
    INTERRUPTIBLE_TOOLS,
    STOPPED_TOOL_RESULT,
    AgentLoop,
    stop_policy_of,
)
from aida.core.events import AgentError, ToolCallFinished, ToolCallStarted
from aida.core.tools import STOP_DETACH, STOP_END, STOP_WAIT, NativeTool, ToolResult
from aida.providers.base import CompletionSettings, Message, ToolSchema
from aida.providers.mock import MockProvider, MockToolCall, MockTurn


def _tool(name: str, func) -> NativeTool:
    return NativeTool(
        schema=ToolSchema(name=name, description="", parameters={"type": "object"}), func=func
    )


def _loop(tools: dict[str, NativeTool], calls: list[str]) -> AgentLoop:
    provider = MockProvider(
        [MockTurn(tool_calls=[MockToolCall(name=n, id=f"call_{i}") for i, n in enumerate(calls)])]
    )
    return AgentLoop(provider, CompletionSettings(model="mock-model"), tools=tools)


async def _run(loop: AgentLoop, messages: list[Message]) -> list:
    return [event async for event in loop.run(messages)]


def test_scripts_and_commands_are_the_interruptible_tools():
    assert frozenset({"run_python_script", "run_command"}) == INTERRUPTIBLE_TOOLS


@pytest.mark.asyncio
async def test_stop_ends_a_running_script_at_once():
    """Stop is pressed on the Qt thread while the script runs: the tool is
    ended within moments, not at its timeout, and the history stays valid."""
    saw_cancel = asyncio.Event()

    async def long_script(_args):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            saw_cancel.set()
            raise
        return ToolResult(content="finished")

    loop = _loop(
        {"run_python_script": _tool("run_python_script", long_script)},
        ["run_python_script", "run_python_script"],
    )
    messages = [Message(role="user", content="run it")]
    threading.Timer(0.2, loop.cancel).start()  # from another thread, as the GUI does

    started = time.monotonic()
    events = await _run(loop, messages)

    assert time.monotonic() - started < 5
    assert saw_cancel.is_set()
    finished = [e for e in events if isinstance(e, ToolCallFinished)]
    assert [(e.call_id, e.result) for e in finished] == [
        ("call_0", STOPPED_TOOL_RESULT),
        ("call_1", CANCELLED_TOOL_RESULT),
    ]
    assert all(e.is_error for e in finished)
    tool_messages = [m for m in messages if m.role == "tool"]
    assert [m.tool_call_id for m in tool_messages] == ["call_0", "call_1"]
    assert isinstance(events[-1], AgentError) and events[-1].message == "cancelled"


@pytest.mark.asyncio
async def test_other_tools_are_still_waited_for():
    """An MCP call or a file write is not cut off mid-run."""

    async def slow_write(_args):
        await asyncio.sleep(0.4)
        return ToolResult(content="written")

    loop = _loop({"write_file": _tool("write_file", slow_write)}, ["write_file"])
    messages = [Message(role="user", content="write it")]
    threading.Timer(0.1, loop.cancel).start()

    events = await _run(loop, messages)
    finished = [e for e in events if isinstance(e, ToolCallFinished)]
    assert [e.result for e in finished] == ["written"]
    assert isinstance(events[-1], AgentError) and events[-1].message == "cancelled"


@pytest.mark.asyncio
async def test_a_stop_just_before_the_script_starts_still_ends_it():
    """Stop lands after the pre-call check but before the task exists; the
    task is ended as soon as it is created."""
    ran_to_end = []

    async def script(_args):
        await asyncio.sleep(5)
        ran_to_end.append(True)
        return ToolResult(content="finished")

    loop = _loop({}, [])
    loop._cancelled = True
    started = time.monotonic()
    result = await loop._run_stoppable(
        "run_command", "c1", _tool("run_command", script), {"command": "x"}, STOP_END
    )
    assert result.content == STOPPED_TOOL_RESULT and result.is_error
    assert time.monotonic() - started < 2
    assert ran_to_end == []
    assert loop._stoppable_call is None


@pytest.mark.asyncio
async def test_quitting_during_a_script_still_cancels_the_turn():
    """Cancelling the turn itself (quitting AIDA) is not turned into a
    "stopped by the user" result; it propagates."""
    running = asyncio.Event()

    async def script(_args):
        running.set()
        await asyncio.sleep(30)
        return ToolResult(content="finished")

    loop = _loop({"run_command": _tool("run_command", script)}, ["run_command"])
    task = asyncio.ensure_future(_run(loop, [Message(role="user", content="go")]))
    await asyncio.wait_for(running.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def _pid_alive(pid: int) -> bool:
    import os

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@pytest.mark.asyncio
@pytest.mark.skipif(sys.platform == "win32", reason="checks POSIX process ids")
async def test_stop_ends_the_script_process(tmp_path: Path):
    """End to end through the runner: the script's process is gone."""
    from aida.coding.runner import run_subprocess

    pid_file = tmp_path / "pid.txt"
    script = (
        f"import os, time\nopen({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep(60)\n"
    )

    async def run_script(_args):
        result = await run_subprocess([sys.executable, "-c", script], cwd=tmp_path, timeout=60)
        return ToolResult(content=result.stdout)

    loop = _loop(
        {"run_python_script": _tool("run_python_script", run_script)}, ["run_python_script"]
    )

    def stop_once_started() -> None:
        deadline = time.monotonic() + 15
        while not (pid_file.exists() and pid_file.read_text().strip()):
            if time.monotonic() > deadline:
                return
            time.sleep(0.05)
        loop.cancel()

    threading.Thread(target=stop_once_started, daemon=True).start()
    started = time.monotonic()
    events = await _run(loop, [Message(role="user", content="run it")])
    assert time.monotonic() - started < 20
    assert any(isinstance(e, ToolCallStarted) for e in events)
    finished = [e for e in events if isinstance(e, ToolCallFinished)]
    assert [e.result for e in finished] == [STOPPED_TOOL_RESULT]

    pid = int(pid_file.read_text())
    deadline = time.monotonic() + 5
    while _pid_alive(pid) and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
    assert not _pid_alive(pid)


# --- MCP calls: detached on Stop, unless they are actions ------------------------


def _policy_tool(name: str, func, policy: str) -> NativeTool:
    return NativeTool(
        schema=ToolSchema(name=name, description="", parameters={"type": "object"}),
        func=func,
        stop_policy=policy,
    )


@pytest.mark.asyncio
async def test_stop_detaches_a_running_mcp_call_and_its_outcome_arrives_later():
    """The turn ends at once; the call goes on in the background, and its
    result reaches the hook when it finishes."""
    release = asyncio.Event()

    async def slow_search(_args):
        await release.wait()
        return ToolResult(content="12 papers")

    tool = _policy_tool("papers__search", slow_search, STOP_DETACH)
    loop = _loop({"papers__search": tool}, ["papers__search"])
    detached: list[tuple[str, str, asyncio.Future]] = []
    loop.on_detached = lambda name, call_id, task: detached.append((name, call_id, task))
    threading.Timer(0.2, loop.cancel).start()

    started = time.monotonic()
    events = await _run(loop, [Message(role="user", content="search")])
    assert time.monotonic() - started < 5
    finished = [e for e in events if isinstance(e, ToolCallFinished)]
    assert [(e.call_id, e.result) for e in finished] == [("call_0", DETACHED_TOOL_RESULT)]
    assert isinstance(events[-1], AgentError) and events[-1].message == "cancelled"

    assert [(n, c) for n, c, _t in detached] == [("papers__search", "call_0")]
    task = detached[0][2]
    assert not task.done()  # still running after the turn ended
    release.set()
    result = await asyncio.wait_for(task, timeout=5)
    assert result.content == "12 papers"


@pytest.mark.asyncio
async def test_an_mcp_action_is_still_waited_for():
    async def move_motor(_args):
        await asyncio.sleep(0.4)
        return ToolResult(content="moved to 40")

    tool = _policy_tool("epics__put", move_motor, STOP_WAIT)
    loop = _loop({"epics__put": tool}, ["epics__put"])
    threading.Timer(0.1, loop.cancel).start()
    events = await _run(loop, [Message(role="user", content="move")])
    finished = [e for e in events if isinstance(e, ToolCallFinished)]
    assert [e.result for e in finished] == ["moved to 40"]


@pytest.mark.asyncio
async def test_a_detached_call_without_a_hook_is_only_logged(caplog):
    import logging

    caplog.set_level(logging.INFO, logger="aida.agent")
    release = asyncio.Event()

    async def slow(_args):
        await release.wait()
        raise RuntimeError("server error")

    loop = _loop({"s__t": _policy_tool("s__t", slow, STOP_DETACH)}, ["s__t"])
    threading.Timer(0.1, loop.cancel).start()
    await _run(loop, [Message(role="user", content="go")])
    release.set()
    await asyncio.sleep(0.05)
    assert "detached tool s__t failed: server error" in caplog.text


@pytest.mark.asyncio
async def test_quitting_during_a_detachable_call_cancels_it():
    running = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow(_args):
        running.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return ToolResult(content="x")

    loop = _loop({"s__t": _policy_tool("s__t", slow, STOP_DETACH)}, ["s__t"])
    task = asyncio.ensure_future(_run(loop, [Message(role="user", content="go")]))
    await asyncio.wait_for(running.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.wait_for(cancelled.wait(), timeout=5)


def test_stop_policy_comes_from_the_tool_or_its_name():
    async def noop(_args):
        return ToolResult(content="")

    assert stop_policy_of("x__y", _policy_tool("x__y", noop, STOP_DETACH)) == STOP_DETACH
    assert stop_policy_of("run_command", _tool("run_command", noop)) == STOP_END
    assert stop_policy_of("write_file", _tool("write_file", noop)) == STOP_WAIT
    assert stop_policy_of("missing", None) == STOP_WAIT
