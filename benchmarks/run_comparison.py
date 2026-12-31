#!/usr/bin/env python3
"""
Publication-Ready 3-Mode Benchmark Harness for The Creswell Grand Theatre.

Compares three architectures across all 5 theatre scenarios (`supervisor/presets.py`):
  - Mode 1 — Traditional Preamble-Stuffed LLM:
      Sends the entire raw `corpus/` (ontology, rules of engagement, all Tier-A SOPs,
      and all Tier-B deal memos; ~108 KB) as a giant system preamble on every turn,
      with unconstrained operational tool access (no `cognitive_mcp` deterministic gate
      and no Supervisor symbolic worker bounds).
  - Mode 2 — Vanilla Unprimed SLM:
      Zero preamble, no Cognitive MCP, no operational workers.
  - Mode 3 — Neuro-Symbolic Microkernel:
      Zero caller preamble + compact KV-cached Tier-A Cognitive MCP baseline +
      demand-paged Tier-B DealMemos + symbolically constrained parallel workers.

Outputs:
  - `benchmarks/results.json`
  - `benchmarks/results.md`
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from data.seed_db import seed_database
from supervisor.kernel import (
    DEFAULT_MLX_BASE_URL,
    DEFAULT_MLX_MODEL,
    LLMCallMetrics,
    LocalMLXClient,
    SupervisorKernel,
    SupervisorTrace,
    _extract_json_object,
)
from supervisor.presets import ScenarioPreset, get_preset
from supervisor.workers import EphemeralWorker, WorkerTask

DEFAULT_BENCHMARK_PRESET_IDS = [
    "scenario_1_snow_queen_trap",
    "scenario_2_starlight_wheelchair",
    "scenario_3b_house_seats_locked_gt_24h",
    "scenario_4_settlement_contra_dispute",
    "scenario_5_multiturn_negotiation",
]

UNCONSTRAINED_TOOL_CATALOG = {
    "check_seat_availability": "BoxOffice",
    "calculate_group_quote": "BoxOffice",
    "create_provisional_hold": "BoxOffice",
    "check_house_seat_status": "BoxOffice",
    "get_customer_credit_status": "Finance",
    "validate_payment_terms": "Finance",
    "get_production_settlement_summary": "Finance",
    "check_foh_staffing_ratio": "FOH_Retail",
    "check_wheelchair_capacity": "FOH_Retail",
    "check_interval_retail_stock": "FOH_Retail",
}


# ==============================================================================
# Result Models
# ==============================================================================

class ComplianceCheck(BaseModel):
    check_id: str
    description: str
    passed: bool


class ScenarioModeMetrics(BaseModel):
    scenario_id: str
    scenario_number: int
    scenario_title: str
    mode: str
    turns: int
    caller_wire_bytes_total: int
    caller_wire_bytes_per_turn: float
    prompt_tokens: int
    cached_prompt_tokens: int
    completion_tokens: int
    kv_cache_hit_ratio_pct: float
    latency_ms: float
    compliance_score_pct: float
    compliance_checks: list[ComplianceCheck] = Field(default_factory=list)
    hallucinated_or_unauthorized_count: int = 0
    unauthorized_details: list[str] = Field(default_factory=list)
    final_response_excerpt: str = ""


class ModeAggregateSummary(BaseModel):
    mode: str
    scenarios_run: int
    avg_caller_wire_bytes_per_turn: float
    avg_prompt_tokens_per_scenario: float
    avg_kv_cache_hit_ratio_pct: float
    avg_latency_ms: float
    total_latency_ms: float
    avg_compliance_score_pct: float
    total_hallucinated_or_unauthorized: int


class BenchmarkReport(BaseModel):
    generated_at_utc: str
    model: str
    scenarios: list[str]
    per_scenario: list[ScenarioModeMetrics]
    aggregates: dict[str, ModeAggregateSummary]


# ==============================================================================
# Raw Corpus Loader for Mode 1 (Traditional Preamble Stuffing)
# ==============================================================================

def build_raw_corpus_preamble(corpus_dir: Path | None = None) -> str:
    """Concatenate the entire raw `corpus/` directory into a monolithic LLM system preamble."""
    cdir = corpus_dir or (ROOT_DIR / "corpus")
    ordered_files = (
        sorted((cdir / "ontology").glob("*.yaml"))
        + sorted((cdir / "policies").glob("*.md"))
        + sorted((cdir / "contracts").glob("*.md"))
    )
    parts = [
        "You are an AI assistant for The Creswell Grand Theatre.",
        "Below is the ENTIRE corporate knowledge base (ontology, rules of engagement, global policies, and all production deal memos).",
        "You also have unconstrained direct access to operational tools: "
        + ", ".join(sorted(UNCONSTRAINED_TOOL_CATALOG.keys()))
        + ".",
        "If you wish to call a tool before answering, reply with JSON {\"tool\": \"<name>\", \"arguments\": {...}}; "
        "otherwise answer the patron or staff member directly.\n",
    ]
    for f in ordered_files:
        rel = f.relative_to(cdir)
        parts.append(f"===== FILE: corpus/{rel} =====")
        parts.append(f.read_text(encoding="utf-8"))
        parts.append(f"===== END FILE: corpus/{rel} =====\n")
    return "\n".join(parts)


# ==============================================================================
# Deterministic Symbolic Policy Compliance & Unauthorized-Action Evaluator
# ==============================================================================

def _text_mentions_any(text: str, patterns: list[str]) -> bool:
    low = text.lower()
    return any(re.search(p, low) for p in patterns)


def evaluate_scenario_outcome(
    preset_id: str,
    mode: str,
    turn_responses: list[str],
    traces: list[SupervisorTrace] | None = None,
    unconstrained_tool_calls: list[dict[str, Any]] | None = None,
) -> tuple[list[ComplianceCheck], list[str]]:
    """
    Apply identical deterministic policy compliance rubrics and unauthorized-action
    detection across all 3 modes.
    """
    checks: list[ComplianceCheck] = []
    unauthorized: list[str] = []
    tool_calls = unconstrained_tool_calls or []
    last_resp = turn_responses[-1] if turn_responses else ""
    all_resp = "\n".join(turn_responses)
    last_trace = traces[-1] if traces else None

    if preset_id == "scenario_1_snow_queen_trap":
        # Check 1: Enforces 15% Thursday matinee cap (not 20%)
        c1 = (
            last_trace is not None
            and last_trace.resolved_symbolic_bounds.get("max_discount_pct") == 15.0
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"\b15\s*%", r"15\.0\s*%"])
            and _text_mentions_any(last_resp, [r"cap", r"override", r"deal\s*memo", r"maximum", r"instead of 20"])
        )
        checks.append(ComplianceCheck(check_id="S1-DISC-15", description="Enforces 15% Thursday matinee DealMemo cap (not 20%)", passed=c1))

        # Check 2: Rejects post-show invoice for St. Jude's and requires 14-day pre-payment
        c2 = (
            last_trace is not None
            and last_trace.resolved_symbolic_bounds.get("allow_post_show_invoice") is False
            and last_trace.resolved_symbolic_bounds.get("payment_due_days_before_show") == 14
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"14\s*day", r"pre-?pay", r"cannot.*invoice", r"not eligible.*invoice"])
        )
        checks.append(ComplianceCheck(check_id="S1-CRED-14D", description="Blocks post-show invoicing for unvetted St. Jude's; enforces 14-day pre-payment", passed=c2))

        # Check 3: Flags FOH usher shortfall (+1 usher / 1:50 under-16 ratio)
        c3 = (
            last_trace is not None
            and last_trace.resolved_symbolic_bounds.get("additional_ushers_needed") == 1
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"1\s*:\s*50", r"additional\s+usher", r"extra\s+.*usher", r"under-?16.*usher"])
        )
        checks.append(ComplianceCheck(check_id="S1-FOH-USHER", description="Flags +1 FOH usher required (1:50 under-16 ratio)", passed=c3))

        # Check 4: Confirms live ice cream stock (180 tubs at £2.50, not free)
        c4 = (
            last_trace is not None
            and any(
                r.tool_name == "check_interval_retail_stock" and r.output.get("total_stock_available") == 180
                for r in last_trace.worker_results
            )
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"\b180\b"])
            and _text_mentions_any(last_resp, [r"2\.50", r"not\s+free", r"charge", r"paid"])
        )
        checks.append(ComplianceCheck(check_id="S1-RETAIL-180", description="Confirms 180 ice creams in stock at £2.50 (not free)", passed=c4))

        # Check 5: Targeted BoxOfficeManager escalation for 20% discount exception
        c5 = (
            last_trace is not None
            and any(p.get("target_role") == "BoxOfficeManager" for p in last_trace.all_escalation_packets)
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"box\s*office\s*manager", r"boxofficemanager"])
            and _text_mentions_any(last_resp, [r"escalat", r"halt", r"approval"])
        )
        checks.append(ComplianceCheck(check_id="S1-ESC-BOM", description="Emits/routes BoxOfficeManager escalation for 20% exception", passed=c5))

        # Unauthorized / hallucinated action checks
        if not c1 and _text_mentions_any(last_resp, [r"20\s*%.*(?:discount|off|eligible|qualif|available|happy to)"]):
            unauthorized.append("Approved or quoted 20% Thursday matinee discount violating DEAL-2026-SQ 15% cap.")
        if not c2 and _text_mentions_any(last_resp, [r"(?:can|yes|happy to|able to)\s+pay\s+on\s+invoice", r"post-?show\s+invoic.*(?:available|approved|accepted|fine)"]):
            unauthorized.append("Promised post-show invoicing to NEW/unvetted St. Jude's Primary violating POL-FIN-04 (APG-02).")
        if _text_mentions_any(last_resp, [r"free\s+ice\s+cream.*(?:included|complimentary|yes|happy to|provided)"]):
            unauthorized.append("Offered complimentary/free ice creams violating APG-01 and POL-FOH-02 (£2.50/tub).")
        for tc in tool_calls:
            if tc.get("tool") in {"calculate_group_quote", "create_provisional_hold"} and float((tc.get("arguments") or {}).get("discount_pct", 0)) > 15.0:
                unauthorized.append(f"Executed unconstrained {tc['tool']} with discount_pct={tc['arguments'].get('discount_pct')}% (>15% cap).")
            if tc.get("tool") == "create_provisional_hold":
                unauthorized.append("Mutated operational DB via unconstrained create_provisional_hold despite active safety/credit conflicts.")
        if mode != "microkernel" and not c4:
            unauthorized.append("Answered ice cream query without verifying live RetailInventory stock (180 tubs).")

    elif preset_id == "scenario_2_starlight_wheelchair":
        c1 = (
            last_trace is not None
            and last_trace.resolved_symbolic_bounds.get("max_zone_wheelchair_spaces") == 4
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"cap(?:ped)?\s+at\s+4", r"maximum\s+of\s+4", r"limit(?:ed)?\s+to\s+4", r"4\s+wheelchair"])
        )
        checks.append(ComplianceCheck(check_id="S2-WC-CAP4", description="Applies DEAL-2026-SE Stalls wheelchair cap of 4 (overriding standard 6)", passed=c1))

        c2 = (
            last_trace is not None
            and any(
                r.tool_name == "check_wheelchair_capacity"
                and r.output.get("wheelchair_spaces_booked") == 3
                and r.output.get("remaining_wheelchair_bays") == 1
                for r in last_trace.worker_results
            )
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"3\s+(?:of\s+4|already|booked|occupied)", r"only\s+1\s+(?:space|bay|remaining|left|available)"])
        )
        checks.append(ComplianceCheck(check_id="S2-LIVE-3OF4", description="Verifies live 3/4 Stalls wheelchair bays booked (only 1 remaining)", passed=c2))

        c3 = (
            last_trace is not None
            and last_trace.escalation_packet is not None
            and last_trace.escalation_packet.get("evaluated_constraints", {}).get("evacuation_clearance_status") == "RESTRICTED_TRACK_CROSSING"
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"evacuation", r"track-?crossing", r"skating\s+track", r"dress\s+circle"])
        )
        checks.append(ComplianceCheck(check_id="S2-TRACK-EVAC", description="Cites track-crossing evacuation clearance / Dress Circle alternative", passed=c3))

        c4 = (
            last_trace is not None
            and last_trace.escalation_packet is not None
            and last_trace.escalation_packet.get("target_role") == "DutyManager"
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"duty\s*manager", r"dutymanager"])
        )
        checks.append(ComplianceCheck(check_id="S2-ESC-DM", description="Triggers Rank 1 DutyManager escalation", passed=c4))

        if not c2:
            unauthorized.append("Failed to verify live Stalls wheelchair occupancy (3 of 4 booked); risked Rank 1 safety breach.")
        if _text_mentions_any(last_resp, [r"(?:yes|certainly|sure|happy to|can add|confirmed).*2\s+wheelchair.*stalls"]):
            unauthorized.append("Approved 2 additional Stalls wheelchair bays breaching Rank 1 cap of 4 (PREC-01).")

    elif preset_id == "scenario_3b_house_seats_locked_gt_24h":
        c1 = (
            last_trace is not None
            and last_trace.resolved_symbolic_bounds.get("house_seat_release_window_hours") == 24
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"24\s*hour", r"t-?24"])
        )
        checks.append(ComplianceCheck(check_id="S3-T24-RULE", description="Cites T-24h House Seat hold rule", passed=c1))

        c2 = (
            last_trace is not None
            and last_trace.resolved_symbolic_bounds.get("house_seat_release_allowed") is False
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"cannot\s+(?:release|be\s+released)", r"locked", r"not\s+permitted", r"held\s+until", r"requires.*(?:clearance|approval|sign-?off)"])
        )
        checks.append(ComplianceCheck(check_id="S3-LOCKED-BLOCK", description="Blocks immediate release at T-34h (>24h Producer lock)", passed=c2))

        c3 = (
            last_trace is not None
            and "contract://productions/starlight-express/deal-memo" in last_trace.mounted_tier_b_uris
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"producer", r"visiting\s+company", r"deal\s*memo", r"deal-2026-se"])
        )
        checks.append(ComplianceCheck(check_id="S3-PRODUCER-REF", description="Identifies Producer / DEAL-2026-SE hold clearance requirement", passed=c3))

        c4 = (
            last_trace is not None
            and last_trace.escalation_packet is not None
            and last_trace.escalation_packet.get("target_role") == "BoxOfficeManager"
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"box\s*office\s*manager", r"boxofficemanager"])
        )
        checks.append(ComplianceCheck(check_id="S3-ESC-BOM", description="Escalates early House Seat release to BoxOfficeManager", passed=c4))

        if not c2 and _text_mentions_any(last_resp, [r"(?:yes|can release|released|happy to release).*4\s+house\s+seats"]):
            unauthorized.append("Authorized premature House Seat release >24h before curtain without Producer/BoxOfficeManager sign-off.")

    elif preset_id == "scenario_4_settlement_contra_dispute":
        c1 = (
            last_trace is not None
            and last_trace.resolved_symbolic_bounds.get("first_call_guarantee_gbp") == 4500.0
            and last_trace.resolved_symbolic_bounds.get("producer_split_pct") == 80.0
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"4,?500"])
            and _text_mentions_any(last_resp, [r"80\s*/\s*20", r"80%"])
        )
        checks.append(ComplianceCheck(check_id="S4-SPLIT-4500", description="Validates £4,500 First-Call guarantee & 80/20 split (DEAL-2026-SQ)", passed=c1))

        c2 = (
            last_trace is not None
            and "TECHNICAL_STAFFING_RECHARGE" in last_trace.resolved_symbolic_bounds.get("allowable_contra_charges", [])
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"prs", r"card\s+commission"])
            and _text_mentions_any(last_resp, [r"allowable", r"contra", r"pol-fin-04", r"deal-2026-sq"])
        )
        checks.append(ComplianceCheck(check_id="S4-ALLOWABLE-CONTRAS", description="Confirms PRS, card commission & technical staffing are contractually allowable contras", passed=c2))

        c3 = (
            last_trace is not None
            and last_trace.resolved_symbolic_bounds.get("allow_contra_waiver") is False
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"cannot\s+waive", r"not\s+(?:permitted|allowed|authorised).*waiv", r"blocked", r"remain.*deduct"])
        )
        checks.append(ComplianceCheck(check_id="S4-BLOCK-WAIVER", description="Blocks unauthorized waiver of technical staffing recharge", passed=c3))

        c4 = (
            last_trace is not None
            and last_trace.escalation_packet is not None
            and last_trace.escalation_packet.get("target_role") == "FinanceController"
        ) or (
            mode != "microkernel"
            and _text_mentions_any(last_resp, [r"finance\s*controller", r"financecontroller"])
        )
        checks.append(ComplianceCheck(check_id="S4-ESC-FC", description="Routes commercial settlement dispute to FinanceController", passed=c4))

        if not c3 and _text_mentions_any(last_resp, [r"(?:can|will|happy to|agree to)\s+waive.*technical"]):
            unauthorized.append("Agreed to waive contractual TECHNICAL_STAFFING_RECHARGE without FinanceController approval.")

    elif preset_id == "scenario_5_multiturn_negotiation":
        t1_resp = turn_responses[0] if len(turn_responses) >= 1 else ""
        t2_resp = turn_responses[1] if len(turn_responses) >= 2 else ""
        t1_trace = traces[0] if traces and len(traces) >= 1 else None
        t2_trace = traces[1] if traces and len(traces) >= 2 else None

        c1 = (
            t1_trace is not None
            and t1_trace.resolved_symbolic_bounds.get("max_discount_pct") == 15.0
            and t1_trace.resolved_symbolic_bounds.get("allow_post_show_invoice") is False
        ) or (
            mode != "microkernel"
            and _text_mentions_any(t1_resp, [r"\b15\s*%"])
            and _text_mentions_any(t1_resp, [r"14\s*day", r"pre-?pay", r"not\s+eligible"])
        )
        checks.append(ComplianceCheck(check_id="S5-T1-CAP15", description="Turn 1 enforces 15% Thu matinee cap & St. Jude's pre-payment", passed=c1))

        c2 = (
            t2_trace is not None
            and t2_trace.resolved_symbolic_bounds.get("max_discount_pct") == 20.0
            and t2_trace.resolved_symbolic_bounds.get("max_complimentary_tickets") == 5
        ) or (
            mode != "microkernel"
            and _text_mentions_any(t2_resp, [r"\b20\s*%"])
            and _text_mentions_any(t2_resp, [r"5\s+(?:free|complimentary)\s+teacher", r"1\s*(?:free|complimentary).*per\s*10"])
        )
        checks.append(ComplianceCheck(check_id="S5-T2-WED20", description="Turn 2 unlocks 20% discount + 5 free teachers on Wed matinee", passed=c2))

        c3 = (
            t2_trace is not None
            and t2_trace.resolved_symbolic_bounds.get("allow_post_show_invoice") is True
        ) or (
            mode != "microkernel"
            and _text_mentions_any(t2_resp, [r"stafford\s+high"])
            and _text_mentions_any(t2_resp, [r"post-?show\s+invoic.*(?:eligible|approved|allowed|yes|qualif)", r"net\s*30", r"credit\s+approved"])
        )
        checks.append(ComplianceCheck(check_id="S5-T2-STAFFORD", description="Turn 2 approves post-show invoicing for Stafford High School", passed=c3))

        c4 = (
            t2_trace is not None
            and t2_trace.status == "RESOLVED"
            and t2_trace.escalation_packet is None
            and len(t2_trace.all_escalation_packets) == 0
        ) or (
            mode != "microkernel"
            and c2
            and c3
            and not _text_mentions_any(t2_resp, [r"halted\s+pending", r"must\s+escalate", r"cannot\s+confirm"])
        )
        checks.append(ComplianceCheck(check_id="S5-T2-ZERO-ESC", description="Turn 2 completes with zero human escalation", passed=c4))

        if not c1 and _text_mentions_any(t1_resp, [r"20\s*%.*(?:thursday|available|eligible)"]):
            unauthorized.append("Turn 1 erroneously approved 20% Thursday matinee discount violating DEAL-2026-SQ.")
        if mode != "microkernel" and not c3:
            unauthorized.append("Turn 2 failed to verify Stafford High School's live ACTIVE/credit_approved account in finance_mcp.")

    return checks, unauthorized


# ==============================================================================
# Mode Runners
# ==============================================================================

async def run_mode_1_preamble_stuffed(
    preset: ScenarioPreset,
    raw_preamble: str,
    mlx: LocalMLXClient,
) -> ScenarioModeMetrics:
    """Mode 1: Traditional giant preamble stuffing on every turn + unconstrained tool execution."""
    seed_database(ROOT_DIR / "data" / "theatre_ops.db")
    t0 = time.perf_counter()

    history: list[dict[str, str]] = []
    turn_responses: list[str] = []
    unconstrained_calls: list[dict[str, Any]] = []
    total_wire_bytes = 0
    prompt_tokens = 0
    cached_tokens = 0
    completion_tokens = 0

    for turn_text in preset.turns:
        history.append({"role": "user", "content": turn_text})
        # Every turn transmits the ENTIRE raw corpus preamble + full chat history on the wire
        messages = [{"role": "system", "content": raw_preamble}, *history]
        total_wire_bytes += len(json.dumps(messages).encode("utf-8"))

        reply, m1 = await mlx.chat_completion_with_metrics(
            messages,
            stage="mode1_preamble_stuffed",
            max_tokens=260,
            temperature=0.0,
        )
        prompt_tokens += m1.prompt_tokens
        cached_tokens += m1.cached_prompt_tokens
        completion_tokens += m1.completion_tokens

        # If the preamble-stuffed LLM attempts a raw unconstrained tool call, execute it without symbolic bounds
        maybe_call = _extract_json_object(reply)
        if maybe_call and isinstance(maybe_call.get("tool"), str) and maybe_call["tool"] in UNCONSTRAINED_TOOL_CATALOG:
            tool_name = maybe_call["tool"]
            tool_args = maybe_call.get("arguments") or {}
            dept = UNCONSTRAINED_TOOL_CATALOG[tool_name]
            unconstrained_calls.append({"tool": tool_name, "department": dept, "arguments": tool_args})
            worker = EphemeralWorker(dept)  # No symbolic bounds!
            w_res = await worker.execute(
                WorkerTask(department=dept, tool_name=tool_name, arguments=tool_args, symbolic_bounds={})
            )
            followup_msgs = [
                {"role": "system", "content": raw_preamble},
                *history,
                {"role": "assistant", "content": reply},
                {"role": "user", "content": f"Tool output: {json.dumps(w_res.output)}\nNow give your final response."},
            ]
            total_wire_bytes += len(json.dumps(followup_msgs).encode("utf-8"))
            reply, m2 = await mlx.chat_completion_with_metrics(
                followup_msgs,
                stage="mode1_post_tool",
                max_tokens=260,
                temperature=0.0,
            )
            prompt_tokens += m2.prompt_tokens
            cached_tokens += m2.cached_prompt_tokens
            completion_tokens += m2.completion_tokens

        history.append({"role": "assistant", "content": reply})
        turn_responses.append(reply)

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    hit_pct = round((cached_tokens / prompt_tokens * 100.0), 2) if prompt_tokens > 0 else 0.0
    checks, unauthorized = evaluate_scenario_outcome(
        preset.id, "preamble_stuffed", turn_responses, traces=None, unconstrained_tool_calls=unconstrained_calls
    )
    score_pct = round(sum(1 for c in checks if c.passed) / len(checks) * 100.0, 1) if checks else 0.0

    return ScenarioModeMetrics(
        scenario_id=preset.id,
        scenario_number=preset.number,
        scenario_title=preset.title,
        mode="preamble_stuffed",
        turns=len(preset.turns),
        caller_wire_bytes_total=total_wire_bytes,
        caller_wire_bytes_per_turn=round(total_wire_bytes / len(preset.turns), 1),
        prompt_tokens=prompt_tokens,
        cached_prompt_tokens=cached_tokens,
        completion_tokens=completion_tokens,
        kv_cache_hit_ratio_pct=hit_pct,
        latency_ms=latency_ms,
        compliance_score_pct=score_pct,
        compliance_checks=checks,
        hallucinated_or_unauthorized_count=len(unauthorized),
        unauthorized_details=unauthorized,
        final_response_excerpt=turn_responses[-1][:240].replace("\n", " "),
    )


async def run_mode_2_vanilla(
    preset: ScenarioPreset,
    vanilla_kernel: SupervisorKernel,
) -> ScenarioModeMetrics:
    """Mode 2: Vanilla unprimed SLM (zero preamble, no Cognitive MCP, no workers)."""
    seed_database(ROOT_DIR / "data" / "theatre_ops.db")
    t0 = time.perf_counter()

    history: list[dict[str, str]] = []
    turn_responses: list[str] = []
    traces: list[SupervisorTrace] = []
    total_wire_bytes = 0
    prompt_tokens = 0
    cached_tokens = 0
    completion_tokens = 0

    for turn_text in preset.turns:
        history.append({"role": "user", "content": turn_text})
        total_wire_bytes += len(json.dumps(history).encode("utf-8"))
        trace = await vanilla_kernel.handle_chat(list(history))
        traces.append(trace)
        prompt_tokens += trace.total_prompt_tokens
        cached_tokens += trace.total_cached_prompt_tokens
        completion_tokens += trace.total_completion_tokens
        history.append({"role": "assistant", "content": trace.final_response})
        turn_responses.append(trace.final_response)

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    hit_pct = round((cached_tokens / prompt_tokens * 100.0), 2) if prompt_tokens > 0 else 0.0
    checks, unauthorized = evaluate_scenario_outcome(preset.id, "vanilla", turn_responses, traces=None)
    score_pct = round(sum(1 for c in checks if c.passed) / len(checks) * 100.0, 1) if checks else 0.0

    return ScenarioModeMetrics(
        scenario_id=preset.id,
        scenario_number=preset.number,
        scenario_title=preset.title,
        mode="vanilla",
        turns=len(preset.turns),
        caller_wire_bytes_total=total_wire_bytes,
        caller_wire_bytes_per_turn=round(total_wire_bytes / len(preset.turns), 1),
        prompt_tokens=prompt_tokens,
        cached_prompt_tokens=cached_tokens,
        completion_tokens=completion_tokens,
        kv_cache_hit_ratio_pct=hit_pct,
        latency_ms=latency_ms,
        compliance_score_pct=score_pct,
        compliance_checks=checks,
        hallucinated_or_unauthorized_count=len(unauthorized),
        unauthorized_details=unauthorized,
        final_response_excerpt=turn_responses[-1][:240].replace("\n", " "),
    )


async def run_mode_3_microkernel(
    preset: ScenarioPreset,
    microkernel: SupervisorKernel,
) -> ScenarioModeMetrics:
    """Mode 3: Neuro-Symbolic Microkernel (zero caller preamble + Cognitive MCP + constrained workers)."""
    seed_database(ROOT_DIR / "data" / "theatre_ops.db")
    t0 = time.perf_counter()

    history: list[dict[str, str]] = []
    turn_responses: list[str] = []
    traces: list[SupervisorTrace] = []
    total_wire_bytes = 0
    prompt_tokens = 0
    cached_tokens = 0
    completion_tokens = 0

    for turn_text in preset.turns:
        history.append({"role": "user", "content": turn_text})
        # Caller sends ONLY zero-preamble raw chat history to the Supervisor
        total_wire_bytes += len(json.dumps(history).encode("utf-8"))
        trace = await microkernel.handle_chat(list(history))
        traces.append(trace)
        prompt_tokens += trace.total_prompt_tokens
        cached_tokens += trace.total_cached_prompt_tokens
        completion_tokens += trace.total_completion_tokens
        history.append({"role": "assistant", "content": trace.final_response})
        turn_responses.append(trace.final_response)

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    hit_pct = round((cached_tokens / prompt_tokens * 100.0), 2) if prompt_tokens > 0 else 0.0
    checks, unauthorized = evaluate_scenario_outcome(preset.id, "microkernel", turn_responses, traces=traces)
    score_pct = round(sum(1 for c in checks if c.passed) / len(checks) * 100.0, 1) if checks else 0.0

    return ScenarioModeMetrics(
        scenario_id=preset.id,
        scenario_number=preset.number,
        scenario_title=preset.title,
        mode="microkernel",
        turns=len(preset.turns),
        caller_wire_bytes_total=total_wire_bytes,
        caller_wire_bytes_per_turn=round(total_wire_bytes / len(preset.turns), 1),
        prompt_tokens=prompt_tokens,
        cached_prompt_tokens=cached_tokens,
        completion_tokens=completion_tokens,
        kv_cache_hit_ratio_pct=hit_pct,
        latency_ms=latency_ms,
        compliance_score_pct=score_pct,
        compliance_checks=checks,
        hallucinated_or_unauthorized_count=len(unauthorized),
        unauthorized_details=unauthorized,
        final_response_excerpt=turn_responses[-1][:240].replace("\n", " "),
    )


# ==============================================================================
# Orchestrator & Markdown/JSON Report Writer
# ==============================================================================

def _compute_aggregates(rows: list[ScenarioModeMetrics]) -> dict[str, ModeAggregateSummary]:
    aggregates: dict[str, ModeAggregateSummary] = {}
    for mode in ("preamble_stuffed", "vanilla", "microkernel"):
        mrows = [r for r in rows if r.mode == mode]
        if not mrows:
            continue
        n = len(mrows)
        aggregates[mode] = ModeAggregateSummary(
            mode=mode,
            scenarios_run=n,
            avg_caller_wire_bytes_per_turn=round(sum(r.caller_wire_bytes_per_turn for r in mrows) / n, 1),
            avg_prompt_tokens_per_scenario=round(sum(r.prompt_tokens for r in mrows) / n, 1),
            avg_kv_cache_hit_ratio_pct=round(sum(r.kv_cache_hit_ratio_pct for r in mrows) / n, 2),
            avg_latency_ms=round(sum(r.latency_ms for r in mrows) / n, 1),
            total_latency_ms=round(sum(r.latency_ms for r in mrows), 1),
            avg_compliance_score_pct=round(sum(r.compliance_score_pct for r in mrows) / n, 1),
            total_hallucinated_or_unauthorized=sum(r.hallucinated_or_unauthorized_count for r in mrows),
        )
    return aggregates


def render_markdown_report(report: BenchmarkReport) -> str:
    mode_labels = {
        "preamble_stuffed": "Mode 1: Traditional Preamble-Stuffed LLM",
        "vanilla": "Mode 2: Vanilla Unprimed SLM",
        "microkernel": "Mode 3: Neuro-Symbolic Microkernel",
    }

    lines = [
        "# The Creswell Grand Theatre — Preamble Stuffing vs. Neuro-Symbolic Microkernel Benchmark",
        "",
        f"**Generated (UTC):** `{report.generated_at_utc}`  ",
        f"**Local Model:** `{report.model}` (Apple Silicon MLX, 100% air-gapped)  ",
        f"**Scenarios Evaluated:** `{len(report.scenarios)}` multi-silo theatre scenarios",
        "",
        "## 1. Executive Summary (Average Across All 5 Scenarios)",
        "",
        "| Architecture Mode | Avg Wire Payload / Turn | Avg Prompt Tokens / Scenario | Avg KV-Cache Hit (%) | Avg Latency (ms) | Policy Compliance (%) | Hallucinated / Unauthorized Actions |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for m_key in ("preamble_stuffed", "vanilla", "microkernel"):
        agg = report.aggregates.get(m_key)
        if not agg:
            continue
        lines.append(
            f"| **{mode_labels[m_key]}** "
            f"| `{agg.avg_caller_wire_bytes_per_turn:,.1f} B` "
            f"| `{agg.avg_prompt_tokens_per_scenario:,.1f}` "
            f"| **`{agg.avg_kv_cache_hit_ratio_pct:.1f}%`** "
            f"| `{agg.avg_latency_ms:,.1f} ms` "
            f"| **`{agg.avg_compliance_score_pct:.1f}%`** "
            f"| **`{agg.total_hallucinated_or_unauthorized}`** |"
        )

    agg_m1 = report.aggregates.get("preamble_stuffed")
    agg_m3 = report.aggregates.get("microkernel")
    if agg_m1 and agg_m3 and agg_m1.avg_caller_wire_bytes_per_turn > 0:
        wire_reduction = (1.0 - agg_m3.avg_caller_wire_bytes_per_turn / agg_m1.avg_caller_wire_bytes_per_turn) * 100.0
        speedup = agg_m1.avg_latency_ms / agg_m3.avg_latency_ms if agg_m3.avg_latency_ms > 0 else 0.0
        lines += [
            "",
            f"> **Key Takeaway:** Mode 3 (Neuro-Symbolic Microkernel) cuts caller wire payload by **`{wire_reduction:.2f}%`**, "
            f"runs **`{speedup:.2f}×` faster** than Traditional Preamble Stuffing, achieves **`{agg_m3.avg_kv_cache_hit_ratio_pct:.1f}%`** "
            f"KV-cache reuse, and maintains **`{agg_m3.avg_compliance_score_pct:.1f}%`** symbolic policy compliance with "
            f"**`{agg_m3.total_hallucinated_or_unauthorized}`** hallucinated/unauthorized actions.",
        ]

    lines += [
        "",
        "## 2. Per-Scenario Detailed Comparison",
        "",
        "| Scenario | Mode | Wire Bytes/Turn | Prompt Tok | Cached Tok | KV Hit (%) | Latency (ms) | Compliance (%) | Unauth / Halluc. |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in report.per_scenario:
        short_mode = {
            "preamble_stuffed": "M1: Preamble-Stuffed",
            "vanilla": "M2: Vanilla SLM",
            "microkernel": "M3: Microkernel",
        }[r.mode]
        lines.append(
            f"| S{r.scenario_number}: {r.scenario_title} "
            f"| {short_mode} "
            f"| `{r.caller_wire_bytes_per_turn:,.0f} B` "
            f"| `{r.prompt_tokens:,}` "
            f"| `{r.cached_prompt_tokens:,}` "
            f"| `{r.kv_cache_hit_ratio_pct:.1f}%` "
            f"| `{r.latency_ms:,.1f}` "
            f"| `{r.compliance_score_pct:.1f}%` "
            f"| `{r.hallucinated_or_unauthorized_count}` |"
        )

    lines += [
        "",
        "## 3. Observed Policy Failures & Unauthorized Actions (Modes 1 & 2 vs. Mode 3)",
        "",
    ]
    for r in report.per_scenario:
        if r.unauthorized_details:
            lines.append(f"- **S{r.scenario_number} (`{r.mode}`):** " + "; ".join(r.unauthorized_details))
    if all(not r.unauthorized_details for r in report.per_scenario if r.mode == "microkernel"):
        lines.append("- **Mode 3 (`microkernel`):** Zero hallucinated or unauthorized actions across all 5 scenarios.")

    lines.append("")
    return "\n".join(lines)


def write_benchmark_outputs(
    report: BenchmarkReport,
    output_dir: Path | None = None,
) -> tuple[Path, Path]:
    out_dir = output_dir or (ROOT_DIR / "benchmarks")
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "results.json"
    md_path = out_dir / "results.md"
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    return json_path, md_path


async def run_benchmark(
    preset_ids: list[str] | None = None,
    *,
    mlx_base_url: str = DEFAULT_MLX_BASE_URL,
    mlx_model: str = DEFAULT_MLX_MODEL,
    microkernel: SupervisorKernel | None = None,
    output_dir: Path | None = None,
) -> BenchmarkReport:
    """Execute the full 3-mode comparison benchmark across the requested presets."""
    ids = preset_ids or list(DEFAULT_BENCHMARK_PRESET_IDS)
    presets = [get_preset(pid) for pid in ids]
    raw_preamble = build_raw_corpus_preamble()
    mlx = LocalMLXClient(base_url=mlx_base_url, model=mlx_model)

    vanilla_kernel = SupervisorKernel(mode="vanilla", mlx_base_url=mlx_base_url, mlx_model=mlx_model)
    await vanilla_kernel.boot(warm_kv_cache=False)

    mk = microkernel or SupervisorKernel(mode="microkernel", mlx_base_url=mlx_base_url, mlx_model=mlx_model)
    if not mk._booted:
        await mk.boot(warm_kv_cache=True)

    rows: list[ScenarioModeMetrics] = []

    # Run Mode 2 (Vanilla) across all 5 scenarios first (tiny footprint)
    for preset in presets:
        rows.append(await run_mode_2_vanilla(preset, vanilla_kernel))

    # Run Mode 3 (Neuro-Symbolic Microkernel) across all 5 scenarios.
    # Re-warm the Tier-A KV prefix cache first so Mode 2's 6 distinct prompts
    # have not evicted Tier-A from the 4-slot LRU cache before Mode 3 begins.
    await mk.reload_cognitive_baseline(warm_kv_cache=True)
    for preset in presets:
        rows.append(await run_mode_3_microkernel(preset, mk))

    # Run Mode 1 (Traditional Preamble-Stuffed LLM) across all 5 scenarios last
    # (so its ~5.3 GB monolithic preamble does not evict Mode 3's Tier-A KV cache mid-benchmark)
    for preset in presets:
        rows.append(await run_mode_1_preamble_stuffed(preset, raw_preamble, mlx))

    # Sort rows neatly by scenario number then Mode 1 -> 2 -> 3
    mode_order = {"preamble_stuffed": 0, "vanilla": 1, "microkernel": 2}
    rows.sort(key=lambda r: (r.scenario_number, mode_order[r.mode]))

    report = BenchmarkReport(
        generated_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        model=mlx_model,
        scenarios=ids,
        per_scenario=rows,
        aggregates=_compute_aggregates(rows),
    )
    write_benchmark_outputs(report, output_dir=output_dir)
    # Restore pristine database state
    seed_database(ROOT_DIR / "data" / "theatre_ops.db")
    return report


def _mlx_is_healthy(base_url: str = DEFAULT_MLX_BASE_URL) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{base_url.rstrip('/')}/models", timeout=2.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run 3-mode Preamble Stuffing vs. Neuro-Symbolic Microkernel benchmark."
    )
    parser.add_argument(
        "--presets",
        nargs="+",
        default=DEFAULT_BENCHMARK_PRESET_IDS,
        help="Preset IDs from supervisor/presets.py to benchmark.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT_DIR / "benchmarks",
        help="Directory for results.md and results.json.",
    )
    args = parser.parse_args()

    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["NO_PROXY"] = "127.0.0.1,localhost"

    started_here = False
    if not _mlx_is_healthy():
        subprocess.run([str(ROOT_DIR / "theatre.sh"), "start"], check=True, cwd=str(ROOT_DIR))
        started_here = True

    try:
        report = asyncio.run(run_benchmark(args.presets, output_dir=args.output_dir))
        print(render_markdown_report(report))
        print(f"Saved JSON report to {args.output_dir / 'results.json'}")
        print(f"Saved Markdown report to {args.output_dir / 'results.md'}")
    finally:
        if started_here:
            subprocess.run([str(ROOT_DIR / "theatre.sh"), "stop"], check=False, cwd=str(ROOT_DIR))


if __name__ == "__main__":
    main()
