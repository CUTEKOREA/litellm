import asyncio
import os
import signal
import sys
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Final

import pytest
import uvloop

from litellm.proxy.agent_discovery.processes import controls_available
from tests.integration.management._discovery_child import child


async def test_hidden_memory_counters_end_the_scan() -> None:
    from litellm.proxy.agent_discovery import processes
    from litellm.proxy.agent_discovery.processes import terminate, watch_memory

    process: Final = await child("time.sleep(60)")
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(processes, "Path", lambda _: Path("/proc/hidden/statm"))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]  # setattr is untyped
            assert await asyncio.wait_for(watch_memory(process), 3) == "internal"
    finally:
        await terminate(process)


async def test_startup_requires_a_python_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "executable", None)
    assert not await controls_available()


async def test_startup_rejects_unavailable_child_controls(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from litellm.proxy.agent_discovery import processes

    (tmp_path / "child.py").write_text("raise SystemExit(1)")
    monkeypatch.setattr(processes, "__file__", str(tmp_path / "processes.py"))
    assert not await controls_available()


@pytest.mark.parametrize("new_loop", [asyncio.new_event_loop, uvloop.new_event_loop], ids=["asyncio", "uvloop"])
def test_reaped_child_is_not_signalled(new_loop: Callable[[], asyncio.AbstractEventLoop]) -> None:
    from litellm.proxy.agent_discovery.processes import terminate

    async def stop_a_reaped_child() -> list[str]:
        process: Final = await child("time.sleep(60)")
        os.kill(process.pid, signal.SIGKILL)
        # Taken as the proxy's collector does, before the loop has seen the exit.
        with suppress(ChildProcessError):
            os.waitpid(process.pid, 0)
        sent: Final[list[str]] = []
        with pytest.MonkeyPatch.context() as patch:
            # Both loops signal through these, and uvloop's own kill(2) is out of Python's reach.
            patch.setattr(process, "terminate", lambda: sent.append("SIGTERM"))
            patch.setattr(process, "kill", lambda: sent.append("SIGKILL"))
            await asyncio.wait_for(terminate(process), 5)
        return sent

    loop: Final = new_loop()
    try:
        assert loop.run_until_complete(stop_a_reaped_child()) == []
    finally:
        loop.close()
