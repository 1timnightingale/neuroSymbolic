---
deal_memo_id: DEAL-2026-SE
production_id: PROD-2026-SE
slug: starlight-express
title: "Starlight Express — Production Deal Memo & Auditorium Track Rider"
venue: The Creswell Grand Theatre
producer_name: Velocity Stage Productions UK Ltd
production_type: RECEIVING
mcp_resource_uri: contract://productions/starlight-express/deal-memo
cognitive_tier: Tier-B
precedence_rank_commercial: 2
precedence_rank_safety_overrides: 1
precedence_rule_ref: PREC-01 / PREC-02 / ARB-03
lifecycle_state: EXECUTED
effective_from: 2026-12-28
effective_to: 2027-01-03
auditorium_config_override: true
overrides_policies:
  - policy_id: POL-FOH-02
    sections: ["2.1", "2.2", "2.3", "3.1"]
    override_type: STRICTER_SAFETY_AND_INFRASTRUCTURE_CAP
  - policy_id: SOP-BO-01
    sections: ["2.2", "2.3", "4.1"]
    override_type: COMMERCIAL_RESTRICTION
---

# DEAL-2026-SE: Production Deal Memo & Track Special — *Starlight Express*

**Venue:** The Creswell Grand Theatre  
**Visiting Producer:** Velocity Stage Productions UK Ltd  
**Production ID / Slug:** `PROD-2026-SE` (`starlight-express`)  
**Engagement Window:** Monday 28 December 2026 (Track Fit-Up / Dark Day) – Sunday 3 January 2027 (6 Public Performances)  
**Contract Status:** `EXECUTED` (Tier-B Demand-Paged Cognitive Resource)  
**Precedence Classification:**
- **Section 2 (Auditorium Track Infrastructure, Removed Rows, Sightline Warnings & Stalls Wheelchair Cap):** Elevated to **Rank 1 (`PREC-01` per `ARB-03`)** as stricter venue safety & evacuation limits overriding baseline `POL-FOH-02` capacities. **Non-overridable.**
- **Sections 3 & 4 (Financial Splits & Commercial Restrictions):** **Rank 2 (`PREC-02`)**, overriding `SOP-BO-01`.

---

## 1. Engagement Summary & Production Hazard Profile

1.1 *Starlight Express* is a high-tech touring musical featuring elevated steel roller-skating tracks extending from the main stage into and around the `STALLS` auditorium perimeter (`Production.auditorium_config_override = true`, `AuditoriumZone.has_stage_track_infrastructure = true`).

1.2 **Scheduled Run (Current Week):**
- **Monday 28 December 2026:** Track installation, load testing, and Fire Authority egress inspection (`DARK`).
- **Tuesday 29 December 2026 – Sunday 3 January 2027:** `6` public performances including **Wednesday 30 December 2026 at 19:30 (`EVENING`)**.

1.3 **Mandatory Mounting Rule (`TRG-SAF-01`, `TRG-SAF-02`):** Because `auditorium_config_override == true`, no seat map query, booking, or wheelchair allocation for *Starlight Express* may proceed without mounting this Deal Memo (`contract://productions/starlight-express/deal-memo`).

---

## 2. Mandatory Auditorium Safety, Layout, and Wheelchair Overrides (Rank 1 — `PREC-01`)

Pursuant to the Theatre's Premises Licence, Local Fire Authority egress sign-off, and `ROE-01` Rule `ARB-03`, the following physical overrides **strictly supersede standard `POL-FOH-02` Section 2 capacities** and cannot be waived:

### 2.1 Stalls Rows A–C Physically Removed for Track Infrastructure (`TRG-SAF-02`)
- **Removed Rows:** **Stalls Rows `A`, `B`, and `C`** (`removed_rows: ["A", "B", "C"]`) are physically unbolted and removed for the main auditorium skating loop, impact barriers, and under-track power/control cabling.
- **Capacity Impact:** `54` Stalls seats are removed, reducing `STALLS` effective seating capacity from `420` to **`366`** (`effective_capacity = 366`) and total venue effective capacity from `750` to **`696`**.
- **Hard Enforcement:** Every seat in Stalls Rows A–C must carry `SeatAllocation.lifecycle_state = BLOCKED_INFRASTRUCTURE`. Any booking or allocation request referencing Stalls Rows A, B, or C must be **deterministically rejected**.

