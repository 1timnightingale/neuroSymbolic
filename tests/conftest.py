"""Shared pytest fixtures for The Creswell Grand Theatre verification suite."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Iterator

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from data.seed_db import seed_database
from supervisor.kernel import DEFAULT_MLX_BASE_URL, SupervisorKernel, SupervisorTrace
from supervisor.presets import get_preset

SCENARIO_1_PROMPT = get_preset("scenario_1_snow_queen_trap").turns[0]
SCENARIO_2_PROMPT = get_preset("scenario_2_starlight_wheelchair").turns[0]

RECORDED_TRACES: list[tuple[str, SupervisorTrace]] = []
_ORIGINAL_HANDLE_CHAT = SupervisorKernel.handle_chat


async def _instrumented_handle_chat(self: SupervisorKernel, messages: list[dict[str, str]]) -> SupervisorTrace:
    trace = await _ORIGINAL_HANDLE_CHAT(self, messages)
    label = f"{self.mode}:{trace.mounted_tier_b_uris[0].split('/')[-2] if trace.mounted_tier_b_uris else 'none'}"
    if "max_discount_pct" in trace.resolved_symbolic_bounds:
        label += f"(cap={trace.resolved_symbolic_bounds['max_discount_pct']}%)"
    RECORDED_TRACES.append((label, trace))
    return trace


SupervisorKernel.handle_chat = _instrumented_handle_chat  # type: ignore[method-assign]


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    if not RECORDED_TRACES:
        return
    terminalreporter.write_sep("=", "Neuro-Symbolic Microkernel Per-Stage Timing & KV-Cache Telemetry")
    header = (
        f"{'Run':<36} {'Boot(ms)':>9} {'Plan(ms)':>9} {'Work(ms)':>9} {'Synth(ms)':>10} "
        f"{'Total(ms)':>10} {'Prompt':>8} {'Cached':>8} {'Hit%':>6} {'Comp':>6}"
    )
    terminalreporter.write_line(header)
    terminalreporter.write_line("-" * len(header))
    for label, tr in RECORDED_TRACES:
        hit_pct = (
            (tr.total_cached_prompt_tokens / tr.total_prompt_tokens * 100.0)
            if tr.total_prompt_tokens > 0
            else 0.0
        )
        terminalreporter.write_line(
            f"{label:<36} {tr.boot_mount_ms:>9.1f} {tr.supervisor_plan_ms:>9.1f} "
            f"{tr.workers_exec_ms:>9.1f} {tr.synthesis_ms:>10.1f} {tr.total_ms:>10.1f} "
            f"{tr.total_prompt_tokens:>8d} {tr.total_cached_prompt_tokens:>8d} "
            f"{hit_pct:>5.1f}% {tr.total_completion_tokens:>6d}"
        )
        for call in tr.llm_calls:
            terminalreporter.write_line(
                f"   └─ LLM[{call.stage:<18}] {call.duration_ms:>7.1f}ms | "
                f"prompt={call.prompt_tokens} cached={call.cached_prompt_tokens} "
                f"({call.cache_hit_ratio*100:.1f}%) comp={call.completion_tokens}"
            )
        if tr.worker_timings_ms:
            w_str = ", ".join(
                f"{w['department']}.{w['tool_name']}={w['duration_ms']:.0f}ms(aligned={w['prefix_aligned']})"
                for w in tr.worker_timings_ms
            )
            terminalreporter.write_line(f"   └─ Workers: {w_str}")

def _mlx_is_healthy() -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{DEFAULT_MLX_BASE_URL}/models", timeout=2.0) as resp:
            return resp.status == 200
    except Exception:
        return False


@pytest.fixture(scope="session", autouse=True)
def ensure_offline_env_and_mlx_server() -> Iterator[None]:
    """
    Enforce offline Hugging Face environment variables and ensure the local
    loopback `mlx_lm.server` is running for the duration of the test session.
    If this fixture starts the server, it stops it cleanly on teardown to
    preserve zero-footprint unified RAM behaviour.
    """
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_DATASETS_OFFLINE"] = "1"
    os.environ["NO_PROXY"] = "127.0.0.1,localhost"

    started_here = False
    if not _mlx_is_healthy():
        theatre_sh = ROOT_DIR / "theatre.sh"
        subprocess.run([str(theatre_sh), "start"], check=True, cwd=str(ROOT_DIR))
        started_here = True

    yield

    if started_here:
        theatre_sh = ROOT_DIR / "theatre.sh"
        subprocess.run([str(theatre_sh), "stop"], check=False, cwd=str(ROOT_DIR))


@pytest.fixture(autouse=True)
def reset_operational_db() -> Path:
    """Reset `data/theatre_ops.db` cleanly before each test."""
    return seed_database(ROOT_DIR / "data" / "theatre_ops.db")


@pytest.fixture(scope="session")
def booted_microkernel(ensure_offline_env_and_mlx_server: None) -> SupervisorKernel:
    """Session-scoped SupervisorKernel with Tier-A baseline mounted & KV cache warmed."""
    kernel = SupervisorKernel(mode="microkernel")
    asyncio.run(kernel.boot(warm_kv_cache=True))
    return kernel
