#!/usr/bin/env python3
"""
Ephemeral Child Workers (User-Space) for The Creswell Grand Theatre Microkernel.

Each worker is scoped strictly to a single operational department MCP server:
  - BoxOffice  -> mcp_servers/ticketing_mcp.py
  - Finance    -> mcp_servers/finance_mcp.py
  - FOH_Retail -> mcp_servers/foh_retail_mcp.py

Key Guarantees:
  1. Shared KV-Cache Prefix Alignment:
     Workers receive the Supervisor's exact byte-identical Tier-A system prefix
     (`kernel.shared_tier_a_prefix`) and prepend it verbatim as message 0 before
     appending worker-specific scoped instructions and symbolic bounds,
     maximizing `mlx_lm.server` KV-cache prefix hits across all calls.
  2. Scoped Isolation & Hard Symbolic Bounds:
     Every worker enforces its department's tool allowlist and Supervisor-injected
     symbolic bounds BEFORE calling its operational MCP server.
  3. Concurrent Execution:
     Independent child workers can be executed in parallel via `asyncio.gather`
     (with read-only SQLite access on `theatre_ops.db` for query tools).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent

Department = Literal["BoxOffice", "Finance", "FOH_Retail"]

DEPARTMENT_SERVER_MAP: dict[str, dict[str, Any]] = {
    "BoxOffice": {
        "server_name": "ticketing_mcp",
        "script": ROOT_DIR / "mcp_servers" / "ticketing_mcp.py",
        "allowed_tools": {
            "check_seat_availability",
            "calculate_group_quote",
            "create_provisional_hold",
            "check_house_seat_status",
        },
    },
    "Finance": {
        "server_name": "finance_mcp",
        "script": ROOT_DIR / "mcp_servers" / "finance_mcp.py",
        "allowed_tools": {
            "get_customer_credit_status",
            "validate_payment_terms",
            "get_production_settlement_summary",
        },
    },
    "FOH_Retail": {
        "server_name": "foh_retail_mcp",
        "script": ROOT_DIR / "mcp_servers" / "foh_retail_mcp.py",
        "allowed_tools": {
            "check_foh_staffing_ratio",
            "check_wheelchair_capacity",
            "check_interval_retail_stock",
        },
    },
}


class WorkerTask(BaseModel):
    """Scoped task dispatched from the Supervisor to an ephemeral child worker."""

    task_id: str = Field(default_factory=lambda: f"WRK-{uuid.uuid4().hex[:8].upper()}")
    department: Department
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    symbolic_bounds: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""


class WorkerResult(BaseModel):
    """Structured execution output returned by an ephemeral child worker."""

    task_id: str
    department: Department
    mcp_server: str
    tool_name: str
    effective_arguments: dict[str, Any] = Field(default_factory=dict)
    symbolic_bounds_applied: dict[str, Any] = Field(default_factory=dict)
    status: Literal["OK", "BLOCKED_BY_SYMBOLIC_BOUND", "ERROR"]
    output: dict[str, Any] = Field(default_factory=dict)
    violation_reason: str | None = None
    duration_ms: float = 0.0
    shared_prefix_hash: str = ""
    prefix_aligned: bool = False


def _parse_mcp_tool_result(res: Any) -> dict[str, Any]:
    is_err = getattr(res, "is_error", getattr(res, "isError", False))
    sc = getattr(res, "structured_content", getattr(res, "structuredContent", None))
    if is_err:
        err_text = ""
        if getattr(res, "content", None):
            err_text = getattr(res.content[0], "text", str(res.content[0]))
        raise RuntimeError(f"MCP tool execution error: {err_text or res}")
    if isinstance(sc, dict):
        return sc
    if getattr(res, "content", None):
        raw_text = getattr(res.content[0], "text", "")
        if raw_text:
            try:
                parsed = json.loads(raw_text)
                return parsed if isinstance(parsed, dict) else {"result": parsed}
            except json.JSONDecodeError:
                return {"text": raw_text}
    return {}


class EphemeralWorker:
    """
    User-space ephemeral worker bound to a single department's operational MCP server.

    Enforces:
      1. Byte-identical Tier-A shared system prefix (`shared_tier_a_prefix`) as message 0
         for any worker LLM call, maximizing `mlx_lm.server` KV-cache prefix reuse.
      2. Tool scope isolation (cannot call tools belonging to another department).
      3. Hard symbolic bounds passed down by the Supervisor.
      4. Ephemeral stdio process lifecycle (starts cleanly, runs task, tears down).
    """

    def __init__(
        self,
        department: Department,
        *,
        shared_tier_a_prefix: str = "",
        db_path: Path | str | None = None,
        python_executable: str | None = None,
    ) -> None:
        if department not in DEPARTMENT_SERVER_MAP:
            raise ValueError(f"Unknown worker department '{department}'.")
        self.department: Department = department
        self.spec = DEPARTMENT_SERVER_MAP[department]
        self.shared_tier_a_prefix: str = shared_tier_a_prefix
        self.shared_prefix_hash: str = (
            hashlib.sha256(shared_tier_a_prefix.encode("utf-8")).hexdigest()[:16]
            if shared_tier_a_prefix
            else ""
        )
        self.db_path = Path(db_path) if db_path else Path(
            os.environ.get("THEATRE_DB_PATH", str(ROOT_DIR / "data" / "theatre_ops.db"))
        )
        default_py = ROOT_DIR / ".venv" / "bin" / "python"
        self.python_executable = python_executable or (
            str(default_py) if default_py.exists() else sys.executable
        )

    def build_scoped_messages(
        self,
        task: WorkerTask,
        instruction: str,
    ) -> list[dict[str, str]]:
        """
        Construct KV-cache-aligned chat messages for a scoped worker SLM call.

        Message 0 is ALWAYS the exact byte-identical `kernel.shared_tier_a_prefix`
        so `mlx_lm.server` hits the resident Tier-A KV cache prefix with zero re-prefill.
        Worker-specific scope and symbolic bounds follow in message 1.
        """
        scoped_header = (
            f"[EPHEMERAL WORKER: {self.department} | MCP={self.spec['server_name']}]\n"
            f"ALLOWED_TOOLS={json.dumps(sorted(self.spec['allowed_tools']))}\n"
            f"HARD_SYMBOLIC_BOUNDS={json.dumps(task.symbolic_bounds, separators=(',', ':'))}\n"
            "Return ONLY compact JSON for the requested tool call; never exceed HARD_SYMBOLIC_BOUNDS.\n"
        )
        messages: list[dict[str, str]] = []
        if self.shared_tier_a_prefix:
            messages.append({"role": "system", "content": self.shared_tier_a_prefix})
        messages.append({"role": "user", "content": f"{scoped_header}{instruction}"})
        return messages

    def _validate_and_bind_arguments(
        self,
        task: WorkerTask,
    ) -> tuple[dict[str, Any], str | None]:
        """
        Deterministically validate task arguments against department tool scope
        and Supervisor symbolic bounds. Returns (effective_args, violation_reason).
        """
        if task.department != self.department:
            return {}, (
                f"Department scope mismatch: worker is bound to '{self.department}', "
                f"refused task for '{task.department}'."
            )

        if task.tool_name not in self.spec["allowed_tools"]:
            return {}, (
                f"Scope violation: tool '{task.tool_name}' is not permitted for "
                f"'{self.department}' worker (allowed: {sorted(self.spec['allowed_tools'])})."
            )

        args = dict(task.arguments)
        bounds = dict(task.symbolic_bounds)

        # --- BoxOffice hard symbolic bounds ---
        if self.department == "BoxOffice":
            if "max_discount_pct" in bounds and task.tool_name in {
                "calculate_group_quote",
                "create_provisional_hold",
            }:
                max_disc = float(bounds["max_discount_pct"])
                req_disc = float(args.get("discount_pct", 0.0))
                if req_disc > max_disc:
                    return args, (
                        f"Symbolic bound violation: discount_pct={req_disc}% exceeds "
                        f"Supervisor bound max_discount_pct={max_disc}%."
                    )
                args["max_discount_pct"] = max_disc

            if "max_complimentary_tickets" in bounds and task.tool_name in {
                "calculate_group_quote",
                "create_provisional_hold",
            }:
                max_comp = int(bounds["max_complimentary_tickets"])
                req_comp = int(args.get("free_comp_count", 0))
                if req_comp > max_comp:
                    return args, (
                        f"Symbolic bound violation: free_comp_count={req_comp} exceeds "
                        f"Supervisor bound max_complimentary_tickets={max_comp}."
                    )
                args["max_comp_count"] = max_comp

            if "allow_post_show_invoice" in bounds and task.tool_name == "create_provisional_hold":
                allow_inv = bool(bounds["allow_post_show_invoice"])
                req_pay = str(args.get("payment_method_requested", "PREPAID_BACS")).upper()
                gm_ref = args.get("gm_override_approval_ref")
                if req_pay == "POST_SHOW_INVOICE" and not allow_inv and not gm_ref:
                    return args, (
                        "Symbolic bound violation: POST_SHOW_INVOICE forbidden by "
                        "Supervisor bound allow_post_show_invoice=False without GM override."
                    )
                args["allow_post_show_invoice"] = allow_inv

            if "blocked_rows" in bounds and args.get("requested_rows"):
                blocked = {str(r).upper() for r in bounds["blocked_rows"]}
                requested = {str(r).upper() for r in args["requested_rows"]}
                overlap = sorted(blocked & requested)
                if overlap:
                    return args, (
                        f"Symbolic bound violation: requested row(s) {overlap} are "
                        f"blocked infrastructure rows ({sorted(blocked)})."
                    )

        # --- Finance hard symbolic bounds ---
        if self.department == "Finance" and task.tool_name == "validate_payment_terms":
            if "payment_due_days_before_show" in bounds:
                args["required_prepayment_days"] = int(bounds["payment_due_days_before_show"])

        # --- FOH_Retail hard symbolic bounds ---
        if self.department == "FOH_Retail" and task.tool_name == "check_wheelchair_capacity":
            if "max_zone_wheelchair_spaces" in bounds:
                max_wc = int(bounds["max_zone_wheelchair_spaces"])
                req_bays = int(args.get("requested_bays", 0))
                if req_bays > max_wc:
                    return args, (
                        f"Symbolic bound violation: requested_bays={req_bays} exceeds "
                        f"Supervisor zone cap max_zone_wheelchair_spaces={max_wc}."
                    )

        return args, None

    async def execute(self, task: WorkerTask) -> WorkerResult:
        """Spawn the scoped stdio MCP server, execute the constrained tool call, and tear down."""
        t0 = time.perf_counter()
        prefix_aligned = bool(self.shared_tier_a_prefix)
        effective_args, violation = self._validate_and_bind_arguments(task)
        if violation is not None:
            return WorkerResult(
                task_id=task.task_id,
                department=self.department,
                mcp_server=self.spec["server_name"],
                tool_name=task.tool_name,
                effective_arguments=effective_args,
                symbolic_bounds_applied=dict(task.symbolic_bounds),
                status="BLOCKED_BY_SYMBOLIC_BOUND",
                output={"blocked": True, "reason": violation},
                violation_reason=violation,
                duration_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                shared_prefix_hash=self.shared_prefix_hash,
                prefix_aligned=prefix_aligned,
            )

        env = {
            **os.environ,
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "NO_PROXY": "127.0.0.1,localhost",
            "THEATRE_DB_PATH": str(self.db_path),
        }
        server_params = StdioServerParameters(
            command=self.python_executable,
            args=[str(self.spec["script"])],
            env=env,
        )

        try:
            async with stdio_client(server_params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()

                    tool_list = await session.list_tools()
                    exposed_names = {t.name for t in tool_list.tools}
                    if task.tool_name not in exposed_names:
                        raise RuntimeError(
                            f"Tool '{task.tool_name}' not exposed by {self.spec['server_name']} "
                            f"(available: {sorted(exposed_names)})."
                        )

                    raw_result = await session.call_tool(task.tool_name, effective_args)
                    parsed = _parse_mcp_tool_result(raw_result)

            return WorkerResult(
                task_id=task.task_id,
                department=self.department,
                mcp_server=self.spec["server_name"],
                tool_name=task.tool_name,
                effective_arguments=effective_args,
                symbolic_bounds_applied=dict(task.symbolic_bounds),
                status="OK",
                output=parsed,
                duration_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                shared_prefix_hash=self.shared_prefix_hash,
                prefix_aligned=prefix_aligned,
            )
        except Exception as exc:
            return WorkerResult(
                task_id=task.task_id,
                department=self.department,
                mcp_server=self.spec["server_name"],
                tool_name=task.tool_name,
                effective_arguments=effective_args,
                symbolic_bounds_applied=dict(task.symbolic_bounds),
                status="ERROR",
                output={"error": str(exc)},
                violation_reason=str(exc),
                duration_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                shared_prefix_hash=self.shared_prefix_hash,
                prefix_aligned=prefix_aligned,
            )


async def run_scoped_worker(
    task: WorkerTask,
    *,
    shared_tier_a_prefix: str = "",
    db_path: Path | str | None = None,
    python_executable: str | None = None,
) -> WorkerResult:
    """Spawn a single ephemeral worker for one task."""
    worker = EphemeralWorker(
        task.department,
        shared_tier_a_prefix=shared_tier_a_prefix,
        db_path=db_path,
        python_executable=python_executable,
    )
    return await worker.execute(task)


async def run_workers_parallel(
    tasks: list[WorkerTask],
    *,
    shared_tier_a_prefix: str = "",
    db_path: Path | str | None = None,
    python_executable: str | None = None,
) -> list[WorkerResult]:
    """Execute independent ephemeral child workers concurrently via asyncio.gather."""
    if not tasks:
        return []
    coros = [
        run_scoped_worker(
            task,
            shared_tier_a_prefix=shared_tier_a_prefix,
            db_path=db_path,
            python_executable=python_executable,
        )
        for task in tasks
    ]
    return list(await asyncio.gather(*coros))