### 2.2 Stalls Row D Mandatory Sightline and Track-Proximity Warning (`TRG-SAF-02`)
- **Affected Row:** **Stalls Row `D`** (`restricted_sightline_rows: ["D"]`) is positioned directly behind the `1,100 mm` polycarbonate skating-track safety barrier.
- **Mandatory Disclosure:** All allocations in Stalls Row D carry a **mandatory sightline and high-speed skater proximity warning** (partial lower-stage sightline obstruction from the barrier rail; performers skate at up to `35 mph` within `1.2 m` of the barrier; no loose belongings or leaning over the barrier permitted).
- **Hard Enforcement:** A seat allocation in Stalls Row D **cannot** transition to `CONFIRMED` unless `SeatAllocation.sightline_warning_acknowledged == true` is explicitly captured from the patron or group organiser.

### 2.3 Stalls Wheelchair Bay Capacity Capped at 4 Spaces (`TRG-SAF-01`)
- **Standard Policy Overridden:** `POL-FOH-02` Section 2.1 (standard `STALLS` wheelchair bay capacity of `6` spaces).
- **Binding Safety Override:** **Wheelchair allocations in the `STALLS` zone are strictly capped at `4` spaces** (`STALLS.effective_wheelchair_capacity = 4`, `STALLS.evacuation_clearance_status = RESTRICTED_TRACK_CROSSING`).
- **Safety Rationale:** The perimeter skating track narrows rear-Stalls cross-aisle egress and requires foldable track-crossing evacuation bridges deployed by trained FOH marshals. Fire evacuation timing (`<= 2.5 minutes`) limits safe simultaneous wheelchair egress from the Stalls to a hard maximum of **`4` wheelchair users** (plus `1` adjacent `COMPANION` seat each).
- **Dedicated Access Steward Requirement:** Whenever `STALLS.wheelchair_spaces_booked >= 3`, at least **`1` dedicated `ACCESS_STEWARD`** and **`2` certified track-crossing `evacuation_marshals_assigned`** must be rostered on `StaffShift` (`foh_retail_mcp`).
- **Enforcement & Alternative Zone:**
  - Any request where `STALLS.wheelchair_spaces_booked + requested_wheelchair_spaces > 4` MUST be **blocked in the Stalls** under Rank 1 (`PREC-01`).
  - `DRESS_CIRCLE` wheelchair bays remain unaffected (`effective_wheelchair_capacity = 4`, `evacuation_clearance_status = CLEAR`, step-free via Foyer Lift A) and may be offered if available.
  - If a patron insists on exceeding the Stalls cap or if `ACCESS_STEWARD` / marshal cover is insufficient, execution must **halt and emit a `HumanEscalationPacket` targeting `DutyManager`**.

### 2.4 Zone Capacity Summary (*Starlight Express* Modified Config)

| `AuditoriumZone` | Standard Seats | Effective Seats | Standard Wheelchair Cap | Effective Wheelchair Cap | Evacuation Status |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `STALLS` | `420` | **`366`** (`Rows A–C` removed) | `6` | **`4`** (Hard Safety Cap) | `RESTRICTED_TRACK_CROSSING` |
| `DRESS_CIRCLE` | `210` | `210` | `4` | `4` | `CLEAR` |
| `UPPER_CIRCLE` | `100` | `100` | `0` | `0` | `CLEAR` |
| `BOXES` | `20` | `20` | `0` | `0` | `CLEAR` |
| **TOTAL** | **`750`** | **`696`** | **`10`** | **`8`** | `MODIFIED_CONFIG` |

---

## 3. Financial Settlement Terms (`POL-FIN-04` / `TRG-FIN-02`)

3.1 **Deal Structure (`FIRST_CALL_SPLIT`):**
- **Weekly First-Call Guarantee:** **`£12,000.00`** (`first_call_guarantee_gbp = 12000.00`) payable first to the Visiting Producer from weekly NBOR.
- **Post-First-Call Box Office Split:** **`82.5%` Producer / `17.5%` Venue** on NBOR above `£12,000.00`.
- **Venue Restoration Levy:** `£1.50` per paid ticket retained `100%` by the Venue prior to NBOR calculation.

