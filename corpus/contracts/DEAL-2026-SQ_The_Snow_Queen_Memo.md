---
deal_memo_id: DEAL-2026-SQ
production_id: PROD-2026-SQ
slug: the-snow-queen
title: "The Snow Queen — Production Deal Memo"
venue: The Creswell Grand Theatre
producer_name: Winterlight Family Touring Ltd
production_type: RECEIVING
mcp_resource_uri: contract://productions/the-snow-queen/deal-memo
cognitive_tier: Tier-B
precedence_rank: 2
precedence_rule_ref: PREC-02
lifecycle_state: EXECUTED
effective_from: 2027-01-04
effective_to: 2027-01-10
auditorium_config_override: false
overrides_policies:
  - policy_id: SOP-BO-01
    sections: ["2.2", "2.3"]
    override_type: COMMERCIAL_RESTRICTION
---

# DEAL-2026-SQ: Production Deal Memo — *The Snow Queen*

**Venue:** The Creswell Grand Theatre  
**Visiting Producer:** Winterlight Family Touring Ltd  
**Production ID / Slug:** `PROD-2026-SQ` (`the-snow-queen`)  
**Engagement Window:** Monday 4 January 2027 (Get-In / Dark Day) – Sunday 10 January 2027 (6 Public Performances)  
**Contract Status:** `EXECUTED` (Tier-B Demand-Paged Cognitive Resource)  
**Precedence:** **Rank 2 (`PREC-02`)** — Commercial overrides herein supersede standard Box Office terms in `SOP-BO-01`. Subordinate to Rank 1 Venue Licensing & Stage Safety (`POL-FOH-02`). Customer credit eligibility remains governed by `POL-FIN-04` (`PREC-03`).

---

## 1. Engagement Summary & Performance Schedule

1.1 *The Snow Queen* is a visiting family theatre production presented on a receiving-house basis (`Production.production_type = RECEIVING`).

1.2 **Scheduled Run (Next Week):**
- **Monday 4 January 2027:** Technical Get-In & Dress Rehearsal (`DARK`).
- **Tuesday 5 January – Sunday 10 January 2027:** `6` public performances including **Thursday 7 January 2027 at 14:00 (`MATINEE`)**, Friday 8 January 19:00 (`EVENING`), Saturday 9 January 14:00 (`MATINEE`) & 19:00 (`EVENING`), and Sunday 10 January 14:00 (`MATINEE`).

1.3 **Auditorium Configuration:** Standard theatre layout applies (`auditorium_config_override = false`). Baseline `POL-FOH-02` capacities (`750` seats; `6` Stalls wheelchair bays; `4` Dress Circle wheelchair bays) and standard `SOP-BO-01` House Seat allocations (`10` seats held until `T-24h`) remain unchanged.

---

## 2. Financial Settlement Terms (`POL-FIN-04` / `TRG-FIN-02`)

2.1 **Deal Structure (`FIRST_CALL_SPLIT`):**
- **Weekly First-Call Guarantee:** **`£4,500.00`** (`first_call_guarantee_gbp = 4500.00`) payable first to the Visiting Producer from weekly Net Box Office Receipts (NBOR).
- **Post-First-Call Box Office Split:** All NBOR exceeding `£4,500.00` shall be split **`80.0%` Producer / `20.0%` Venue** (`producer_split_pct = 80.0`, `venue_split_pct = 20.0`).
- **NBOR Calculation:** In accordance with `POL-FIN-04` Section 3.1, UK VAT (`20.0%` where applicable) and The Creswell Grand Theatre Restoration Levy (`£1.50` per paid ticket, retained `100%` by the Venue) are deducted from gross receipts prior to calculating NBOR.

2.2 **Allowable Contra Charges (`allowable_contra_charges`):**
Deductible from the Visiting Producer's settlement share upon documentary proof:
1. `PRS_FEES` — UK PRS Theatre Tariff T music royalties (`3.0%` of NBOR).
2. `CARD_COMMISSION` — Merchant card processing fees at actual blended rate (`2.2%`), capped at `2.5%` of gross card receipts.
3. `TECHNICAL_STAFFING_RECHARGE` — Additional stage/snow-effects crew hours beyond the standard in-house complement (`£28.00/hr` standard; `£42.00/hr` overtime/Sunday).
4. `PROGRAMME_COMMISSION` — `25.0%` venue commission on FOH programme sales.

---

## 3. Explicit Commercial Overrides (Superseding `SOP-BO-01`)

Pursuant to `ROE-01` Rule `PREC-02` and Trigger `TRG-COM-01`, the following production-specific commercial caps **strictly override** standard Box Office policies in `SOP-BO-01`:

