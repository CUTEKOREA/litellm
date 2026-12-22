"""The controls on a child process, on the real kernel."""

import asyncio
import sys
from pathlib import Path
from typing import Final

import pytest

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
