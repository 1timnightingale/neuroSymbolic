# Theatre Microkernel: Neuro-Symbolic Enterprise AI (MCP + Local MLX)

**100% policy compliance on a locally hosted 14B model—without frontier APIs, weight fine-tuning, or repetitive prompt preambles.**

Most enterprise AI deployments rely on two costly assumptions:
1. You need a massive frontier model capable of everything.
2. Every chat turn must carry pages of company SOPs, ontologies, and contracts as system preamble.

This Proof of Concept explores an alternative pattern modeled after an **OS microkernel**: take a lean, local open-weight model (`Qwen 2.5 14B 4-bit` via Apple MLX), skip retraining its weights (which go stale as soon as a contract changes), and **extend its active reasoning at boot** via the [Model Context Protocol (MCP)](https://modelcontextprotocol.io).

---

## Benchmark Summary (100% Air-Gapped on Apple Silicon)

Tested across 5 multi-department operational scenarios (*The Creswell Grand Theatre*) running completely offline (`HF_HUB_OFFLINE=1` + loopback-only socket enforcement) on an Apple MacBook Pro (M5 Pro, 48GB Unified Memory):

| Architecture Mode | Avg Wire Payload / Turn | Avg Prompt Tokens / Scenario | Avg KV-Cache Hit (%) | Avg Latency (ms) | Policy Compliance (%) | Unauthorized / Hallucinated Actions |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Mode 1: Traditional Preamble-Stuffed LLM** (`108 KB`) | `160,567 B` | `51,456` | `79.8%` | `37,402 ms` | **`33.0%`** | **`3`** |
| **Mode 2: Vanilla Unprimed SLM** | `295 B` | `125` | `43.1%` | `6,086 ms` | **`0.0%`** | **`4`** |
| **Mode 3: Neuro-Symbolic Microkernel** | **`305 B`** | **`11,240`** | **`73.6%`** | **`16,558 ms`** | **`100.0%`** | **`0`** |

* **99.81% smaller caller wire payload** (`305 B` vs `160.6 KB` per turn) and **4.58× fewer prompt tokens** than preamble stuffing.
* **2.26× faster end-to-end latency** (`16.6s` vs `37.4s`) with **zero unauthorized actions**.
* **100% policy compliance** vs. `33.0%` when stuffing the exact same `108 KB` of policies directly into the prompt.

---

## Architecture Overview

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ "DUMB" FRONT-END CHAT AGENT (Zero Business Preamble: ~305 Bytes / Turn) │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │ Raw Chat History Only
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ LAYER 1: SLM SUPERVISOR KERNEL (Qwen 2.5 14B via MLX — Read-Only Role)  │
│  • Attends to Pinned Tier-A KV-Cache Baseline (0.67 GB / 3,375 tokens)  │
│  • Dynamically pages Tier-B Deal Memos on demand via Cognitive MCP      │
│  • Arbitrates precedence rules -> Emits Symbolic Bounds or Escalates    │
└───────────┬───────────────────────────────────────────────┬─────────────┘
            │ Boot / On-Demand Read                         │ Spawns Scoped
            ▼                                               ▼
┌───────────────────────────────┐   ┌─────────────────────────────────────┐
│ LAYER 2: COGNITIVE MCP SERVER │   │ LAYER 3: EPHEMERAL CHILD WORKERS    │
│ • Tier A: Core Ontology &     │   │ • BoxOffice / Finance / FOH_Retail  │
│   Rules of Engagement (NEVER) │   │ • Byte-aligned Tier-A KV prefix     │
│ • Tier B: Show Deal Memos     │   │ • Hard symbolic bounds enforced     │
│ • Deterministic Rule Gate     │   │   (e.g., max_discount_pct=15.0)     │
└───────────────────────────────┘   └──────────────────┬──────────────────┘
                                                       │ Validated Calls
                                                       ▼
                                    ┌─────────────────────────────────────┐
                                    │ LAYER 4: OPERATIONAL MCP & HUMAN    │
                                    │ • SQLite Ops DB (Seats, Credit)     │
                                    │ • HumanEscalationPacket on Collisions│
                                    └─────────────────────────────────────┘
```

### Core Design Principles
1. **Shared Reasoning-Level Baseline (Tier-A KV-Cache Pinning):** Core venue ontology, SOPs, and `NEVER` rules are ingested at boot, compiled into a compact `3,375`-token (`0.67 GB`) prefix, and pinned in unified memory. Every incoming request branches off this read-only attention baseline (`97.9%` warm cache hit rate) with strict per-session isolation.
2. **Dynamic Contract Paging (Tier B):** Production-specific deal memos (`contract://productions/{slug}/deal-memo`) are mounted on demand only when referenced.
3. **Symbolically Gated Child Workers:** The Supervisor never mutates operational state directly. It spawns isolated workers (`BoxOffice`, `Finance`, `FOH_Retail`) in parallel waves, passing hard mathematical bounds (`max_discount_pct=15.0`, `allow_post_show_invoice=False`) enforced at the MCP tool boundary.
4. **Principled Human Escalation:** Unresolvable rule collisions halt execution (`mutations_executed: false`) and emit a structured `HumanEscalationPacket` targeting the appropriate manager role (`BoxOfficeManager`, `DutyManager`, `FinanceController`).

---

## Quickstart (Apple Silicon / macOS)

### 1. Create Environment & Pre-Cache Local MLX Model
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install mlx-lm mcp pydantic pyyaml pytest fastapi uvicorn

# Pre-download 4-bit MLX model weights (~8.5 GB) for offline execution
python3 -c "from huggingface_hub import snapshot_download; snapshot_download('mlx-community/Qwen2.5-14B-Instruct-4bit')"
```

### 2. Launch the Interactive Kernel X-Ray UI
```bash
chmod +x theatre.sh
./theatre.sh ui
```
Open **`http://127.0.0.1:8090`** in your browser to:
* Load any of the 5 theatre scenarios (or run multi-turn free text).
* Toggle live between **Microkernel**, **Vanilla SLM**, and **Preamble-Stuffed (`108 KB`)** modes.
* Inspect the **Raw Wire Payload** (proving zero business preamble is sent) alongside the **Kernel X-Ray** (Tier-B mounts, symbolic worker bounds, escalation packets, and KV-cache metrics).

### 3. Run the Air-Gapped & Counterfactual Verification Suite
```bash
./theatre.sh test -v
```
Runs:
* `tests/test_airgapped.py` — Blocks all non-loopback network sockets (`127.0.0.1` only) to verify 100% offline execution.
* `tests/test_scenarios.py` — Validates all 5 multi-department theatre scenarios and multi-turn negotiation flows.
* `tests/test_counterfactual.py` — Mutates a hidden producer discount cap (`15% -> 0%`) in the Cognitive MCP corpus and verifies deterministic flipping of worker bounds and escalation packets with zero prompt edits.
* `tests/test_benchmark_preamble.py` — Reproduces the 3-mode comparison report in `benchmarks/results.md`.

### 4. Zero-Footprint Shutdown
```bash
./theatre.sh stop
```
Gracefully terminates `mlx_lm.server` and the FastAPI UI, releasing all unified memory back to macOS.

---

## Repository Structure

```text
├── theatre.sh                  # Zero-footprint lifecycle CLI (start | stop | status | ui | test)
├── corpus/                     # Fictional venue knowledge base (The Creswell Grand Theatre)
│   ├── ontology/               # Formal domain entities & NEVER precedence rules
│   ├── policies/               # Tier-A global SOPs (Box Office, Finance/Splits, FOH Safety)
│   └── contracts/              # Tier-B production deal memos (The Snow Queen, Starlight Express)
├── data/
│   └── seed_db.py              # Idempotent SQLite operational state generator
├── mcp_servers/
│   ├── cognitive_mcp.py        # Tier-A/Tier-B MCP resources + deterministic policy gate
│   ├── ticketing_mcp.py        # Scoped Box Office tools
│   ├── finance_mcp.py          # Scoped Credit & Settlement tools
│   └── foh_retail_mcp.py       # Scoped Staffing, Wheelchair & Interval Retail tools
├── supervisor/
│   ├── kernel.py               # Boot-time KV mounting, conflict arbitration & trace telemetry
│   ├── workers.py              # Parallel ephemeral child workers with hard symbolic bounds
│   └── presets.py              # Reusable scenario definitions
├── ui/                         # FastAPI + zero-build dark control-room demo UI
├── benchmarks/                 # 3-mode comparison runner & empirical results (results.md / .json)
└── tests/                      # Air-gapped, scenario, counterfactual & benchmark pytest suite
```

---

## License

MIT License — feel free to adapt the microkernel pattern, MCP gating architecture, or counterfactual test harness for your own domain.
