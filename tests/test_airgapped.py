"""
Section 5.1 — The Air-Gapped Proof Test.

Enforces HF_HUB_OFFLINE=1 / TRANSFORMERS_OFFLINE=1 and monkeypatches Python's
socket layer so any connection attempt to a non-loopback address raises an
AirGapNetworkViolationError immediately—proving that Tier-A Cognitive MCP boot,
Tier-B contract mounting, local MLX inference, and multi-worker operational tool
execution run 100% air-gapped with zero outbound network calls.
"""

from __future__ import annotations

import asyncio
import os
import socket
from typing import Any

import pytest

from supervisor.kernel import LocalMLXClient, SupervisorKernel
from tests.conftest import SCENARIO_1_PROMPT

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class AirGapNetworkViolationError(RuntimeError):
    """Raised whenever code attempts a non-loopback network connection."""


def _is_allowed_loopback_address(address: Any) -> bool:
    # Allow UNIX domain sockets (str / bytes) used internally by asyncio / stdio pipes
    if isinstance(address, (str, bytes)):
        return True
    if isinstance(address, tuple) and len(address) >= 1:
        host = str(address[0]).strip().lower()
        return host in LOOPBACK_HOSTS
    return False


@pytest.fixture()
def enforce_airgapped_sockets(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """
    Monkeypatch `socket.socket.connect`, `socket.socket.connect_ex`, and
    `socket.create_connection` to fail deterministically on any non-loopback IP/host.
    Returns the list of permitted loopback connections observed during the test.
    """
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    monkeypatch.setenv("HF_DATASETS_OFFLINE", "1")

    observed_connections: list[Any] = []
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_create_connection = socket.create_connection

    def guarded_connect(self: socket.socket, address: Any) -> Any:
        if self.family in (socket.AF_INET, socket.AF_INET6) and not _is_allowed_loopback_address(address):
            raise AirGapNetworkViolationError(f"Blocked non-loopback socket.connect({address!r})")
        observed_connections.append(address)
        return real_connect(self, address)

    def guarded_connect_ex(self: socket.socket, address: Any) -> Any:
        if self.family in (socket.AF_INET, socket.AF_INET6) and not _is_allowed_loopback_address(address):
            raise AirGapNetworkViolationError(f"Blocked non-loopback socket.connect_ex({address!r})")
        observed_connections.append(address)
        return real_connect_ex(self, address)

    def guarded_create_connection(address: tuple[str, int], *args: Any, **kwargs: Any) -> socket.socket:
        if not _is_allowed_loopback_address(address):
            raise AirGapNetworkViolationError(f"Blocked non-loopback socket.create_connection({address!r})")
        observed_connections.append(address)
        return real_create_connection(address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "create_connection", guarded_create_connection)
    return observed_connections


def test_airgap_guard_blocks_external_ips_and_client_rejects_remote_urls(
    enforce_airgapped_sockets: list[Any],
) -> None:
    """Self-test proving the socket guard and LocalMLXClient reject non-loopback targets."""
    assert os.environ.get("HF_HUB_OFFLINE") == "1"
    assert os.environ.get("TRANSFORMERS_OFFLINE") == "1"

    with pytest.raises(AirGapNetworkViolationError):
        socket.create_connection(("1.1.1.1", 443), timeout=1)

    with pytest.raises(AirGapNetworkViolationError):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.connect(("8.8.8.8", 53))
        finally:
            s.close()

    with pytest.raises(ValueError, match="Air-gap violation"):
        LocalMLXClient(base_url="https://api.openai.com/v1")


def test_full_microkernel_boot_mcp_ingestion_and_workers_airgapped(
    enforce_airgapped_sockets: list[Any],
) -> None:
    """
    Prove that full Supervisor boot, Tier-A/Tier-B Cognitive MCP ingestion,
    local MLX inference, and BoxOffice + Finance + FOH_Retail worker execution
    complete with zero outbound network connections.
    """
    kernel = SupervisorKernel(mode="microkernel")
    boot_info = asyncio.run(kernel.boot(warm_kv_cache=True))

    assert len(boot_info["mounted_tier_a_uris"]) == 5
    assert boot_info["kv_cache_warmed"] is True

    trace = asyncio.run(kernel.handle_chat([{"role": "user", "content": SCENARIO_1_PROMPT}]))

    # Verify Tier-B contract mounted & multi-department workers all ran cleanly offline
    assert trace.mounted_tier_b_uris == ["contract://productions/the-snow-queen/deal-memo"]
    departments_invoked = {r.department for r in trace.worker_results if r.status == "OK"}
    assert departments_invoked == {"BoxOffice", "Finance", "FOH_Retail"}

    # Confirm all observed network connections were strictly loopback
    inet_addrs = [a for a in enforce_airgapped_sockets if isinstance(a, tuple)]
    assert len(inet_addrs) > 0, "Expected local loopback calls to mlx_lm.server"
    for addr in inet_addrs:
        assert str(addr[0]).lower() in LOOPBACK_HOSTS, f"Unexpected non-loopback connection: {addr}"
