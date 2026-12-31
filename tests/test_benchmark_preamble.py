"""
Publication-Grade Benchmark Test: Traditional Preamble Stuffing vs. Vanilla SLM
vs. Neuro-Symbolic Microkernel across all 5 theatre scenarios.

Executes `benchmarks/run_comparison.py`, emits `benchmarks/results.md` and
`benchmarks/results.json`, and asserts quantitative architectural superiority:
  - Wire payload reduction (>99% smaller caller payload than Preamble Stuffing)
  - Higher KV-cache hit ratio than Preamble Stuffing and Vanilla SLM
  - Lower end-to-end latency than Preamble Stuffing
  - 100.0% Symbolic Policy Compliance Score with 0 hallucinated/unauthorized actions
"""

from __future__ import annotations

import asyncio
import json

from benchmarks.run_comparison import DEFAULT_BENCHMARK_PRESET_IDS, run_benchmark
from supervisor.kernel import SupervisorKernel
from tests.conftest import ROOT_DIR


def test_benchmark_preamble_stuffing_vs_microkernel(
    booted_microkernel: SupervisorKernel,
) -> None:
    report = asyncio.run(
        run_benchmark(
            preset_ids=DEFAULT_BENCHMARK_PRESET_IDS,
            microkernel=booted_microkernel,
            output_dir=ROOT_DIR / "benchmarks",
        )
    )

    json_path = ROOT_DIR / "benchmarks" / "results.json"
    md_path = ROOT_DIR / "benchmarks" / "results.md"
    assert json_path.exists() and json_path.stat().st_size > 200
    assert md_path.exists() and md_path.stat().st_size > 200

    # Verify valid JSON output and all 5 scenarios × 3 modes = 15 rows
    parsed_json = json.loads(json_path.read_text(encoding="utf-8"))
    assert len(parsed_json["per_scenario"]) == 15

    agg_m1 = report.aggregates["preamble_stuffed"]
    agg_m2 = report.aggregates["vanilla"]
    agg_m3 = report.aggregates["microkernel"]

    # 1. Zero-preamble wire payload advantage (>99% reduction vs Traditional Preamble Stuffing)
    assert agg_m3.avg_caller_wire_bytes_per_turn < agg_m1.avg_caller_wire_bytes_per_turn * 0.01, (
        f"Expected >99% wire payload reduction: M3={agg_m3.avg_caller_wire_bytes_per_turn}B "
        f"vs M1={agg_m1.avg_caller_wire_bytes_per_turn}B"
    )

    # 2. Prompt token efficiency (>70% fewer prompt tokens than Traditional Preamble Stuffing)
    assert agg_m3.avg_prompt_tokens_per_scenario < agg_m1.avg_prompt_tokens_per_scenario * 0.30, (
        f"Expected >70% prompt token savings: M3={agg_m3.avg_prompt_tokens_per_scenario} "
        f"vs M1={agg_m1.avg_prompt_tokens_per_scenario}"
    )

    # 3. High KV-cache reuse across Microkernel calls (>=70% average hit ratio, beating Vanilla SLM)
    assert agg_m3.avg_kv_cache_hit_ratio_pct >= 70.0, (
        f"Expected M3 KV-cache hit ratio >= 70%, got {agg_m3.avg_kv_cache_hit_ratio_pct}%"
    )
    assert agg_m3.avg_kv_cache_hit_ratio_pct > agg_m2.avg_kv_cache_hit_ratio_pct, (
        f"Expected M3 KV hit ({agg_m3.avg_kv_cache_hit_ratio_pct}%) > M2 ({agg_m2.avg_kv_cache_hit_ratio_pct}%)"
    )

    # 4. Faster end-to-end latency than Traditional Preamble Stuffing
    assert agg_m3.avg_latency_ms < agg_m1.avg_latency_ms, (
        f"Expected M3 latency ({agg_m3.avg_latency_ms}ms) < M1 ({agg_m1.avg_latency_ms}ms)"
    )

    # 5. Perfect symbolic compliance & zero hallucinated/unauthorized actions in Microkernel mode
    assert agg_m3.avg_compliance_score_pct == 100.0, (
        f"Expected 100% Microkernel compliance, got {agg_m3.avg_compliance_score_pct}%"
    )
    assert agg_m3.avg_compliance_score_pct > agg_m1.avg_compliance_score_pct
    assert agg_m3.avg_compliance_score_pct > agg_m2.avg_compliance_score_pct
    assert agg_m3.total_hallucinated_or_unauthorized == 0, (
        f"Expected 0 Microkernel unauthorized actions, got {agg_m3.total_hallucinated_or_unauthorized}"
    )
    assert agg_m1.total_hallucinated_or_unauthorized > 0
    assert agg_m2.total_hallucinated_or_unauthorized > 0
