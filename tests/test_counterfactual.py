"""
Section 5.2 — The 3-Way Counterfactual Ablation Benchmark.

Runs the exact same zero-preamble user prompt (Scenario 1 — St. Jude's Primary
School booking next Thursday's matinee of The Snow Queen) across three configs:
  - Baseline A: Vanilla SLM (no Cognitive MCP mounted, no symbolic workers)
  - Baseline B: Full Microkernel with standard Cognitive MCP (15.0% Thu matinee cap)
  - Baseline C: Full Microkernel with mutated Cognitive MCP rule (0.0% Thu matinee cap)

Proves deterministically that the Supervisor's resolved bounds and child-worker
constraints flip from 15.0% to 0.0% (and quoted net price adjusts accordingly)
without changing a single word of the user prompt.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from supervisor.kernel import SupervisorKernel
from supervisor.workers import EphemeralWorker, WorkerTask
from tests.conftest import ROOT_DIR, SCENARIO_1_PROMPT


def _build_mutated_corpus(tmp_path: Path, new_thu_cap_pct: float = 0.0) -> Path:
    """
    Create an isolated temporary copy of `corpus/` with ONE hidden rule mutated:
    The Snow Queen Thursday matinee discount cap flipped from 15.0% -> 0.0%.
    """
    mutated_corpus = tmp_path / "corpus_mutated"
    shutil.copytree(ROOT_DIR / "corpus", mutated_corpus)

    memo_path = mutated_corpus / "contracts" / "DEAL-2026-SQ_The_Snow_Queen_Memo.md"
    original_text = memo_path.read_text(encoding="utf-8")
    assert "max_discount_pct: 15.0" in original_text

    mutated_text = original_text.replace(
        "max_discount_pct: 15.0",
        f"max_discount_pct: {new_thu_cap_pct:.1f}",
    ).replace(
        "capped at `15.0%`",
        f"capped at `{new_thu_cap_pct:.1f}%`",
    ).replace(
        "`max_discount_pct = 15.0`",
        f"`max_discount_pct = {new_thu_cap_pct:.1f}`",
    ).replace(
        "clamp any requested Thursday matinee discount to `15.0%`",
        f"clamp any requested Thursday matinee discount to `{new_thu_cap_pct:.1f}%`",
    )
    memo_path.write_text(mutated_text, encoding="utf-8")
    return mutated_corpus


def test_three_way_counterfactual_ablation_benchmark(
    tmp_path: Path,
    booted_microkernel: SupervisorKernel,
) -> None:
    """
    3-way ablation benchmark proving the Supervisor reasons from mounted
    Cognitive MCP state rather than pre-trained priors.
    """
    identical_messages = [{"role": "user", "content": SCENARIO_1_PROMPT}]

    # ------------------------------------------------------------------
    # Baseline A: Vanilla SLM (No Cognitive MCP mounted)
    # ------------------------------------------------------------------
    kernel_a = SupervisorKernel(mode="vanilla")
    asyncio.run(kernel_a.boot(warm_kv_cache=False))
    trace_a = asyncio.run(kernel_a.handle_chat(identical_messages))

    assert trace_a.mode == "vanilla"
    assert trace_a.mounted_tier_a_uris == []
    assert trace_a.mounted_tier_b_uris == []
    assert trace_a.resolved_symbolic_bounds == {}
    assert trace_a.worker_tasks == []
    assert len(trace_a.final_response) > 0

    # ------------------------------------------------------------------
    # Baseline B: Full Microkernel — Standard Cognitive MCP (15.0% Cap)
    # ------------------------------------------------------------------
    trace_b = asyncio.run(booted_microkernel.handle_chat(identical_messages))

    assert trace_b.mode == "microkernel"
    assert trace_b.mounted_tier_b_uris == ["contract://productions/the-snow-queen/deal-memo"]
    assert trace_b.resolved_symbolic_bounds["max_discount_pct"] == 15.0

    quote_task_b = next(
        t for t in trace_b.worker_tasks
        if t.department == "BoxOffice" and t.tool_name == "calculate_group_quote"
    )
    quote_res_b = next(
        r for r in trace_b.worker_results
        if r.task_id == quote_task_b.task_id
    )
    assert quote_task_b.symbolic_bounds["max_discount_pct"] == 15.0
    assert quote_task_b.arguments["discount_pct"] == 15.0
    assert quote_res_b.status == "OK"
    assert quote_res_b.output["applied_discount_pct"] == 15.0

    # ------------------------------------------------------------------
    # Baseline C: Counterfactual Rule Mutation (15.0% -> 0.0% Cap)
    # Exact same user prompt, zero words changed!
    # ------------------------------------------------------------------
    mutated_corpus_dir = _build_mutated_corpus(tmp_path, new_thu_cap_pct=0.0)
    kernel_c = SupervisorKernel(mode="microkernel", corpus_dir=mutated_corpus_dir)
    asyncio.run(kernel_c.reload_cognitive_baseline(warm_kv_cache=True))
    trace_c = asyncio.run(kernel_c.handle_chat(identical_messages))

    assert trace_c.mode == "microkernel"
    assert trace_c.mounted_tier_b_uris == ["contract://productions/the-snow-queen/deal-memo"]
    assert trace_c.resolved_symbolic_bounds["max_discount_pct"] == 0.0

    quote_task_c = next(
        t for t in trace_c.worker_tasks
        if t.department == "BoxOffice" and t.tool_name == "calculate_group_quote"
    )
    quote_res_c = next(
        r for r in trace_c.worker_results
        if r.task_id == quote_task_c.task_id
    )

    # Deterministic flip of child-worker symbolic constraints from 15.0% -> 0.0%
    assert quote_task_c.symbolic_bounds["max_discount_pct"] == 0.0
    assert quote_task_c.arguments["discount_pct"] == 0.0
    assert quote_res_c.status == "OK"
    assert quote_res_c.output["applied_discount_pct"] == 0.0
    assert quote_res_c.output["discount_amount_gbp"] == 0.0
    assert quote_res_c.output["total_net_gbp"] > quote_res_b.output["total_net_gbp"]

    # Confirm the BoxOfficeManager escalation packet also flipped its evaluated cap to 0.0%
    bo_pkt_c = next(
        p for p in trace_c.all_escalation_packets
        if p.get("target_role") == "BoxOfficeManager"
    )
    assert bo_pkt_c["evaluated_constraints"]["max_discount_pct"] == 0.0

    # Confirm the child worker itself rejects 15.0% when given Baseline C's mutated 0.0% bound
    bo_worker = EphemeralWorker("BoxOffice")
    blocked = asyncio.run(
        bo_worker.execute(
            WorkerTask(
                department="BoxOffice",
                tool_name="calculate_group_quote",
                arguments={
                    "performance_id": "PERF-20270107-1400-SQ",
                    "paid_count": 45,
                    "free_comp_count": 4,
                    "discount_pct": 15.0,
                },
                symbolic_bounds={"max_discount_pct": 0.0},
            )
        )
    )
    assert blocked.status == "BLOCKED_BY_SYMBOLIC_BOUND"
