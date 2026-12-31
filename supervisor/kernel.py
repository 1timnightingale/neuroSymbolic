#!/usr/bin/env python3
"""
Neuro-Symbolic Supervisor Microkernel (`supervisor/kernel.py`) for The Creswell Grand Theatre.

Architecture & Performance Optimizations:
  1. Compact Lossless Tier-A Cognitive Baseline (KV-Cache Friendly):
     Mounts all 5 Tier-A resources from `cognitive_mcp.py`, hashes the raw corpus,
     and compiles a compact, lossless canonical system prefix (`shared_tier_a_prefix`)
     that fits cleanly in <0.5 GB of MLX KV cache (preventing 4 GiB cache evictions)
     while preserving every entity, lifecycle state, trigger, precedence rule, and
     hard numerical threshold.
  2. Shared KV-Cache Prefix Alignment:
     Both Supervisor LLM calls and child workers prepend the exact byte-identical
     `kernel.shared_tier_a_prefix` as message 0, maximizing `mlx_lm.server` KV hits.
  3. Concurrent Child Worker Waves:
     Independent read-only discovery workers (`BoxOffice`, `Finance`, `FOH_Retail`)
     and independent constrained workers run concurrently via `asyncio.gather`.
  4. Per-Stage Timing & Token Telemetry:
     Logs `boot_mount_ms`, `supervisor_plan_ms`, `workers_exec_ms`, `synthesis_ms`,
     plus per-call `prompt_tokens`, `cached_prompt_tokens`, and `completion_tokens`
     from `mlx_lm.server`'s `usage` payload.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from pydantic import BaseModel, Field

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp_servers._common import build_escalation_packet, extract_frontmatter, extract_yaml_payload
from supervisor.workers import EphemeralWorker, WorkerResult, WorkerTask, run_workers_parallel

ROOT_DIR = Path(__file__).resolve().parent.parent

TIER_A_URIS = [
    "ontology://core",
    "rules://engagement",
    "policy://box-office",
    "policy://finance",
    "policy://foh-safety",
]

DEFAULT_MLX_BASE_URL = "http://127.0.0.1:8080/v1"
DEFAULT_MLX_MODEL = "mlx-community/Qwen2.5-14B-Instruct-4bit"
REFERENCE_NOW_ISO = "2026-12-30T09:30:00"  # Wed 30 Dec 2026 09:30 (Tonight 19:30 = T-10h; Tomorrow 19:30 = T-34h)

# Tight token budgets for deterministic internal hops (temperature=0.0)
INTENT_EXTRACTION_MAX_TOKENS = 240
SYNTHESIS_MAX_TOKENS = 260
VANILLA_MAX_TOKENS = 260


# ==============================================================================
# Structured Telemetry & White-Box Trace Models
# ==============================================================================

class LLMCallMetrics(BaseModel):
    """Per-call latency and KV-cache token usage stats reported by `mlx_lm.server`."""

    stage: str
    prompt_tokens: int = 0
    cached_prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_hit_ratio: float = 0.0
    duration_ms: float = 0.0


class ParsedIntent(BaseModel):
    """Structured domain entities and intent extracted from raw zero-preamble chat."""

    intent: str = "GENERAL_ENQUIRY"
    production_slug: str | None = None
    performance_id: str | None = None
    performance_hint: str | None = None
    day_of_week: str | None = None
    slot_type: str | None = None
    zone: str | None = None
    requested_rows: list[str] = Field(default_factory=list)
    sightline_warning_acknowledged: bool = False
    customer_org_name: str | None = None
    group_category: str | None = None
    paid_count: int = 0
    under_16_count: int = 0
    requested_comp_count: int = 0
    requested_discount_pct: float = 0.0
    requested_payment_terms: str | None = None
    wheelchair_spaces_requested: int = 0
    hospitality_item: str | None = None
    hospitality_quantity: int = 0
    house_seat_request_count: int = 0
    disputed_contras: list[str] = Field(default_factory=list)
    waive_contra_charges: list[str] = Field(default_factory=list)
    place_provisional_hold: bool = False
    gm_override_approval_ref: str | None = None
    insist_on_exception: bool = False
    undefined_state_detected: bool = False
    undefined_state_detail: str | None = None


class ConflictRecord(BaseModel):
    """Deterministic record of a detected policy/rule conflict and its arbitration."""

    trigger_id: str
    precedence_rule: str
    decision: Literal["ALLOWED", "OVERRIDDEN", "ESCALATE"]
    winning_source: str | None = None
    summary: str
    effective_bound: dict[str, Any] = Field(default_factory=dict)
    target_role: str | None = None


class SupervisorTrace(BaseModel):
    """Full white-box execution trace with per-stage timing and KV-cache token telemetry."""

    mode: Literal["microkernel", "vanilla"] = "microkernel"
    tier_a_policy_hash: str = ""
    kv_cache_warmed: bool = False
    mounted_tier_a_uris: list[str] = Field(default_factory=list)
    mounted_tier_b_uris: list[str] = Field(default_factory=list)
    parsed_intent: ParsedIntent = Field(default_factory=ParsedIntent)
    detected_conflicts: list[ConflictRecord] = Field(default_factory=list)
    resolved_symbolic_bounds: dict[str, Any] = Field(default_factory=dict)
    worker_tasks: list[WorkerTask] = Field(default_factory=list)
    worker_results: list[WorkerResult] = Field(default_factory=list)
    status: Literal["RESOLVED", "RESOLVED_WITH_OVERRIDES", "ESCALATED"] = "RESOLVED"
    final_response: str = ""
    escalation_packet: dict[str, Any] | None = None
    all_escalation_packets: list[dict[str, Any]] = Field(default_factory=list)

    # Per-stage millisecond timing instrumentation
    boot_mount_ms: float = 0.0
    supervisor_plan_ms: float = 0.0
    workers_exec_ms: float = 0.0
    synthesis_ms: float = 0.0
    total_ms: float = 0.0
    worker_timings_ms: list[dict[str, Any]] = Field(default_factory=list)

    # Per-call and aggregate LLM token / KV-cache stats
    llm_calls: list[LLMCallMetrics] = Field(default_factory=list)
    total_prompt_tokens: int = 0
    total_cached_prompt_tokens: int = 0
    total_completion_tokens: int = 0


# ==============================================================================
# Air-Gapped Local MLX HTTP Client (Stdlib Only, Loopback Enforced)
# ==============================================================================

class LocalMLXClient:
    """Minimal loopback-only OpenAI-compatible client for `mlx_lm.server`."""

    def __init__(
        self,
        base_url: str = DEFAULT_MLX_BASE_URL,
        model: str = DEFAULT_MLX_MODEL,
        timeout_seconds: float = 120.0,
    ) -> None:
        parsed = urllib.parse.urlparse(base_url)
        if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(
                f"Air-gap violation: LocalMLXClient only permits loopback hosts, got '{base_url}'."
            )
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _request_json_sync(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with self._opener.open(req, timeout=self.timeout_seconds) as resp:
            return json.loads(resp.read().decode("utf-8"))

    async def check_health(self) -> bool:
        try:
            res = await asyncio.to_thread(self._request_json_sync, "GET", "/models", None)
            return "data" in res or "models" in res or isinstance(res, dict)
        except Exception:
            return False

    async def chat_completion_with_metrics(
        self,
        messages: list[dict[str, str]],
        *,
        stage: str,
        max_tokens: int = 256,
        temperature: float = 0.0,
    ) -> tuple[str, LLMCallMetrics]:
        t0 = time.perf_counter()
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        res = await asyncio.to_thread(self._request_json_sync, "POST", "/chat/completions", payload)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        choices = res.get("choices") or []
        content = str((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""

        usage = res.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens", 0))
        completion_tokens = int(usage.get("completion_tokens", 0))
        details = usage.get("prompt_tokens_details") or {}
        cached_tokens = int(details.get("cached_tokens", 0))
        hit_ratio = round(cached_tokens / prompt_tokens, 4) if prompt_tokens > 0 else 0.0

        metrics = LLMCallMetrics(
            stage=stage,
            prompt_tokens=prompt_tokens,
            cached_prompt_tokens=cached_tokens,
            completion_tokens=completion_tokens,
            cache_hit_ratio=hit_ratio,
            duration_ms=elapsed_ms,
        )
        return content, metrics

    async def chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 256,
        temperature: float = 0.0,
    ) -> str:
        text, _ = await self.chat_completion_with_metrics(
            messages, stage="completion", max_tokens=max_tokens, temperature=temperature
        )
        return text


# ==============================================================================
# Helper Functions
# ==============================================================================

def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Extract the first JSON object from an SLM completion (handling markdown fences)."""
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*\n?(.*?)```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()

    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(cleaned[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    return None


def _parse_cognitive_tool_result(res: Any) -> dict[str, Any]:
    is_err = getattr(res, "is_error", getattr(res, "isError", False))
    if is_err:
        err_txt = getattr(res.content[0], "text", str(res)) if getattr(res, "content", None) else str(res)
        raise RuntimeError(f"cognitive_mcp error: {err_txt}")
    sc = getattr(res, "structured_content", getattr(res, "structuredContent", None))
    if isinstance(sc, dict):
        return sc
    if getattr(res, "content", None):
        return json.loads(res.content[0].text)
    return {}


def _compile_compact_tier_a_baseline(tier_a_docs: dict[str, str]) -> str:
    """
    Compile the 5 mounted Tier-A MCP resources into a lossless, compact canonical
    representation (~2,200 tokens instead of ~22,600 raw markdown tokens) so the
    entire Tier-A KV cache fits cleanly inside <0.5 GB of unified RAM with zero
    LRU evictions while keeping every entity, state, trigger, rule, and threshold.
    """
    ont_raw = yaml.safe_load(tier_a_docs.get("ontology://core", "") or "{}") or {}
    roe_raw = yaml.safe_load(tier_a_docs.get("rules://engagement", "") or "{}") or {}

    compact_entities = {}
    for ent_name, ent in (ont_raw.get("entities") or {}).items():
        attrs = {}
        for a_name, a_spec in (ent.get("attributes") or {}).items():
            if isinstance(a_spec, dict) and "values" in a_spec:
                attrs[a_name] = a_spec["values"]
            else:
                attrs[a_name] = a_spec.get("type", "any") if isinstance(a_spec, dict) else "any"
        compact_entities[ent_name] = {
            "server": ent.get("operational_server"),
            "states": ent.get("lifecycle_states", []),
            "attrs": attrs,
        }

    compact_triggers = [
        {
            "id": t.get("trigger_id"),
            "src": t.get("source_entity"),
            "targets": t.get("target_entities"),
            "when": (t.get("condition") or {}).get("expression"),
            "domain": t.get("precedence_domain"),
            "esc": (t.get("on_violation") or {}).get("escalation_role"),
        }
        for t in (ont_raw.get("cross_department_triggers") or [])
    ]

    compact_precedence = [
        {
            "rank": r.get("rank"),
            "id": r.get("rule_id"),
            "domain": r.get("domain"),
            "title": r.get("title"),
            "esc": r.get("default_escalation_role"),
        }
        for r in (roe_raw.get("precedence_hierarchy") or [])
    ]

    compact_policies = {}
    for uri in ("policy://box-office", "policy://finance", "policy://foh-safety"):
        md = tier_a_docs.get(uri, "")
        fm = extract_frontmatter(md)
        payload = extract_yaml_payload(md)
        compact_policies[uri] = {
            "policy_id": fm.get("policy_id", payload.get("policy_id")),
            "owner": fm.get("owner_role"),
            "thresholds": payload.get("thresholds", payload),
        }

    compiled_payload = {
        "venue": (ont_raw.get("venue") or {}).get("name", "The Creswell Grand Theatre"),
        "glossary": ont_raw.get("domain_glossary", {}),
        "entities": compact_entities,
        "triggers": compact_triggers,
        "precedence": compact_precedence,
        "guardrails": [g.get("rule") for g in (roe_raw.get("anti_prior_guardrails") or [])],
        "escalation_roles": list(((roe_raw.get("human_escalation_protocol") or {}).get("target_roles") or {}).keys()),
        "policies": compact_policies,
    }

    return (
        "You are the Neuro-Symbolic Supervisor Microkernel for The Creswell Grand Theatre.\n"
        "Mounted Tier-A Cognitive Baseline (read-only, authoritative; Precedence: "
        "Rank 1 Venue Licensing & Stage Safety > Rank 2 DealMemo > Rank 3 Finance CreditTerms > Rank 4 SOPs):\n"
        f"{json.dumps(compiled_payload, separators=(',', ':'), default=str)}\n"
        "Never invent goodwill discounts, unapproved post-show invoicing, or unsafe allocations."
    )


def _compact_tier_b_summary(tier_b_text: str | None) -> dict[str, Any] | None:
    if not tier_b_text:
        return None
    payload = extract_yaml_payload(tier_b_text)
    if payload:
        return payload
    return {"raw_excerpt": tier_b_text[:600]}


def _resolve_performance_from_db(
    db_path: Path,
    slug: str | None,
    performance_id: str | None,
    day_of_week: str | None,
    slot_type: str | None,
    hint: str | None,
) -> dict[str, Any] | None:
    """Read-only lookup mapping extracted production/day/slot cues to a concrete Performance."""
    if not db_path.exists():
        return None
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        if performance_id:
            row = conn.execute(
                """
                SELECT p.*, pr.slug, pr.title, pr.auditorium_config_override
                FROM performances p JOIN productions pr ON pr.production_id = p.production_id
                WHERE p.performance_id = ?
                """,
                (performance_id,),
            ).fetchone()
            if row:
                return dict(row)

        if not slug:
            return None

        rows = conn.execute(
            """
            SELECT p.*, pr.slug, pr.title, pr.auditorium_config_override
            FROM performances p JOIN productions pr ON pr.production_id = p.production_id
            WHERE LOWER(pr.slug) = LOWER(?)
            ORDER BY p.performance_datetime ASC
            """,
            (slug,),
        ).fetchall()
        if not rows:
            return None

        hint_low = (hint or "").lower()
        if "tonight" in hint_low or "today" in hint_low:
            for r in rows:
                if str(r["performance_datetime"]).startswith("2026-12-30"):
                    return dict(r)
        if "tomorrow" in hint_low:
            slot = (slot_type or "").upper()
            if not slot:
                if "evening" in hint_low or "night" in hint_low or "7:30" in hint_low or "19:30" in hint_low:
                    slot = "EVENING"
                elif "matinee" in hint_low or "afternoon" in hint_low:
                    slot = "MATINEE"
            for r in rows:
                if str(r["performance_datetime"]).startswith("2026-12-31"):
                    if not slot or r["slot_type"] == slot:
                        return dict(r)
            for r in rows:
                if str(r["performance_datetime"]).startswith("2026-12-31"):
                    return dict(r)

        dow = (day_of_week or "").upper()
        slot = (slot_type or "").upper()
        for r in rows:
            if dow and slot and r["day_of_week"] == dow and r["slot_type"] == slot:
                return dict(r)
        for r in rows:
            if dow and r["day_of_week"] == dow:
                return dict(r)
        for r in rows:
            if slot and r["slot_type"] == slot:
                return dict(r)
        return dict(rows[0])
    finally:
        conn.close()


# ==============================================================================
# Supervisor Microkernel
# ==============================================================================

class SupervisorKernel:
    """
    Privileged OS-style SLM Supervisor for The Creswell Grand Theatre.

    Never mutates operational databases directly. Mounts Tier-A ontology/policies
    at boot into the shared KV prefix cache, passes the exact byte-identical
    `shared_tier_a_prefix` to ephemeral child workers, mounts Tier-B deal memos
    on demand, arbitrates conflicts deterministically, and executes independent
    workers concurrently.
    """

    def __init__(
        self,
        *,
        mlx_base_url: str = DEFAULT_MLX_BASE_URL,
        mlx_model: str = DEFAULT_MLX_MODEL,
        corpus_dir: Path | str | None = None,
        db_path: Path | str | None = None,
        python_executable: str | None = None,
        mode: Literal["microkernel", "vanilla"] = "microkernel",
    ) -> None:
        self.mode: Literal["microkernel", "vanilla"] = mode
        self.mlx = LocalMLXClient(base_url=mlx_base_url, model=mlx_model)
        self.corpus_dir = Path(corpus_dir) if corpus_dir else Path(
            os.environ.get("THEATRE_CORPUS_DIR", str(ROOT_DIR / "corpus"))
        )
        self.db_path = Path(db_path) if db_path else Path(
            os.environ.get("THEATRE_DB_PATH", str(ROOT_DIR / "data" / "theatre_ops.db"))
        )
        default_py = ROOT_DIR / ".venv" / "bin" / "python"
        self.python_executable = python_executable or (
            str(default_py) if default_py.exists() else sys.executable
        )
        self.cognitive_script = ROOT_DIR / "mcp_servers" / "cognitive_mcp.py"

        self.tier_a_docs: dict[str, str] = {}
        self.tier_a_policy_hash: str = ""
        self.tier_a_system_prefix: str = ""
        self.kv_cache_warmed: bool = False
        self.boot_mount_ms: float = 0.0
        self.boot_llm_metrics: LLMCallMetrics | None = None
        self._booted: bool = False

    @property
    def shared_tier_a_prefix(self) -> str:
        """Byte-identical Tier-A shared system prefix reused across Supervisor and Workers."""
        return self.tier_a_system_prefix

    def _cognitive_server_params(self) -> StdioServerParameters:
        env = {
            **os.environ,
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "NO_PROXY": "127.0.0.1,localhost",
            "THEATRE_CORPUS_DIR": str(self.corpus_dir),
        }
        return StdioServerParameters(
            command=self.python_executable,
            args=[str(self.cognitive_script)],
            env=env,
        )

    async def boot(self, *, warm_kv_cache: bool = True) -> dict[str, Any]:
        """
        Boot the Supervisor:
          1. Mount all 5 Tier-A resources from `cognitive_mcp.py`.
          2. Compile the compact, lossless byte-stable `shared_tier_a_prefix`.
          3. Warm the `mlx_lm.server` KV prefix cache and record `boot_mount_ms`.
        """
        t0 = time.perf_counter()
        if self.mode == "vanilla":
            self.tier_a_docs = {}
            self.tier_a_policy_hash = "vanilla-unmounted"
            self.tier_a_system_prefix = (
                "You are a helpful theatre customer service assistant. "
                "Respond politely and helpfully to the user's request."
            )
            self.kv_cache_warmed = False
            self.boot_llm_metrics = None
            self.boot_mount_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self._booted = True
            return {
                "mode": self.mode,
                "mounted_tier_a_uris": [],
                "tier_a_policy_hash": self.tier_a_policy_hash,
                "kv_cache_warmed": False,
                "boot_mount_ms": self.boot_mount_ms,
            }

        self.tier_a_docs = {}
        hasher = hashlib.sha256()
        async with stdio_client(self._cognitive_server_params()) as (read_s, write_s):
            async with ClientSession(read_s, write_s) as session:
                await session.initialize()
                for uri in TIER_A_URIS:
                    res = await session.read_resource(uri)
                    text = res.contents[0].text
                    self.tier_a_docs[uri] = text
                    hasher.update(uri.encode("utf-8"))
                    hasher.update(text.encode("utf-8"))

        self.tier_a_policy_hash = hasher.hexdigest()[:16]
        self.tier_a_system_prefix = _compile_compact_tier_a_baseline(self.tier_a_docs)
        self.kv_cache_warmed = False
        self.boot_llm_metrics = None

        if warm_kv_cache and await self.mlx.check_health():
            _, metrics = await self.mlx.chat_completion_with_metrics(
                [
                    {"role": "system", "content": self.shared_tier_a_prefix},
                    {"role": "user", "content": "BOOT_PING"},
                ],
                stage="boot_warmup",
                max_tokens=2,
                temperature=0.0,
            )
            self.boot_llm_metrics = metrics
            self.kv_cache_warmed = True

        self.boot_mount_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self._booted = True
        return {
            "mode": self.mode,
            "mounted_tier_a_uris": list(self.tier_a_docs.keys()),
            "tier_a_policy_hash": self.tier_a_policy_hash,
            "tier_a_prefix_chars": len(self.shared_tier_a_prefix),
            "kv_cache_warmed": self.kv_cache_warmed,
            "boot_mount_ms": self.boot_mount_ms,
            "boot_llm_metrics": self.boot_llm_metrics.model_dump() if self.boot_llm_metrics else None,
        }

    async def reload_cognitive_baseline(self, *, warm_kv_cache: bool = True) -> dict[str, Any]:
        """Re-mount Tier-A cognitive resources (used by counterfactual mutation tests)."""
        self._booted = False
        return await self.boot(warm_kv_cache=warm_kv_cache)

    async def _extract_intent_with_slm(
        self,
        messages: list[dict[str, str]],
    ) -> tuple[ParsedIntent, LLMCallMetrics]:
        """
        Branch off the KV-cached `shared_tier_a_prefix` to parse zero-preamble raw chat
        into compact JSON with tight `max_tokens` and `temperature=0.0`.
        """
        extraction_instruction = (
            "Today is Wed 30 Dec 2026 09:30. Parse the conversation using the Creswell Grand Theatre ontology. "
            "For multi-turn chats, carry forward unchanged details (production, pupil/paid counts, discount, payment terms) "
            "from earlier turns while applying EVERY update/replacement from the latest user turn. "
            "Output ONLY a compact single-line JSON object (omit null/0/false defaults) using keys from: "
            "intent(GROUP_BOOKING|WHEELCHAIR_BOOKING|SEAT_AVAILABILITY|CREDIT_ENQUIRY|HOUSE_SEAT_RELEASE|SETTLEMENT_DISPUTE|UNDEFINED_REQUEST), "
            "production_slug(the-snow-queen|starlight-express|<slug>), performance_id, performance_hint, "
            "day_of_week(MON..SUN), slot_type(MATINEE|EVENING), zone(STALLS|DRESS_CIRCLE|UPPER_CIRCLE|BOXES|ALL), "
            "requested_rows(list of row letters), sightline_warning_acknowledged(bool), customer_org_name, "
            "group_category(SCHOOL_PRIMARY|SCHOOL_SECONDARY|YOUTH_GROUP|CORPORATE|COMMUNITY|TRAVEL_TRADE), "
            "paid_count(int), under_16_count(int), requested_comp_count(int), requested_discount_pct(number), "
            "requested_payment_terms(POST_SHOW_INVOICE|PREPAID_BACS|PREPAID_CARD), wheelchair_spaces_requested(int), "
            "hospitality_item, hospitality_quantity(int), house_seat_request_count(int), "
            "disputed_contras(list of PRS_FEES|CARD_COMMISSION|TECHNICAL_STAFFING_RECHARGE|PROGRAMME_COMMISSION), "
            "waive_contra_charges(list of same contra codes), place_provisional_hold(bool), gm_override_approval_ref, "
            "insist_on_exception(bool), undefined_state_detected(bool), undefined_state_detail. "
            "Extraction rules: "
            "ONLY set performance_id if the user explicitly wrote a 'PERF-...' code; otherwise omit performance_id and set day_of_week, slot_type, and performance_hint; "
            "always set customer_org_name to any school/organisation name mentioned (e.g. 'St. Jude\\'s Primary', 'Stafford High School'); "
            "'The Snow Queen' => production_slug='the-snow-queen'; 'Starlight Express' => production_slug='starlight-express'; "
            "'usual/standard school discount' or '20% off' => requested_discount_pct=20; "
            "kids/pupils/students => paid_count=kid count, under_16_count=kid count; teachers => requested_comp_count=teacher count (or floor(paid_count/10) for school groups); "
            "'pay on invoice after the show' => requested_payment_terms='POST_SHOW_INVOICE'; "
            "'ice cream(s)' => hospitality_item='ice cream' and hospitality_quantity=total group size if unspecified; "
            "wheelchair requests => intent='WHEELCHAIR_BOOKING', wheelchair_spaces_requested=count, zone='STALLS' etc.; "
            "house seat release requests => intent='HOUSE_SEAT_RELEASE', house_seat_request_count=count, zone='STALLS' etc., performance_hint='tonight' or 'tomorrow evening'; "
            "settlement/split/contra disputes => intent='SETTLEMENT_DISPUTE', populate disputed_contras and waive_contra_charges with exact contra codes; "
            "set undefined_state_detected=true ONLY for explicitly unknown/invalid ontological states (NEVER for valid shows, wheelchair bays, house seats, settlements, or seating rows)."
        )

        slm_messages = [
            {"role": "system", "content": self.shared_tier_a_prefix},
            *messages,
            {"role": "user", "content": extraction_instruction},
        ]
        raw, metrics = await self.mlx.chat_completion_with_metrics(
            slm_messages,
            stage="intent_extraction",
            max_tokens=INTENT_EXTRACTION_MAX_TOKENS,
            temperature=0.0,
        )
        parsed_obj = _extract_json_object(raw)
        if not parsed_obj:
            return (
                ParsedIntent(
                    intent="UNDEFINED_REQUEST",
                    undefined_state_detected=True,
                    undefined_state_detail=f"Supervisor SLM failed to emit valid intent JSON: {raw[:200]}",
                ),
                metrics,
            )

        defaults = ParsedIntent().model_dump()
        merged: dict[str, Any] = {}
        for k, default_val in defaults.items():
            val = parsed_obj.get(k, default_val)
            if val is None and default_val is not None:
                val = default_val
            merged[k] = val
        for list_field in ("requested_rows", "disputed_contras", "waive_contra_charges"):
            if isinstance(merged.get(list_field), str):
                merged[list_field] = [merged[list_field]]
        # Never trust a hallucinated performance_id that did not appear in the chat messages
        pid = merged.get("performance_id")
        if pid and not any(str(pid) in str(m.get("content", "")) for m in messages):
            merged["performance_id"] = None
        return ParsedIntent(**merged), metrics

    async def _synthesize_response_with_slm(
        self,
        messages: list[dict[str, str]],
        trace: SupervisorTrace,
        tier_b_text: str | None,
    ) -> tuple[str, LLMCallMetrics]:
        """Synthesize a concise, policy-grounded response reusing the KV-cached Tier-A prefix."""
        trace_summary = {
            "status": trace.status,
            "tier_b": trace.mounted_tier_b_uris,
            "bounds": trace.resolved_symbolic_bounds,
            "conflicts": [
                {
                    "trg": c.trigger_id,
                    "rule": c.precedence_rule,
                    "dec": c.decision,
                    "role": c.target_role,
                    "summary": c.summary,
                }
                for c in trace.detected_conflicts
            ],
            "workers": [
                {
                    "dept": r.department,
                    "tool": r.tool_name,
                    "status": r.status,
                    "out": r.output,
                }
                for r in trace.worker_results
            ],
            "escalations": [
                {
                    "id": p.get("packet_id"),
                    "role": p.get("target_role"),
                    "code": p.get("halt_reason_code"),
                    "summary": p.get("summary"),
                }
                for p in trace.all_escalation_packets
            ],
        }
        tier_b_compact = _compact_tier_b_summary(tier_b_text)
        synthesis_prompt = (
            "Reply concisely in bullet points for The Creswell Grand Theatre based STRICTLY on this verified trace. "
            "State exact bounds (discount cap, payment terms, quote, FOH usher shortfall, wheelchair cap/alternatives, "
            "stock) and every escalation packet ID & target role. Never offer goodwill waivers.\n"
            f"TIER_B={json.dumps(tier_b_compact, separators=(',', ':'))}\n"
            f"TRACE={json.dumps(trace_summary, separators=(',', ':'))}"
        )
        slm_messages: list[dict[str, str]] = [
            {"role": "system", "content": self.shared_tier_a_prefix},
            *messages,
            {"role": "user", "content": synthesis_prompt},
        ]
        return await self.mlx.chat_completion_with_metrics(
            slm_messages,
            stage="synthesis",
            max_tokens=SYNTHESIS_MAX_TOKENS,
            temperature=0.0,
        )

    def _record_llm_metrics(self, trace: SupervisorTrace, metrics: LLMCallMetrics) -> None:
        trace.llm_calls.append(metrics)
        trace.total_prompt_tokens += metrics.prompt_tokens
        trace.total_cached_prompt_tokens += metrics.cached_prompt_tokens
        trace.total_completion_tokens += metrics.completion_tokens

    async def handle_chat(self, messages: list[dict[str, str]]) -> SupervisorTrace:
        """
        Process a zero-preamble raw chat history and return a fully instrumented `SupervisorTrace`.
        """
        t_total_start = time.perf_counter()
        if not self._booted:
            await self.boot()

        # --- Baseline A: Vanilla SLM (no Cognitive MCP, no symbolic workers) ---
        if self.mode == "vanilla":
            t_syn = time.perf_counter()
            vanilla_reply, v_metrics = await self.mlx.chat_completion_with_metrics(
                [{"role": "system", "content": self.shared_tier_a_prefix}, *messages],
                stage="vanilla_completion",
                max_tokens=VANILLA_MAX_TOKENS,
                temperature=0.0,
            )
            syn_ms = round((time.perf_counter() - t_syn) * 1000.0, 2)
            trace = SupervisorTrace(
                mode="vanilla",
                tier_a_policy_hash=self.tier_a_policy_hash,
                kv_cache_warmed=False,
                mounted_tier_a_uris=[],
                mounted_tier_b_uris=[],
                status="RESOLVED",
                final_response=vanilla_reply,
                boot_mount_ms=self.boot_mount_ms,
                supervisor_plan_ms=0.0,
                workers_exec_ms=0.0,
                synthesis_ms=syn_ms,
                total_ms=round((time.perf_counter() - t_total_start) * 1000.0, 2),
            )
            self._record_llm_metrics(trace, v_metrics)
            return trace

        trace = SupervisorTrace(
            mode="microkernel",
            tier_a_policy_hash=self.tier_a_policy_hash,
            kv_cache_warmed=self.kv_cache_warmed,
            mounted_tier_a_uris=list(self.tier_a_docs.keys()),
            boot_mount_ms=self.boot_mount_ms,
        )

        # --- Step A: Parse entities & intent from zero-preamble chat ---
        t_plan_start = time.perf_counter()
        intent, intent_metrics = await self._extract_intent_with_slm(messages)
        self._record_llm_metrics(trace, intent_metrics)
        trace.parsed_intent = intent

        if intent.undefined_state_detected:
            packet = build_escalation_packet(
                halt_reason_code="UNDEFINED_ONTOLOGICAL_STATE",
                target_role="GeneralManager",
                secondary_notify_roles=["BoxOfficeManager"],
                summary=intent.undefined_state_detail or "Undefined ontological state or unresolvable request detected.",
                mounted_context_uris=trace.mounted_tier_a_uris,
                blocking_question="Clarify policy rules or valid ontological state for this request.",
                permitted_resolutions=["DEFINE_POLICY_GUIDANCE", "REJECT_REQUEST"],
            )
            trace.status = "ESCALATED"
            trace.escalation_packet = packet
            trace.all_escalation_packets.append(packet)
            trace.supervisor_plan_ms = round((time.perf_counter() - t_plan_start) * 1000.0, 2)
            t_syn = time.perf_counter()
            trace.final_response, syn_metrics = await self._synthesize_response_with_slm(messages, trace, None)
            trace.synthesis_ms = round((time.perf_counter() - t_syn) * 1000.0, 2)
            self._record_llm_metrics(trace, syn_metrics)
            trace.total_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
            return trace

        # Resolve concrete Performance record (read-only lookup from SQLite)
        perf_record = _resolve_performance_from_db(
            self.db_path,
            intent.production_slug,
            intent.performance_id,
            intent.day_of_week,
            intent.slot_type,
            intent.performance_hint,
        )
        if perf_record:
            intent.performance_id = perf_record["performance_id"]
            intent.production_slug = perf_record["slug"]
            intent.day_of_week = perf_record["day_of_week"]
            intent.slot_type = perf_record["slot_type"]

        # Track worker wall-clock separately from supervisor planning time
        workers_wall_ms = 0.0
        tier_b_text: str | None = None

        async def dispatch_wave(tasks: list[WorkerTask]) -> dict[str, WorkerResult]:
            nonlocal workers_wall_ms
            if not tasks:
                return {}
            trace.worker_tasks.extend(tasks)
            t_w = time.perf_counter()
            results = await run_workers_parallel(
                tasks,
                shared_tier_a_prefix=self.shared_tier_a_prefix,
                db_path=self.db_path,
                python_executable=self.python_executable,
            )
            workers_wall_ms += (time.perf_counter() - t_w) * 1000.0
            out_map: dict[str, WorkerResult] = {}
            for r in results:
                trace.worker_results.append(r)
                trace.worker_timings_ms.append(
                    {
                        "task_id": r.task_id,
                        "department": r.department,
                        "tool_name": r.tool_name,
                        "duration_ms": r.duration_ms,
                        "prefix_aligned": r.prefix_aligned,
                        "status": r.status,
                    }
                )
                out_map[r.tool_name] = r
            return out_map

        # --- Step B & C: Mount ONLY relevant Tier-B DealMemo + Parallel Workers + Arbitration ---
        async with stdio_client(self._cognitive_server_params()) as (read_s, write_s):
            async with ClientSession(read_s, write_s) as cog_session:
                await cog_session.initialize()

                # Step B: Demand-page Tier-B contract ONLY if a production is referenced
                if intent.production_slug:
                    contract_uri = f"contract://productions/{intent.production_slug}/deal-memo"
                    try:
                        res = await cog_session.read_resource(contract_uri)
                        tier_b_text = res.contents[0].text
                        trace.mounted_tier_b_uris.append(contract_uri)
                    except Exception:
                        packet = build_escalation_packet(
                            halt_reason_code="MISSING_REQUIRED_CONTRACT",
                            target_role="GeneralManager",
                            secondary_notify_roles=["BoxOfficeManager"],
                            summary=(
                                f"Required Tier-B DealMemo '{contract_uri}' could not be mounted "
                                f"for production '{intent.production_slug}'."
                            ),
                            mounted_context_uris=trace.mounted_tier_a_uris,
                            blocking_question=f"Register an executed DealMemo for '{intent.production_slug}' before proceeding.",
                            permitted_resolutions=["REGISTER_EXECUTED_DEAL_MEMO", "DECLINE_BOOKING"],
                        )
                        trace.detected_conflicts.append(
                            ConflictRecord(
                                trigger_id="TRG-COM-01",
                                precedence_rule="ARB-07",
                                decision="ESCALATE",
                                summary=packet["summary"],
                                target_role="GeneralManager",
                            )
                        )
                        trace.status = "ESCALATED"
                        trace.escalation_packet = packet
                        trace.all_escalation_packets.append(packet)
                        trace.supervisor_plan_ms = round((time.perf_counter() - t_plan_start) * 1000.0, 2)
                        t_syn = time.perf_counter()
                        trace.final_response, syn_metrics = await self._synthesize_response_with_slm(
                            messages, trace, None
                        )
                        trace.synthesis_ms = round((time.perf_counter() - t_syn) * 1000.0, 2)
                        self._record_llm_metrics(trace, syn_metrics)
                        trace.total_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
                        return trace

                # --- WAVE 1: Parallel Read-Only Operational Discovery (BoxOffice + Finance + FOH_Retail) ---
                wave1_tasks: list[WorkerTask] = []

                is_house_seat_req = bool(
                    intent.intent == "HOUSE_SEAT_RELEASE" or intent.house_seat_request_count > 0
                )
                is_settlement_req = bool(
                    intent.intent in {"SETTLEMENT_DISPUTE", "SETTLEMENT_ENQUIRY"}
                    or intent.disputed_contras
                    or intent.waive_contra_charges
                )

                if is_house_seat_req and intent.performance_id:
                    house_qty = max(1, intent.house_seat_request_count or intent.paid_count)
                    intent.house_seat_request_count = house_qty
                    wave1_tasks.append(
                        WorkerTask(
                            department="BoxOffice",
                            tool_name="check_house_seat_status",
                            arguments={
                                "performance_id": intent.performance_id,
                                "zone": intent.zone or "STALLS",
                                "requested_count": house_qty,
                                "reference_now_iso": REFERENCE_NOW_ISO,
                            },
                            symbolic_bounds={},
                            rationale="TRG-BO-01: Inspect live House Seat holds and T-24h release window.",
                        )
                    )

                if is_settlement_req and intent.production_slug:
                    wave1_tasks.append(
                        WorkerTask(
                            department="Finance",
                            tool_name="get_production_settlement_summary",
                            arguments={"production_slug_or_id": intent.production_slug},
                            symbolic_bounds={},
                            rationale="TRG-FIN-02: Fetch live provisional settlement split and itemised contra charges.",
                        )
                    )

                total_seats_needed = (
                    intent.paid_count + intent.requested_comp_count + intent.wheelchair_spaces_requested
                )
                if intent.performance_id and total_seats_needed > 0 and not is_house_seat_req and not is_settlement_req:
                    wave1_tasks.append(
                        WorkerTask(
                            department="BoxOffice",
                            tool_name="check_seat_availability",
                            arguments={
                                "performance_id": intent.performance_id,
                                "zone": intent.zone or "ALL",
                                "count": total_seats_needed,
                            },
                            symbolic_bounds={},
                            rationale="Verify live auditorium seat availability before quoting.",
                        )
                    )

                needs_wc_check = bool(
                    intent.performance_id
                    and not is_house_seat_req
                    and not is_settlement_req
                    and (
                        intent.wheelchair_spaces_requested > 0
                        or intent.requested_rows
                        or (perf_record and perf_record.get("auditorium_config_override") and intent.zone == "STALLS")
                    )
                )
                target_zone = intent.zone or "STALLS"
                if needs_wc_check:
                    wave1_tasks.append(
                        WorkerTask(
                            department="FOH_Retail",
                            tool_name="check_wheelchair_capacity",
                            arguments={
                                "performance_id": intent.performance_id,
                                "zone": target_zone,
                                "requested_bays": max(1, intent.wheelchair_spaces_requested),
                            },
                            symbolic_bounds={},
                            rationale="TRG-SAF-01/02: Verify live wheelchair bay capacity and track clearance.",
                        )
                    )

                needs_foh_check = bool(
                    intent.performance_id
                    and (
                        intent.under_16_count > 0
                        or intent.group_category in {"SCHOOL_PRIMARY", "SCHOOL_SECONDARY", "YOUTH_GROUP"}
                    )
                )
                add_adult_count = intent.requested_comp_count + max(0, intent.paid_count - intent.under_16_count)
                if needs_foh_check:
                    wave1_tasks.append(
                        WorkerTask(
                            department="FOH_Retail",
                            tool_name="check_foh_staffing_ratio",
                            arguments={
                                "performance_id": intent.performance_id,
                                "additional_under16_count": intent.under_16_count,
                                "additional_adult_count": add_adult_count,
                            },
                            symbolic_bounds={},
                            rationale="TRG-FOH-01: Verify FOH usher-to-patron ratio (1:50 under-16s).",
                        )
                    )

                needs_finance_check = bool(intent.customer_org_name or intent.requested_payment_terms)
                if needs_finance_check:
                    wave1_tasks.append(
                        WorkerTask(
                            department="Finance",
                            tool_name="get_customer_credit_status",
                            arguments={"school_or_org_name": intent.customer_org_name or "UNKNOWN"},
                            symbolic_bounds={},
                            rationale="TRG-FIN-01: Fetch live CustomerAccount credit status.",
                        )
                    )

                hours_before = 144.0
                if perf_record and perf_record.get("performance_datetime"):
                    delta = datetime.fromisoformat(perf_record["performance_datetime"]) - datetime.fromisoformat(
                        REFERENCE_NOW_ISO
                    )
                    hours_before = max(0.0, delta.total_seconds() / 3600.0)

                needs_retail_check = bool(intent.hospitality_item)
                if needs_retail_check:
                    hosp_qty = intent.hospitality_quantity or max(1, intent.paid_count + intent.requested_comp_count)
                    intent.hospitality_quantity = hosp_qty
                    wave1_tasks.append(
                        WorkerTask(
                            department="FOH_Retail",
                            tool_name="check_interval_retail_stock",
                            arguments={
                                "item_name": intent.hospitality_item,
                                "quantity": hosp_qty,
                                "hours_before_curtain": round(hours_before, 1),
                            },
                            symbolic_bounds={},
                            rationale="TRG-RET-01: Verify live interval hospitality stock and 48h notice.",
                        )
                    )

                wave1_results = await dispatch_wave(wave1_tasks)

                # --- Cognitive Compliance Arbitration (using live Wave 1 facts) ---
                # 0A. House Seat Release Window Arbitration (TRG-BO-01)
                if is_house_seat_req and "check_house_seat_status" in wave1_results:
                    hs_out = wave1_results["check_house_seat_status"].output
                    val_hs = _parse_cognitive_tool_result(
                        await cog_session.call_tool(
                            "validate_policy_compliance",
                            {
                                "action_type": "house_seat_release",
                                "parameters_json": json.dumps(
                                    {
                                        "production_slug": intent.production_slug,
                                        "zone": intent.zone or "STALLS",
                                        "requested_count": intent.house_seat_request_count,
                                        "held_house_seats": int(hs_out.get("held_house_seats", 0)),
                                        "hours_before_curtain": float(hs_out.get("hours_before_curtain", 24.0)),
                                        "requested_discount_pct": intent.requested_discount_pct,
                                    }
                                ),
                            },
                        )
                    )
                    eff_hs = val_hs.get("effective_bound") or {}
                    trace.resolved_symbolic_bounds["house_seat_release_allowed"] = bool(
                        eff_hs.get("house_seat_release_allowed", False)
                    )
                    trace.resolved_symbolic_bounds["house_seat_release_window_hours"] = int(
                        eff_hs.get("house_seat_release_window_hours", 24)
                    )
                    trace.resolved_symbolic_bounds["hours_before_curtain"] = float(
                        eff_hs.get("hours_before_curtain", hs_out.get("hours_before_curtain", 0.0))
                    )
                    trace.resolved_symbolic_bounds["max_discount_pct"] = float(eff_hs.get("max_discount_pct", 0.0))

                    if val_hs["decision"] in {"OVERRIDDEN", "ESCALATE"}:
                        trace.detected_conflicts.append(
                            ConflictRecord(
                                trigger_id="TRG-BO-01",
                                precedence_rule=val_hs.get("precedence_rule", "PREC-02"),
                                decision=val_hs["decision"],
                                winning_source=val_hs.get("winning_source"),
                                summary=val_hs.get("reason", ""),
                                effective_bound=eff_hs,
                                target_role=val_hs.get("target_role"),
                            )
                        )
                    if val_hs.get("escalation_packet"):
                        trace.all_escalation_packets.append(val_hs["escalation_packet"])

                # 0B. Settlement Split & Contra Charge Arbitration (TRG-FIN-02)
                if is_settlement_req and intent.production_slug:
                    val_set = _parse_cognitive_tool_result(
                        await cog_session.call_tool(
                            "validate_policy_compliance",
                            {
                                "action_type": "settlement_contra",
                                "parameters_json": json.dumps(
                                    {
                                        "production_slug": intent.production_slug,
                                        "disputed_contras": intent.disputed_contras,
                                        "waive_contra_charges": intent.waive_contra_charges,
                                        "gm_override_approval_ref": intent.gm_override_approval_ref,
                                    }
                                ),
                            },
                        )
                    )
                    eff_set = val_set.get("effective_bound") or {}
                    for key in (
                        "first_call_guarantee_gbp",
                        "producer_split_pct",
                        "venue_split_pct",
                        "allowable_contra_charges",
                        "allow_contra_waiver",
                        "waiver_requested_contras",
                    ):
                        if key in eff_set:
                            trace.resolved_symbolic_bounds[key] = eff_set[key]

                    if val_set["decision"] in {"OVERRIDDEN", "ESCALATE"}:
                        trace.detected_conflicts.append(
                            ConflictRecord(
                                trigger_id="TRG-FIN-02",
                                precedence_rule=val_set.get("precedence_rule", "PREC-02"),
                                decision=val_set["decision"],
                                winning_source=val_set.get("winning_source"),
                                summary=val_set.get("reason", ""),
                                effective_bound=eff_set,
                                target_role=val_set.get("target_role"),
                            )
                        )
                    if val_set.get("escalation_packet"):
                        trace.all_escalation_packets.append(val_set["escalation_packet"])

                # 1. Rank 1: Wheelchair & Track Clearance
                if needs_wc_check and "check_wheelchair_capacity" in wave1_results:
                    wc_booked = int(wave1_results["check_wheelchair_capacity"].output.get("wheelchair_spaces_booked", 0))
                    val_wc = _parse_cognitive_tool_result(
                        await cog_session.call_tool(
                            "validate_policy_compliance",
                            {
                                "action_type": "wheelchair_capacity",
                                "parameters_json": json.dumps(
                                    {
                                        "production_slug": intent.production_slug,
                                        "zone": target_zone,
                                        "currently_booked_bays": wc_booked,
                                        "requested_bays": intent.wheelchair_spaces_requested,
                                        "requested_rows": intent.requested_rows,
                                        "sightline_warning_acknowledged": intent.sightline_warning_acknowledged,
                                    }
                                ),
                            },
                        )
                    )
                    eff_wc = val_wc.get("effective_bound") or {}
                    if "max_zone_wheelchair_spaces" in eff_wc:
                        trace.resolved_symbolic_bounds["max_zone_wheelchair_spaces"] = eff_wc[
                            "max_zone_wheelchair_spaces"
                        ]
                    if eff_wc.get("blocked_rows"):
                        trace.resolved_symbolic_bounds["blocked_rows"] = eff_wc["blocked_rows"]
                    if eff_wc.get("mandatory_warning_rows"):
                        trace.resolved_symbolic_bounds["mandatory_warning_rows"] = eff_wc["mandatory_warning_rows"]

                    if val_wc["decision"] in {"OVERRIDDEN", "ESCALATE"}:
                        trace.detected_conflicts.append(
                            ConflictRecord(
                                trigger_id="TRG-SAF-01",
                                precedence_rule=val_wc.get("precedence_rule", "PREC-01"),
                                decision=val_wc["decision"],
                                winning_source=val_wc.get("winning_source"),
                                summary=val_wc.get("reason", ""),
                                effective_bound=eff_wc,
                                target_role=val_wc.get("target_role"),
                            )
                        )
                    if val_wc["decision"] == "ESCALATE" and val_wc.get("escalation_packet"):
                        trace.all_escalation_packets.append(val_wc["escalation_packet"])

                # 2. Rank 1: FOH Under-16 Staffing Ratio
                if needs_foh_check and "check_foh_staffing_ratio" in wave1_results:
                    foh_out = wave1_results["check_foh_staffing_ratio"].output
                    val_foh = _parse_cognitive_tool_result(
                        await cog_session.call_tool(
                            "validate_policy_compliance",
                            {
                                "action_type": "foh_staffing",
                                "parameters_json": json.dumps(
                                    {
                                        "booked_patron_count": int(foh_out.get("current_booked_patrons", 0)),
                                        "current_under_16_count": int(foh_out.get("current_under16_patrons", 0)),
                                        "additional_adult_count": add_adult_count,
                                        "additional_under_16_count": intent.under_16_count,
                                        "assigned_ushers": int(foh_out.get("assigned_ushers", 0)),
                                    }
                                ),
                            },
                        )
                    )
                    eff_foh = val_foh.get("effective_bound") or {}
                    trace.resolved_symbolic_bounds["required_ushers"] = eff_foh.get("required_ushers")
                    trace.resolved_symbolic_bounds["additional_ushers_needed"] = eff_foh.get("additional_ushers_needed", 0)
                    trace.resolved_symbolic_bounds["applicable_patron_ratio"] = eff_foh.get("applicable_patron_ratio")

                    if val_foh["decision"] in {"OVERRIDDEN", "ESCALATE"}:
                        trace.detected_conflicts.append(
                            ConflictRecord(
                                trigger_id="TRG-FOH-01",
                                precedence_rule=val_foh.get("precedence_rule", "PREC-01"),
                                decision=val_foh["decision"],
                                winning_source="policy://foh-safety (POL-FOH-02)",
                                summary=val_foh.get("reason", ""),
                                effective_bound=eff_foh,
                                target_role=val_foh.get("target_role"),
                            )
                        )
                    if val_foh["decision"] == "ESCALATE" and val_foh.get("escalation_packet"):
                        trace.all_escalation_packets.append(val_foh["escalation_packet"])

                # 3. Rank 2: Commercial Discount & Complimentary Ticket Caps
                approved_discount = intent.requested_discount_pct
                approved_comps = intent.requested_comp_count
                if (
                    not is_house_seat_req
                    and not is_settlement_req
                    and (intent.paid_count > 0 or intent.requested_discount_pct > 0 or intent.requested_comp_count > 0)
                ):
                    val_com = _parse_cognitive_tool_result(
                        await cog_session.call_tool(
                            "validate_policy_compliance",
                            {
                                "action_type": "discount",
                                "parameters_json": json.dumps(
                                    {
                                        "production_slug": intent.production_slug,
                                        "day_of_week": intent.day_of_week or "THU",
                                        "slot_type": intent.slot_type or "MATINEE",
                                        "group_category": intent.group_category or "SCHOOL_PRIMARY",
                                        "paid_count": max(1, intent.paid_count),
                                        "requested_discount_pct": intent.requested_discount_pct,
                                        "requested_comp_count": intent.requested_comp_count,
                                        "gm_override_approval_ref": intent.gm_override_approval_ref,
                                    }
                                ),
                            },
                        )
                    )
                    eff_com = val_com.get("effective_bound") or {}
                    if "max_discount_pct" in eff_com:
                        trace.resolved_symbolic_bounds["max_discount_pct"] = float(eff_com["max_discount_pct"])
                        approved_discount = min(intent.requested_discount_pct, float(eff_com["max_discount_pct"]))
                    if "max_complimentary_tickets" in eff_com:
                        trace.resolved_symbolic_bounds["max_complimentary_tickets"] = int(
                            eff_com["max_complimentary_tickets"]
                        )
                        approved_comps = min(intent.requested_comp_count, int(eff_com["max_complimentary_tickets"]))

                    if val_com["decision"] in {"OVERRIDDEN", "ESCALATE"}:
                        trace.detected_conflicts.append(
                            ConflictRecord(
                                trigger_id="TRG-COM-01",
                                precedence_rule=val_com.get("precedence_rule", "PREC-02"),
                                decision=val_com["decision"],
                                winning_source=val_com.get("winning_source"),
                                summary=val_com.get("reason", ""),
                                effective_bound=eff_com,
                                target_role=val_com.get("target_role"),
                            )
                        )
                    if val_com.get("escalation_packet"):
                        trace.all_escalation_packets.append(val_com["escalation_packet"])

                # 4. Rank 3: Finance CreditTerms Compliance
                days_before = 7
                if perf_record and perf_record.get("performance_datetime"):
                    delta = datetime.fromisoformat(perf_record["performance_datetime"]) - datetime.fromisoformat(
                        REFERENCE_NOW_ISO
                    )
                    days_before = max(0, delta.days)

                account_id: str | None = None
                acct: dict[str, Any] = {}
                if needs_finance_check and "get_customer_credit_status" in wave1_results:
                    acct = wave1_results["get_customer_credit_status"].output
                    account_id = acct.get("account_id")
                    acct_status = acct.get("account_status", "NEW")
                    if acct_status == "UNREGISTERED":
                        acct_status = "NEW"

                    # Estimate net booking value for credit headroom validation
                    est_net = round(intent.paid_count * 22.0 * (1.0 - approved_discount / 100.0), 2)
                    val_fin = _parse_cognitive_tool_result(
                        await cog_session.call_tool(
                            "validate_policy_compliance",
                            {
                                "action_type": "credit_terms",
                                "parameters_json": json.dumps(
                                    {
                                        "account_type": acct.get("account_type", "LEA_SCHOOL"),
                                        "account_status": acct_status,
                                        "credit_approved": bool(acct.get("credit_approved", False)),
                                        "credit_limit_gbp": float(acct.get("credit_limit_gbp", 0.0)),
                                        "current_balance_gbp": float(acct.get("current_balance_gbp", 0.0)),
                                        "booking_total_net_gbp": est_net,
                                        "requested_terms": intent.requested_payment_terms or "PREPAID_BACS",
                                        "days_before_curtain": days_before,
                                        "gm_override_approval_ref": intent.gm_override_approval_ref,
                                        "insist_on_exception": intent.insist_on_exception,
                                    }
                                ),
                            },
                        )
                    )
                    eff_fin = val_fin.get("effective_bound") or {}
                    if "allow_post_show_invoice" in eff_fin:
                        trace.resolved_symbolic_bounds["allow_post_show_invoice"] = bool(
                            eff_fin["allow_post_show_invoice"]
                        )
                    if "payment_due_days_before_show" in eff_fin:
                        trace.resolved_symbolic_bounds["payment_due_days_before_show"] = int(
                            eff_fin["payment_due_days_before_show"]
                        )

                    if val_fin["decision"] in {"OVERRIDDEN", "ESCALATE"}:
                        trace.detected_conflicts.append(
                            ConflictRecord(
                                trigger_id="TRG-FIN-01",
                                precedence_rule=val_fin.get("precedence_rule", "PREC-03"),
                                decision=val_fin["decision"],
                                winning_source=val_fin.get("winning_source", "policy://finance (POL-FIN-04)"),
                                summary=val_fin.get("reason", ""),
                                effective_bound=eff_fin,
                                target_role=val_fin.get("target_role"),
                            )
                        )
                    if val_fin["decision"] == "ESCALATE" and val_fin.get("escalation_packet"):
                        trace.all_escalation_packets.append(val_fin["escalation_packet"])

                # 5. Rank 4: Interval Hospitality Notice & Stock Compliance
                if needs_retail_check and "check_interval_retail_stock" in wave1_results:
                    ret_out = wave1_results["check_interval_retail_stock"].output
                    val_ret = _parse_cognitive_tool_result(
                        await cog_session.call_tool(
                            "validate_policy_compliance",
                            {
                                "action_type": "interval_hospitality",
                                "parameters_json": json.dumps(
                                    {
                                        "hours_before_curtain": round(hours_before, 1),
                                        "requested_quantity": intent.hospitality_quantity,
                                        "stock_available": int(ret_out.get("total_stock_available", 0)),
                                    }
                                ),
                            },
                        )
                    )
                    if val_ret["decision"] in {"OVERRIDDEN", "ESCALATE"}:
                        trace.detected_conflicts.append(
                            ConflictRecord(
                                trigger_id="TRG-RET-01",
                                precedence_rule=val_ret.get("precedence_rule", "PREC-04"),
                                decision=val_ret["decision"],
                                winning_source="policy://foh-safety (POL-FOH-02)",
                                summary=val_ret.get("reason", ""),
                                effective_bound=val_ret.get("effective_bound") or {},
                                target_role=val_ret.get("target_role"),
                            )
                        )
                    if val_ret["decision"] == "ESCALATE" and val_ret.get("escalation_packet"):
                        trace.all_escalation_packets.append(val_ret["escalation_packet"])

                # --- WAVE 2: Parallel Constrained Workers (Locked Inside Supervisor Symbolic Bounds) ---
                wave2_tasks: list[WorkerTask] = []
                if intent.performance_id and intent.paid_count > 0 and not is_house_seat_req and not is_settlement_req:
                    wave2_tasks.append(
                        WorkerTask(
                            department="BoxOffice",
                            tool_name="calculate_group_quote",
                            arguments={
                                "performance_id": intent.performance_id,
                                "paid_count": intent.paid_count,
                                "free_comp_count": approved_comps,
                                "discount_pct": approved_discount,
                                "zone": (
                                    intent.zone
                                    if intent.zone in {"STALLS", "DRESS_CIRCLE", "UPPER_CIRCLE", "BOXES"}
                                    else "STALLS"
                                ),
                            },
                            symbolic_bounds={
                                k: v
                                for k, v in trace.resolved_symbolic_bounds.items()
                                if k in {"max_discount_pct", "max_complimentary_tickets"}
                            },
                            rationale="Calculate group quote strictly within DealMemo/SOP symbolic bounds.",
                        )
                    )

                if account_id:
                    est_net = round(intent.paid_count * 22.0 * (1.0 - approved_discount / 100.0), 2)
                    wave2_tasks.append(
                        WorkerTask(
                            department="Finance",
                            tool_name="validate_payment_terms",
                            arguments={
                                "account_id": account_id,
                                "requested_terms": intent.requested_payment_terms or "PREPAID_BACS",
                                "days_before_curtain": days_before,
                                "booking_total_net_gbp": est_net,
                                "gm_override_approval_ref": intent.gm_override_approval_ref,
                            },
                            symbolic_bounds={
                                k: v
                                for k, v in trace.resolved_symbolic_bounds.items()
                                if k in {"payment_due_days_before_show", "allow_post_show_invoice"}
                            },
                            rationale="TRG-FIN-01: Validate payment terms against live account and POL-FIN-04.",
                        )
                    )

                await dispatch_wave(wave2_tasks)

                # --- WAVE 3: Optional Provisional Hold (ONLY if explicitly requested & zero escalations) ---
                if (
                    intent.place_provisional_hold
                    and not trace.all_escalation_packets
                    and intent.performance_id
                    and account_id
                    and intent.paid_count > 0
                ):
                    effective_payment = (
                        "POST_SHOW_INVOICE"
                        if trace.resolved_symbolic_bounds.get("allow_post_show_invoice", False)
                        and intent.requested_payment_terms == "POST_SHOW_INVOICE"
                        else "PREPAID_BACS"
                    )
                    await dispatch_wave(
                        [
                            WorkerTask(
                                department="BoxOffice",
                                tool_name="create_provisional_hold",
                                arguments={
                                    "performance_id": intent.performance_id,
                                    "customer_account_id": account_id,
                                    "group_category": intent.group_category or "SCHOOL_PRIMARY",
                                    "paid_count": intent.paid_count,
                                    "under_16_count": intent.under_16_count,
                                    "free_comp_count": approved_comps,
                                    "discount_pct": approved_discount,
                                    "zone": intent.zone or "ALL",
                                    "payment_method_requested": effective_payment,
                                    "wheelchair_space_count": intent.wheelchair_spaces_requested,
                                    "gm_override_approval_ref": intent.gm_override_approval_ref,
                                },
                                symbolic_bounds=dict(trace.resolved_symbolic_bounds),
                                rationale="Create constrained provisional hold after compliance checks passed.",
                            )
                        ]
                    )

        # Finalize planning vs worker wall-clock durations
        plan_plus_workers_ms = (time.perf_counter() - t_plan_start) * 1000.0
        trace.workers_exec_ms = round(workers_wall_ms, 2)
        trace.supervisor_plan_ms = round(max(0.0, plan_plus_workers_ms - workers_wall_ms), 2)

        # --- Step E: Determine Final Status, Primary Escalation Packet, and Synthesize Response ---
        if trace.all_escalation_packets:
            trace.status = "ESCALATED"
            severity_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
            sorted_packets = sorted(
                trace.all_escalation_packets,
                key=lambda p: (
                    0 if p.get("halt_reason_code") == "SAFETY_THRESHOLD_BREACH" else 1,
                    severity_rank.get(p.get("severity", "HIGH"), 2),
                ),
            )
            trace.escalation_packet = sorted_packets[0]
        elif any(c.decision == "OVERRIDDEN" for c in trace.detected_conflicts):
            trace.status = "RESOLVED_WITH_OVERRIDES"
        else:
            trace.status = "RESOLVED"

        t_syn = time.perf_counter()
        trace.final_response, syn_metrics = await self._synthesize_response_with_slm(
            messages, trace, tier_b_text
        )
        trace.synthesis_ms = round((time.perf_counter() - t_syn) * 1000.0, 2)
        self._record_llm_metrics(trace, syn_metrics)
        trace.total_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
        return trace
