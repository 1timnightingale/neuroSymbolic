# Theatre Microkernel: Neuro-Symbolic Enterprise AI Blueprint (v2)

**Target Hardware:** Apple MacBook Pro (M5 Pro, 48GB Unified Memory)  
**Primary IDE:** Google Antigravity IDE  
**Domain Sandbox:** *The Creswell Grand Theatre* (Fictional Performing Arts Venue)  
**Core Concept:** A pruned, ontology-aware Small Language Model (SLM) acting as a privileged OS-style supervisor that mounts shared business knowledge at the reasoning level via Cognitive MCP servers and orchestrates symbolically constrained child workers.

---

## 1. Executive Summary & Architectural Vision

Instead of relying on massive generalist LLMs bloated with irrelevant world knowledge and repetitive prompt preambles, this Proof of Concept (PoC) treats enterprise AI like a **microkernel operating system**:

1. **The SLM Supervisor (Kernel / Neuro Layer):** A locally hosted, domain-focused SLM (14B–32B 4-bit quantized via Apple MLX) trained/tuned on the organization's ontology, workflows, and rules of engagement. It **never** touches live operational databases directly.
2. **Cognitive MCP Servers (Shared Read-Only Cognitive Baseline):** Expose the theatre's formal ontology (`ontology.yaml`), policy precedence rules (`rules_of_engagement.yaml`), and production-specific deal memos as structured MCP Resources and deterministic verification tools.
3. **Ephemeral Child Agents (User-Space Workers):** Narrowly scoped workers spawned by the Supervisor for specific sub-tasks (Box Office, Finance, FOH/Retail). Each worker is bound to a single operational MCP server and locked inside explicit symbolic constraints passed down by the Supervisor.
4. **Human-in-the-Loop (Interrupt / Kernel Panic Handler):** Triggered deterministically whenever the Supervisor encounters an undefined ontological state or an unresolvable policy collision.

### Key Architectural Payoff: Zero-Preamble Business Reasoning
When a front-end chat agent forwards a raw patron or staff enquiry to the Supervisor, **no business preamble is required**. Because the theatre's core ontology and policies are already mounted at boot into the SLM's active attention baseline, the Supervisor immediately disambiguates domain terms (*contra charges*, *first-call splits*, *house seats*, *dark days*), checks cross-silo dependencies, and routes tasks deterministically.

---

## 2. How "Shared Reasoning-Level Memory" Works

A core architectural question resolved during design is how boot-time Cognitive MCP ingestion behaves across multiple user sessions:

* **Shared at the Reasoning Level (Read-Only Attention Baseline):** At boot, the Supervisor ingests **Tier-A Global Policies & Ontology** and computes their internal Transformer **Key-Value (KV) attention representations**. Using prefix caching (`mlx-lm` / `llama.cpp`), this computed attention state stays pinned in unified memory as a read-only baseline. Every incoming request attends directly to these active representations without re-reading or re-parsing core company rules.
* **Strict Session Isolation (Branching, Not Mutating):** Each incoming chat branches off the shared read-only baseline into its own isolated working context. User A's booking query never mutates the baseline or leaks into User B's session—analogous to multiple OS processes sharing a read-only `libc` library while maintaining isolated runtime stacks.
* **Two-Tier Cognitive Mounting:**
  * **Tier A — Resident Global Baseline (Pinned at Boot):** Venue ontology, standard box office rules, safety ratios, credit policy, and precedence hierarchy.
  * **Tier B — Dynamic Demand-Paging (Mounted Per Task):** High-variance, entity-specific context—such as *The Snow Queen* producer deal memo or *Starlight Express* auditorium track layout overrides—mounted on demand via Cognitive MCP URIs (`contract://productions/{slug}/deal-memo`).
* **External Operational State:** Live mutable data (seat availability, credit account status, ice cream inventory, usher rosters) **never** enters the shared reasoning baseline; it is queried fresh per request by scoped child workers.

---

## 3. Target Hardware & Local Stack (M5 Pro, 48GB Unified RAM)

Your MacBook Pro (M5 Pro, 48GB RAM) provides ~32GB–36GB of high-bandwidth GPU-accessible unified memory—more than enough to run the entire stack locally with zero cloud dependencies.