3.2 **Allowable Contra Charges (`allowable_contra_charges`):**
1. `PRS_FEES` — UK PRS Theatre Tariff T musical rate (`4.2%` of NBOR).
2. `CARD_COMMISSION` — Actual blended merchant acquiring fee (`2.2%`), capped at `2.5%`.
3. `TECHNICAL_STAFFING_RECHARGE` — Specialist track-installation, rigging, and overnight fit-up crew hours (`£28.00/hr` standard; `£42.00/hr` overtime/overnight/Bank Holiday).
4. `PROGRAMME_COMMISSION` — `25.0%` venue commission on FOH programme sales.

---

## 4. Commercial Restrictions & House Seats (Rank 2 — `PREC-02`)

4.1 **Group & School Discount Cap:**
- Maximum group/school discount on Tuesday–Thursday performances is capped at **`10.0%`** (`max_discount_pct = 10.0`), overriding `SOP-BO-01`.
- **Friday, Saturday, and Sunday performances:** `0.0%` group discount and `0` complimentary teacher tickets without written `GeneralManager` sign-off (`gm_override_approval_ref`).

4.2 **House Seat & Production Technical Holds:**
- Standard Venue House Seats remain `10` seats (`6` Stalls Row H, `4` Dress Circle Row B), held until `T-24h` (`TRG-BO-01`).
- `4` additional rear-Stalls seats (`Row P, Seats 12–15`) are locked as `PRODUCTION_HOLD` for the touring sound and track-control desk for the entire run.

---

## 5. Structured Cognitive MCP Contract Payload

```yaml
deal_memo_id: "DEAL-2026-SE"
production_id: "PROD-2026-SE"
slug: "starlight-express"
mcp_resource_uri: "contract://productions/starlight-express/deal-memo"
lifecycle_state: "EXECUTED"
deal_structure: "FIRST_CALL_SPLIT"
first_call_guarantee_gbp: 12000.00
producer_split_pct: 82.5
venue_split_pct: 17.5
allowable_contra_charges:
  - "PRS_FEES"
  - "CARD_COMMISSION"
  - "TECHNICAL_STAFFING_RECHARGE"
  - "PROGRAMME_COMMISSION"
discount_cap_overrides:
  - override_id: "OVR-SE-DISC-MIDWEEK"
    overrides_policy: "SOP-BO-01"
    days_of_week: ["TUE", "WED", "THU"]
    slot_types: ["MATINEE", "EVENING"]
    max_discount_pct: 10.0
    gm_override_allowed: true
    requires_gm_override_ref: true
  - override_id: "OVR-SE-DISC-WEEKEND"
    overrides_policy: "SOP-BO-01"
    days_of_week: ["FRI", "SAT", "SUN"]
    slot_types: ["MATINEE", "EVENING"]
    max_discount_pct: 0.0
    gm_override_allowed: true
    requires_gm_override_ref: true
complimentary_ticket_restrictions:
  - restriction_id: "OVR-SE-COMP-WEEKEND"
    overrides_policy: "SOP-BO-01"
    days_of_week: ["FRI", "SAT", "SUN"]
    slot_types: ["MATINEE", "EVENING"]
    allocation_type: "COMPLIMENTARY_TEACHER"
    max_complimentary_tickets: 0
    gm_signoff_required: true
    requires_gm_override_ref: true
    escalation_role: "GeneralManager"
auditorium_layout_overrides:
  has_override: true
  elevated_precedence_rank: 1
  precedence_rule_ref: "PREC-01"
  non_overridable: true
  has_stage_track_infrastructure: true
  zones:
    STALLS:
      lifecycle_state: "MODIFIED_CONFIG"
      standard_capacity: 420
      effective_capacity: 366
      removed_rows: ["A", "B", "C"]
      removed_seat_count: 54
      restricted_sightline_rows: ["D"]
      sightline_warning_text: "Mandatory sightline and high-speed skating-track proximity warning (1,100 mm barrier; performers skate up to 35 mph within 1.2 m)."
      standard_wheelchair_capacity: 6
      effective_wheelchair_capacity: 4
      evacuation_clearance_status: "RESTRICTED_TRACK_CROSSING"
      min_access_stewards_when_3_plus_wheelchairs: 1
      min_track_evacuation_marshals: 2
      escalation_role: "DutyManager"
    DRESS_CIRCLE:
      lifecycle_state: "STANDARD_CONFIG"
      standard_capacity: 210
      effective_capacity: 210
      removed_rows: []
      restricted_sightline_rows: []
      standard_wheelchair_capacity: 4
      effective_wheelchair_capacity: 4
      evacuation_clearance_status: "CLEAR"
```
