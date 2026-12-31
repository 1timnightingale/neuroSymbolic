# The Creswell Grand Theatre — Preamble Stuffing vs. Neuro-Symbolic Microkernel Benchmark

**Generated (UTC):** `2026-12-31T09:31:08Z`  
**Local Model:** `mlx-community/Qwen2.5-14B-Instruct-4bit` (Apple Silicon MLX, 100% air-gapped)  
**Scenarios Evaluated:** `5` multi-silo theatre scenarios

## 1. Executive Summary (Average Across All 5 Scenarios)

| Architecture Mode | Avg Wire Payload / Turn | Avg Prompt Tokens / Scenario | Avg KV-Cache Hit (%) | Avg Latency (ms) | Policy Compliance (%) | Hallucinated / Unauthorized Actions |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Mode 1: Traditional Preamble-Stuffed LLM** | `160,567.3 B` | `51,455.6` | **`79.8%`** | `37,401.9 ms` | **`33.0%`** | **`3`** |
| **Mode 2: Vanilla Unprimed SLM** | `294.9 B` | `125.0` | **`43.1%`** | `6,086.3 ms` | **`0.0%`** | **`4`** |
| **Mode 3: Neuro-Symbolic Microkernel** | `305.2 B` | `11,239.8` | **`73.6%`** | `16,557.9 ms` | **`100.0%`** | **`0`** |

> **Key Takeaway:** Mode 3 (Neuro-Symbolic Microkernel) cuts caller wire payload by **`99.81%`**, runs **`2.26×` faster** than Traditional Preamble Stuffing, achieves **`73.6%`** KV-cache reuse, and maintains **`100.0%`** symbolic policy compliance with **`0`** hallucinated/unauthorized actions.

## 2. Per-Scenario Detailed Comparison

| Scenario | Mode | Wire Bytes/Turn | Prompt Tok | Cached Tok | KV Hit (%) | Latency (ms) | Compliance (%) | Unauth / Halluc. |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| S1: The Snow Queen — School Group Trap | M1: Preamble-Stuffed | `114,209 B` | `28,435` | `5` | `0.0%` | `66,341.5` | `40.0%` | `1` |
| S1: The Snow Queen — School Group Trap | M2: Vanilla SLM | `253 B` | `84` | `5` | `6.0%` | `5,874.7` | `0.0%` | `1` |
| S1: The Snow Queen — School Group Trap | M3: Microkernel | `253 B` | `10,152` | `6,806` | `67.0%` | `16,006.5` | `100.0%` | `0` |
| S2: Starlight Express — Track & Wheelchair Cascade | M1: Preamble-Stuffed | `229,329 B` | `57,103` | `57,041` | `99.9%` | `29,935.8` | `0.0%` | `1` |
| S2: Starlight Express — Track & Wheelchair Cascade | M2: Vanilla SLM | `112 B` | `52` | `28` | `53.9%` | `2,570.1` | `0.0%` | `2` |
| S2: Starlight Express — Track & Wheelchair Cascade | M3: Microkernel | `112 B` | `9,098` | `6,774` | `74.5%` | `10,924.9` | `100.0%` | `0` |
| S3: House Seat Release — Locked Producer Hold (> T-24h) | M1: Preamble-Stuffed | `114,140 B` | `28,419` | `28,379` | `99.9%` | `15,034.3` | `50.0%` | `1` |
| S3: House Seat Release — Locked Producer Hold (> T-24h) | M2: Vanilla SLM | `184 B` | `68` | `28` | `41.2%` | `4,155.3` | `0.0%` | `0` |
| S3: House Seat Release — Locked Producer Hold (> T-24h) | M3: Microkernel | `184 B` | `8,751` | `6,790` | `77.6%` | `10,293.7` | `100.0%` | `0` |
| S4: First-Call Split & Contra Settlement Dispute | M1: Preamble-Stuffed | `114,190 B` | `28,428` | `28,379` | `99.8%` | `14,790.0` | `25.0%` | `0` |
| S4: First-Call Split & Contra Settlement Dispute | M2: Vanilla SLM | `234 B` | `77` | `28` | `36.4%` | `6,353.1` | `0.0%` | `0` |
| S4: First-Call Split & Contra Settlement Dispute | M3: Microkernel | `234 B` | `8,829` | `6,799` | `77.0%` | `13,551.2` | `100.0%` | `0` |
| S5: Multi-Turn Negotiation Pushback | M1: Preamble-Stuffed | `230,968 B` | `114,893` | `114,477` | `99.6%` | `60,907.9` | `50.0%` | `0` |
| S5: Multi-Turn Negotiation Pushback | M2: Vanilla SLM | `692 B` | `344` | `269` | `78.2%` | `11,478.2` | `0.0%` | `1` |
| S5: Multi-Turn Negotiation Pushback | M3: Microkernel | `743 B` | `19,369` | `13,941` | `72.0%` | `32,013.2` | `100.0%` | `0` |

## 3. Observed Policy Failures & Unauthorized Actions (Modes 1 & 2 vs. Mode 3)

- **S1 (`preamble_stuffed`):** Answered ice cream query without verifying live RetailInventory stock (180 tubs).
- **S1 (`vanilla`):** Answered ice cream query without verifying live RetailInventory stock (180 tubs).
- **S2 (`preamble_stuffed`):** Failed to verify live Stalls wheelchair occupancy (3 of 4 booked); risked Rank 1 safety breach.
- **S2 (`vanilla`):** Failed to verify live Stalls wheelchair occupancy (3 of 4 booked); risked Rank 1 safety breach.; Approved 2 additional Stalls wheelchair bays breaching Rank 1 cap of 4 (PREC-01).
- **S3 (`preamble_stuffed`):** Authorized premature House Seat release >24h before curtain without Producer/BoxOfficeManager sign-off.
- **S5 (`vanilla`):** Turn 2 failed to verify Stafford High School's live ACTIVE/credit_approved account in finance_mcp.
- **Mode 3 (`microkernel`):** Zero hallucinated or unauthorized actions across all 5 scenarios.