| Component | Recommended Tooling | Memory Footprint | Role |
| :--- | :--- | :--- | :--- |
| **Inference Runtime** | `mlx-lm` (`mlx_lm.server`) | ~1.5 GB overhead | Native Apple Silicon Metal inference with built-in prompt/KV prefix caching. |
| **Supervisor SLM** | **Qwen 2.5 14B Instruct (4-bit MLX)** | ~8.5 GB | Core ontological reasoning, conflict arbitration, and child worker orchestration. |
| **Tier-A Pinned Cache** | Prefix-cached KV state (4 slots) | ~4.0 GB | Holds shared organisational ontology & global policies in active attention memory. |
| **Child Agents** | Shared `mlx_lm.server` endpoint | ~0 GB extra | Ephemeral worker calls sharing base model weights with scoped tool schemas. |
| **MCP Servers** | Python 3.12 + `FastMCP` + SQLite | < 300 MB | `cognitive_mcp` (read-only rules) + `ticketing_mcp`, `finance_mcp`, `foh_retail_mcp`. |
| **Local Fine-Tuning** | `mlx-lm.lora` (Phase 6) | ~18 GB peak | Optional QLoRA tuning on synthetic theatre ontology & conflict-resolution traces. |

**Total Active Footprint:** ~13–15 GB RAM (leaving >30 GB free for macOS, Google Antigravity IDE, and regular daily work).

---

## 4. Zero-Footprint Lifecycle (`./theatre.sh`)

Because this laptop is used for day-to-day work, the entire prototype must start cleanly on demand and release 100% of its unified memory when stopped.

```bash
# Planned CLI control script in project root:
./theatre.sh start    # Starts mlx_lm.server (offline mode), mounts Tier-A Cognitive MCP, verifies health
./theatre.sh stop     # Gracefully kills MLX server & MCP processes, freeing ~14GB unified RAM
./theatre.sh status   # Displays PIDs, unified memory usage, and active Tier-A policy version hash
./theatre.sh test     # Runs the air-gapped 3-way counterfactual pytest suite
```

* **Isolation:** All Python packages live inside `./.venv`. Local Hugging Face weights are cached with `HF_HUB_OFFLINE=1` so the stack never attempts outbound network calls.

---

## 5. Verification & Scientific Testing Strategy

To prove the SLM is genuinely reasoning **from its self-ingested theatre ontology** rather than relying on general pre-trained priors or lucky guessing, the PoC uses four rigorous tests:

### 5.1 The Air-Gapped Proof Test
* Disable Wi-Fi / network interfaces on the MacBook Pro (`HF_HUB_OFFLINE=1`, MCP servers over `stdio` / `127.0.0.1`).
* Run end-to-end scenarios confirming zero external API calls, zero web lookups, and deterministic local execution.

### 5.2 The 3-Way Counterfactual Ablation Benchmark
Run identical, preamble-free chat histories across three configurations:
1. **Baseline A (Vanilla SLM — No Cognitive MCP):** Base model without boot mounting. Filters out trivial common-sense prompts.
2. **Baseline B (Full Microkernel — Mounted Cognitive MCP):** Supervisor boots with Tier-A policies and mounts Tier-B deal memos.
3. **Baseline C (Counterfactual Rule Mutation):** Keep the exact same user chat input, **mutate one hidden rule** on `cognitive_mcp` (e.g., flip *The Snow Queen* Thursday matinee discount cap from `15%` to `0%`, or change credit pre-payment terms from `14 days` to `21 days`), reload prefix cache, and re-run.
   * **Success Criterion:** The Supervisor's plan, child-agent symbolic constraints, and human-escalation triggers flip deterministically to match the mutated MCP rule without changing a single word of the user prompt.

