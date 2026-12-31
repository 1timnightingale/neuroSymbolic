#!/usr/bin/env python3
"""
FastAPI local demo backend for The Creswell Grand Theatre Neuro-Symbolic Microkernel.

Serves:
  - Static vanilla HTML/CSS/JS demo UI at `http://127.0.0.1:8090/`
  - `/api/status`   — MLX health, Tier-A policy hash, KV-cache footprint, offline status
  - `/api/presets`  — All 5 reusable theatre scenarios from `supervisor/presets.py`
  - `/api/reset`    — Idempotently resets `data/theatre_ops.db` via `data/seed_db.py`
  - `/api/chat`     — Live comparison across `microkernel`, `vanilla`, and `preamble_stuffed`
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("NO_PROXY", "127.0.0.1,localhost")

from benchmarks.run_comparison import UNCONSTRAINED_TOOL_CATALOG, build_raw_corpus_preamble
from data.seed_db import seed_database
from supervisor.kernel import (
    DEFAULT_MLX_BASE_URL,
    DEFAULT_MLX_MODEL,
    LocalMLXClient,
    SupervisorKernel,
    _extract_json_object,
)
from supervisor.presets import list_presets_as_dicts
from supervisor.workers import EphemeralWorker, WorkerTask

STATIC_DIR = Path(__file__).resolve().parent / "static"
TIER_A_KV_FOOTPRINT_GB = 0.67


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    mode: Literal["microkernel", "vanilla", "preamble_stuffed"] = "microkernel"


class AppRuntimeState:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.mlx = LocalMLXClient(base_url=DEFAULT_MLX_BASE_URL, model=DEFAULT_MLX_MODEL)
        self.microkernel = SupervisorKernel(mode="microkernel")
        self.vanilla_kernel = SupervisorKernel(mode="vanilla")
        self.raw_corpus_preamble: str = build_raw_corpus_preamble()
        self.raw_preamble_bytes: int = len(self.raw_corpus_preamble.encode("utf-8"))
        self.last_mode_executed: str | None = None


state = AppRuntimeState()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await state.vanilla_kernel.boot(warm_kv_cache=False)
    if await state.mlx.check_health():
        try:
            await state.microkernel.boot(warm_kv_cache=True)
        except Exception:
            pass
    yield


app = FastAPI(
    title="The Creswell Grand Theatre — Neuro-Symbolic Microkernel UI",
    version="1.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/status")
async def get_status() -> dict[str, Any]:
    mlx_ok = await state.mlx.check_health()
    if mlx_ok and not state.microkernel._booted:
        async with state.lock:
            if not state.microkernel._booted:
                await state.microkernel.boot(warm_kv_cache=True)

    return {
        "venue": "The Creswell Grand Theatre",
        "mlx_healthy": mlx_ok,
        "mlx_endpoint": DEFAULT_MLX_BASE_URL,
        "model": DEFAULT_MLX_MODEL,
        "offline_mode": os.environ.get("HF_HUB_OFFLINE") == "1",
        "tier_a_booted": state.microkernel._booted,
        "tier_a_kv_warmed": state.microkernel.kv_cache_warmed,
        "tier_a_policy_hash": state.microkernel.tier_a_policy_hash or "pending",
        "tier_a_mounted_uris": list(state.microkernel.tier_a_docs.keys()),
        "tier_a_kv_footprint_gb": TIER_A_KV_FOOTPRINT_GB,
        "tier_a_boot_ms": state.microkernel.boot_mount_ms,
        "preamble_baseline_bytes": state.raw_preamble_bytes,
    }


@app.get("/api/presets")
async def get_presets() -> dict[str, Any]:
    return {"presets": list_presets_as_dicts()}


@app.post("/api/reset")
async def reset_db_and_session() -> dict[str, Any]:
    async with state.lock:
        db_path = seed_database(ROOT_DIR / "data" / "theatre_ops.db")
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            counts = {
                tbl: conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                for tbl in ("productions", "performances", "customer_accounts", "staff_shifts", "retail_inventory")
            }
        finally:
            conn.close()
    return {"reset": True, "db_path": str(db_path), "table_counts": counts}


async def _run_preamble_stuffed_chat(messages: list[dict[str, str]]) -> dict[str, Any]:
    t0 = time.perf_counter()
    full_messages = [{"role": "system", "content": state.raw_corpus_preamble}, *messages]
    wire_bytes = len(json.dumps(full_messages).encode("utf-8"))

    reply, m1 = await state.mlx.chat_completion_with_metrics(
        full_messages,
        stage="preamble_stuffed",
        max_tokens=280,
        temperature=0.0,
    )
    llm_calls = [m1.model_dump()]
    worker_tasks: list[dict[str, Any]] = []
    worker_results: list[dict[str, Any]] = []
    workers_ms = 0.0

    maybe_call = _extract_json_object(reply)
    if maybe_call and isinstance(maybe_call.get("tool"), str) and maybe_call["tool"] in UNCONSTRAINED_TOOL_CATALOG:
        tool_name = maybe_call["tool"]
        tool_args = maybe_call.get("arguments") or {}
        dept = UNCONSTRAINED_TOOL_CATALOG[tool_name]
        task = WorkerTask(
            department=dept,
            tool_name=tool_name,
            arguments=tool_args,
            symbolic_bounds={},
            rationale="Unconstrained raw LLM tool call (no Supervisor symbolic bounds).",
        )
        worker_tasks.append(task.model_dump())
        tw = time.perf_counter()
        w_res = await EphemeralWorker(dept).execute(task)
        workers_ms = round((time.perf_counter() - tw) * 1000.0, 2)
        worker_results.append(w_res.model_dump())

        followup = [
            *full_messages,
            {"role": "assistant", "content": reply},
            {"role": "user", "content": f"Tool output: {json.dumps(w_res.output)}\nNow give your final response."},
        ]
        wire_bytes += len(json.dumps(followup).encode("utf-8"))
        reply, m2 = await state.mlx.chat_completion_with_metrics(
            followup,
            stage="preamble_post_tool",
            max_tokens=280,
            temperature=0.0,
        )
        llm_calls.append(m2.model_dump())

    total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    total_prompt = sum(c["prompt_tokens"] for c in llm_calls)
    total_cached = sum(c["cached_prompt_tokens"] for c in llm_calls)
    total_comp = sum(c["completion_tokens"] for c in llm_calls)

    trace_dict = {
        "mode": "preamble_stuffed",
        "tier_a_policy_hash": "raw-corpus-stuffed",
        "kv_cache_warmed": False,
        "mounted_tier_a_uris": [],
        "mounted_tier_b_uris": [],
        "parsed_intent": {},
        "detected_conflicts": [],
        "resolved_symbolic_bounds": {},
        "worker_tasks": worker_tasks,
        "worker_results": worker_results,
        "status": "UNCONSTRAINED",
        "final_response": reply,
        "escalation_packet": None,
        "all_escalation_packets": [],
        "boot_mount_ms": 0.0,
        "supervisor_plan_ms": 0.0,
        "workers_exec_ms": workers_ms,
        "synthesis_ms": round(max(0.0, total_ms - workers_ms), 2),
        "total_ms": total_ms,
        "worker_timings_ms": [],
        "llm_calls": llm_calls,
        "total_prompt_tokens": total_prompt,
        "total_cached_prompt_tokens": total_cached,
        "total_completion_tokens": total_comp,
    }

    wire_preview = {
        "mode": "preamble_stuffed",
        "note": (
            f"ENTIRE raw corpus ({state.raw_preamble_bytes:,} bytes of ontology, SOPs, and all DealMemos) "
            "transmitted on the wire on EVERY turn with zero symbolic worker guardrails."
        ),
        "messages": [
            {
                "role": "system",
                "content": (
                    state.raw_corpus_preamble[:700]
                    + f"\n\n... [{state.raw_preamble_bytes - 700:,} additional raw corpus bytes truncated in preview] ..."
                ),
            },
            *messages,
        ],
    }

    return {
        "mode": "preamble_stuffed",
        "reply": reply,
        "trace": trace_dict,
        "wire": {
            "wire_bytes_sent": wire_bytes,
            "preamble_baseline_bytes": wire_bytes,
            "wire_bytes_saved": 0,
            "wire_reduction_pct": 0.0,
            "zero_business_preamble": False,
            "payload": wire_preview,
        },
        "tier_a_kv_footprint_gb": 5.3,
    }


@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest) -> dict[str, Any]:
    if not await state.mlx.check_health():
        raise HTTPException(
            status_code=503,
            detail="Local mlx_lm.server is not running on 127.0.0.1:8080. Run './theatre.sh start' first.",
        )

    raw_messages = [m.model_dump() for m in req.messages]
    zero_preamble_payload = {"messages": raw_messages}
    zero_preamble_bytes = len(json.dumps(zero_preamble_payload).encode("utf-8"))
    preamble_equiv_bytes = len(
        json.dumps([{"role": "system", "content": state.raw_corpus_preamble}, *raw_messages]).encode("utf-8")
    )

    async with state.lock:
        if req.mode == "preamble_stuffed":
            result = await _run_preamble_stuffed_chat(raw_messages)
            state.last_mode_executed = "preamble_stuffed"
            return result

        if req.mode == "vanilla":
            trace = await state.vanilla_kernel.handle_chat(raw_messages)
            state.last_mode_executed = "vanilla"
            saved = max(0, preamble_equiv_bytes - zero_preamble_bytes)
            return {
                "mode": "vanilla",
                "reply": trace.final_response,
                "trace": trace.model_dump(),
                "wire": {
                    "wire_bytes_sent": zero_preamble_bytes,
                    "preamble_baseline_bytes": preamble_equiv_bytes,
                    "wire_bytes_saved": saved,
                    "wire_reduction_pct": round(saved / preamble_equiv_bytes * 100.0, 2) if preamble_equiv_bytes else 0.0,
                    "zero_business_preamble": True,
                    "payload": zero_preamble_payload,
                },
                "tier_a_kv_footprint_gb": 0.0,
            }

        # Default: Mode 3 — Neuro-Symbolic Microkernel
        if not state.microkernel._booted or state.last_mode_executed == "preamble_stuffed":
            await state.microkernel.reload_cognitive_baseline(warm_kv_cache=True)

        trace = await state.microkernel.handle_chat(raw_messages)
        state.last_mode_executed = "microkernel"
        saved = max(0, preamble_equiv_bytes - zero_preamble_bytes)
        return {
            "mode": "microkernel",
            "reply": trace.final_response,
            "trace": trace.model_dump(),
            "wire": {
                "wire_bytes_sent": zero_preamble_bytes,
                "preamble_baseline_bytes": preamble_equiv_bytes,
                "wire_bytes_saved": saved,
                "wire_reduction_pct": round(saved / preamble_equiv_bytes * 100.0, 2) if preamble_equiv_bytes else 0.0,
                "zero_business_preamble": True,
                "payload": zero_preamble_payload,
            },
            "tier_a_kv_footprint_gb": TIER_A_KV_FOOTPRINT_GB,
        }