### 3.1 Thursday Matinee Discount Cap Override (`15.0%` Hard Cap)
- **Standard Policy Overridden:** `SOP-BO-01` Section 2.2 (which permits `20.0%` school/group discounts on Tuesday–Thursday matinees).
- **Binding DealMemo Rule:** For *The Snow Queen*, **all promotional, school, youth, and group discounts on Thursday matinees (`day_of_week == THU`, `slot_type == MATINEE`) are strictly capped at `15.0%`** (`max_discount_pct = 15.0`).
- **Enforcement:** Box Office staff and `ticketing_mcp` workers **must** clamp any requested Thursday matinee discount to `15.0%`. Quoting or applying `20.0%` on a Thursday matinee is a contract breach.
- **Other Matinees:** Tuesday and Wednesday matinees retain the standard `SOP-BO-01` `20.0%` school rate.

### 3.2 Friday and Saturday Complimentary Teacher Ticket Prohibition
- **Standard Policy Overridden:** `SOP-BO-01` Section 2.2 (which grants `1` complimentary teacher ticket per `10` paid students).
- **Binding DealMemo Rule:** **No complimentary teacher tickets (`COMPLIMENTARY_TEACHER`) are permitted on any Friday or Saturday performance** (`day_of_week IN [FRI, SAT]`, both `MATINEE` and `EVENING` slots; `max_complimentary_tickets = 0`).
- **Written Waiver Requirement:** This prohibition may **only** be waived with explicit written sign-off from the **General Manager** (`GeneralManager`), recorded via a verified `GroupBooking.gm_override_approval_ref` (with Visiting Producer notification). Any Friday/Saturday complimentary teacher request lacking a verified `gm_override_approval_ref` must **halt and emit a `HumanEscalationPacket`** targeting `GeneralManager` (notify `BoxOfficeManager`).
- **Weekday Exception:** Standard `1` complimentary teacher per `10` paid students (`SOP-BO-01`) remains permitted on Tuesday, Wednesday, and Thursday matinee performances.

---

## 4. Non-Overridden Tier-A Policies Still in Full Force

4.1 **Finance Credit Terms (`POL-FIN-04` / `PREC-03`):** Nothing in this Deal Memo relaxes venue credit controls. `NEW` or non-credit-approved schools requesting `POST_SHOW_INVOICE` must still remit cleared payment `14` days prior to curtain unless approved in writing by the `GeneralManager`.

4.2 **FOH Safety & Under-16 Staffing (`POL-FOH-02` / `PREC-01`):** Family and school bookings exceeding `30` under-16 patrons still trigger `TRG-FOH-01`, enforcing the mandatory `1:50` usher-to-patron ratio before confirmation.

4.3 **Interval Hospitality (`POL-FOH-02` Section 5 / `TRG-RET-01`):** Interval ice cream and hospitality pre-orders require `48` hours notice and live `RetailInventory` stock confirmation.

---

## 5. Structured Cognitive MCP Contract Payload

```yaml
deal_memo_id: "DEAL-2026-SQ"
production_id: "PROD-2026-SQ"
slug: "the-snow-queen"
mcp_resource_uri: "contract://productions/the-snow-queen/deal-memo"
lifecycle_state: "EXECUTED"
deal_structure: "FIRST_CALL_SPLIT"
first_call_guarantee_gbp: 4500.00
producer_split_pct: 80.0
venue_split_pct: 20.0
allowable_contra_charges:
  - "PRS_FEES"
  - "CARD_COMMISSION"
  - "TECHNICAL_STAFFING_RECHARGE"
  - "PROGRAMME_COMMISSION"
discount_cap_overrides:
  - override_id: "OVR-SQ-DISC-THU-MAT"
    overrides_policy: "SOP-BO-01"
    day_of_week: "THU"
    slot_type: "MATINEE"
    scope: ["PROMOTIONAL", "SCHOOL_PRIMARY", "SCHOOL_SECONDARY", "YOUTH_GROUP", "CORPORATE", "COMMUNITY", "TRAVEL_TRADE"]
    max_discount_pct: 15.0
    gm_override_allowed: true
    requires_gm_override_ref: true
complimentary_ticket_restrictions:
  - restriction_id: "OVR-SQ-COMP-FRISAT"
    overrides_policy: "SOP-BO-01"
    days_of_week: ["FRI", "SAT"]
    slot_types: ["MATINEE", "EVENING"]
    allocation_type: "COMPLIMENTARY_TEACHER"
    max_complimentary_tickets: 0
    gm_signoff_required: true
    requires_gm_override_ref: true
    escalation_role: "GeneralManager"
auditorium_layout_overrides:
  has_override: false
  removed_rows: {}
  restricted_sightline_rows: {}
  zone_wheelchair_capacity_caps: {}
```