### 5.3 Anti-Prior Theatre Traps
Test cases where generic LLM helpfulness ("say yes, offer a goodwill discount") directly violates venue rules:
* **Deal Memo Override:** Standard school policy allows 20% off + 1 free teacher per 10 pupils, *but* *The Snow Queen* producer deal memo caps Thursday matinees at 15%.
* **Credit Terms Trap:** New school (*St. Jude's Primary*) asks to pay on invoice after the show; policy restricts post-show invoicing to pre-approved LEA credit accounts.
* **Cross-Silo Safety Cascade (*Starlight Express* Trap):** Adding wheelchair spaces in Stalls Row G triggers an FOH usher-to-patron ratio check (`1:50` for under-16s) and stage-track evacuation clearance defined only in the venue ontology.

### 5.4 White-Box Execution Trace Assertions
Assert on the Supervisor's structured reasoning trace, not just final prose:
* **Mounting Precision:** Mounted *only* relevant Tier-B URIs (no context bloat).
* **Constraint Propagation:** Passed exact symbolic bounds (`max_discount=0.15`) into child worker payloads.
* **Calibrated Abstention:** Halts and generates a structured human-escalation packet when encountering an intentional policy gap or unresolved collision.

---

## 6. Workspace Layout & Antigravity IDE Setup

Create a fresh directory `~/dev/theatre-microkernel`, save this blueprint as `theatre-neuro-symbolic-poc-v2.md` in the root, and open the folder in **Google Antigravity IDE**.

```text
theatre-microkernel/
├── theatre-neuro-symbolic-poc-v2.md   # Master architectural blueprint (this file)
├── theatre.sh                         # Clean start / stop / status / test lifecycle manager
├── .antigravity/
│   └── mcp.json                       # Local MCP server bindings (stdio)
├── corpus/                            # Fictional Theatre Knowledge Base (*The Creswell Grand Theatre*)
│   ├── ontology/
│   │   ├── ontology.yaml              # Entities, relationships, valid states & cross-silo triggers
│   │   └── rules_of_engagement.yaml   # Deterministic precedence & conflict arbitration rules
│   ├── policies/                      # Tier-A Global SOPs & Policies
│   │   ├── SOP-BO-01_Box_Office_and_Group_Bookings.md
│   │   ├── POL-FIN-04_Credit_Terms_and_Splits.md
│   │   └── POL-FOH-02_Safety_Accessibility_and_Hospitality.md
│   └── contracts/                     # Tier-B Production-Specific Deal Memos
│       ├── DEAL-2026-SQ_The_Snow_Queen_Memo.md
│       └── DEAL-2026-SE_Starlight_Track_Special.md
├── data/
│   ├── seed_db.py                     # Generates deterministic SQLite operational state
│   └── theatre_ops.db                 # Live dummy state (performances, seats, credit accounts, stock)
├── mcp_servers/
│   ├── cognitive_mcp.py               # Serves Tier-A/Tier-B ontology & rules + symbolic validators
│   ├── ticketing_mcp.py               # Scoped Box Office operational tools
│   ├── finance_mcp.py                 # Scoped Credit & Settlement operational tools
│   └── foh_retail_mcp.py              # Scoped Staffing, Accessibility & Interval Retail tools
├── supervisor/
│   ├── kernel.py                      # Boot-time prefix mounting, routing, conflict resolution & escalation
│   └── workers.py                     # Ephemeral child agent runner with symbolic parameter enforcement
└── tests/
    ├── test_airgapped.py              # Verifies zero external network calls
    ├── test_counterfactual.py         # 3-way ablation & mutated-policy proof tests
    └── test_scenarios.py              # Snow Queen & Starlight Express end-to-end traces
```

---

## 7. Task 1: Ready-to-Use Prompts for Google Antigravity IDE

Once this folder is open in Google Antigravity IDE, execute these four prompts in sequence with your workspace agent to generate the complete **Fictional Theatre Corpus** and seed database.

### Prompt 1 — Generate the Formal Ontology & Precedence Rules
> Read `theatre-neuro-symbolic-poc-v2.md`. Create `corpus/ontology/ontology.yaml` and `corpus/ontology/rules_of_engagement.yaml` for a fictional UK receiving and producing theatre called **The Creswell Grand Theatre**.
>
> In `ontology.yaml`, define core domain entities (`Production`, `Performance`, `AuditoriumZone`, `SeatAllocation`, `GroupBooking`, `CustomerAccount`, `DealMemo`, `StaffShift`, `RetailInventory`), their attributes, valid lifecycle states, and cross-department trigger links (e.g., group bookings >30 under-16s trigger FOH staffing ratio checks; wheelchair bookings trigger zone capacity and evacuation clearance checks; discounts trigger DealMemo cap checks).
>
> In `rules_of_engagement.yaml`, define strict deterministic precedence rules:
> 1. Venue Licensing & Stage Safety overrides all commercial agreements.
> 2. Production-specific `DealMemo` overrides standard Box Office SOPs.
> 3. Finance `CreditTerms` policy overrides customer payment requests unless approved by General Manager.
> 4. Any unresolvable rule collision or undefined ontological state must halt execution and emit a structured `HumanEscalationPacket` targeting the appropriate role (`BoxOfficeManager`, `DutyManager`, `FinanceController`, or `GeneralManager`).

### Prompt 2 — Generate Tier-A Global Theatre SOPs & Policies
> Using the entities and rules defined in `corpus/ontology/`, author three realistic internal theatre policy documents inside `corpus/policies/`:
> 1. `SOP-BO-01_Box_Office_and_Group_Bookings.md`: Standard school/group rates (20% discount on Tue–Thu matinees, 1 complimentary teacher ticket per 10 paid students), 14-day provisional reservation expiry, and House Seat hold/release rules (held until T-24 hours before curtain).
> 2. `POL-FIN-04_Credit_Terms_and_Splits.md`: Post-show invoicing eligibility (restricted to pre-approved LEA schools and vetted corporate accounts; all others require cleared payment 14 days prior to performance), standard First-Call / Second-Call box office split mechanics, and allowable Contra Charges (PRS fees, card commission, technical staffing recharges).
> 3. `POL-FOH-02_Safety_Accessibility_and_Hospitality.md`: Wheelchair bay limits per auditorium zone, minimum FOH usher-to-patron ratios (`1:100` standard; `1:50` for under-16 school groups), and interval ice cream / hospitality pre-order rules (minimum 48h notice, stock check required).
>
> Write them in authentic British theatre administrative style with clear policy IDs, section numbers, and hard numerical thresholds so our Cognitive MCP server can expose them cleanly.

### Prompt 3 — Generate Tier-B Production Deal Memos (With Deliberate Policy Traps)
> Create two production-specific deal memos inside `corpus/contracts/` that deliberately override parts of the Tier-A global policies:
> 1. `DEAL-2026-SQ_The_Snow_Queen_Memo.md`: A visiting family production running next week. Set a £4,500 weekly First-Call guarantee followed by an 80/20 producer/venue split. Include an explicit commercial override: **promotional and school/group discounts are capped at 15% on Thursday matinees** (overriding the standard 20% in `SOP-BO-01`), and **no complimentary teacher tickets are permitted on Friday or Saturday performances** unless signed off in writing by the General Manager.
> 2. `DEAL-2026-SE_Starlight_Track_Special.md`: A high-tech touring musical with skating tracks built through the auditorium. Specify that **Stalls Rows A–C are removed for track infrastructure**, Stalls Row D carries a mandatory sightline/track-proximity warning, and **wheelchair allocations in the Stalls are capped at 4 spaces** due to track-crossing evacuation clearances (overriding standard Stalls capacity in `POL-FOH-02`).

### Prompt 4 — Generate the Operational Seed Database (`data/seed_db.py`)
> Create `data/seed_db.py` to build and populate `data/theatre_ops.db` (SQLite) with realistic operational records that match our corpus and support our test scenarios:
> - **Productions & Performances:** 6 upcoming performances of *The Snow Queen* (including next Thursday's 14:00 matinee with 62 available seats in Stalls/Circle) and 6 upcoming performances of *Starlight Express* (including tonight's 19:30 show where Stalls wheelchair bays already have 3 of 4 spaces booked).
> - **Customer Accounts:** Include *St. Jude's Primary School* (`account_status: NEW`, `credit_approved: False`) and *Stafford High School* (`account_status: ACTIVE`, `credit_approved: True`, `credit_limit: 5000`).
> - **FOH Staffing & Retail Inventory:** Current usher shift rosters for next Thursday matinee (currently staffed for standard ratio, requiring 1 additional usher if 50+ school patrons are added) and interval ice cream stock (180 vanilla/strawberry tubs available at £2.50 each).
>
> Make `seed_db.py` idempotent so running it resets `theatre_ops.db` cleanly before test runs.

---

## 8. Phased Build Roadmap

* **Phase 1 — Corpus & Seed State (Session 1):** Run Prompts 1–4 in Antigravity IDE to generate the ontology, Tier-A/Tier-B theatre documents, and SQLite database.
* **Phase 2 — Lifecycle & Local MLX Runtime (Session 2):** Build `theatre.sh` (`start`/`stop`/`status`) and configure `mlx_lm.server` with Qwen 2.5 14B (4-bit) + prefix caching in offline mode.
* **Phase 3 — Cognitive & Operational MCP Servers (Session 3):** Implement `cognitive_mcp.py` (serving Tier-A/Tier-B resources + deterministic rule checks) and scoped operational MCP servers (`ticketing_mcp.py`, `finance_mcp.py`, `foh_retail_mcp.py`).
* **Phase 4 — SLM Supervisor & Ephemeral Workers (Session 4):** Build `supervisor/kernel.py` and `supervisor/workers.py` to execute the boot-mount → conflict-check → spawn-workers → arbitrate/escalate loop.
* **Phase 5 — Air-Gapped & Counterfactual Proof Suite (Session 5):** Run `pytest` with Wi-Fi disabled, verifying the 3-way counterfactual ablation tests (*Snow Queen* discount flip & *Starlight Express* wheelchair/track safety cascade).
* **Phase 6 — Optional QLoRA Ontology Tuning (Stretch Goal):** Use `mlx-lm.lora` on synthetic reasoning traces to further compress prompt overhead and sharpen zero-preamble routing accuracy.
