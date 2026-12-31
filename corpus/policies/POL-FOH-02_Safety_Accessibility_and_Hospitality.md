---
policy_id: POL-FOH-02
title: Venue Safety, Accessibility, FOH Staffing Ratios, and Interval Hospitality Policy
venue: The Creswell Grand Theatre
mcp_uri: policy://creswell-grand/POL-FOH-02
cognitive_tier: Tier-A
precedence_rank_safety_sections: 1
precedence_rule_ref_safety: PREC-01
precedence_rank_hospitality_section: 4
precedence_rule_ref_hospitality: PREC-04
owner_role: DutyManager
statutory_escalation_role: GeneralManager
effective_date: 2026-01-01
review_cycle: Annual
related_ontology_entities:
  - AuditoriumZone
  - SeatAllocation
  - GroupBooking
  - Performance
  - StaffShift
  - RetailInventory
  - DealMemo
---

# POL-FOH-02: Venue Safety, Accessibility, and Interval Hospitality

**Organisation:** The Creswell Grand Theatre  
**Document Owner:** Duty Manager (`DutyManager`)  
**Statutory Authority:** UK Licensing Act 2003 (Premises Licence), Regulatory Reform (Fire Safety) Order 2005, Equality Act 2010  
**Applicability:** Front of House (FOH), Duty Management, Box Office, Technical Stage Management, Retail/Bars, and delegated `foh_retail_mcp` worker agents  
**Status:** Active (Tier-A Resident Policy)

---

## 1. Purpose and Dual-Tier Precedence Classification

1.1 This policy defines mandatory statutory safety limits, accessibility capacities, FOH staffing ratios, and interval hospitality procedures for **The Creswell Grand Theatre**.

1.2 **Strict Precedence Split (`ROE-01`):**
- **Sections 2, 3, and 4 (Wheelchair Capacities, Auditorium Safety/Evacuation Clearances, and FOH Usher-to-Patron Ratios)** operate at **Precedence Rank 1 (`PREC-01`)**. They **override all commercial agreements, `DealMemo` revenue targets, Box Office SOPs, Finance policies, and customer requests**. They cannot be waived for commercial convenience.
- **Section 5 (Interval Ice Cream and Hospitality Pre-Orders)** operates at **Precedence Rank 4 (`PREC-04`)** as a standard operational SOP, subject to live stock verification and `POL-FIN-04` payment terms.

1.3 **Elevation of Stricter Production Safety Caps (`ARB-03`):** Where a production's Tier-B `DealMemo` introduces temporary auditorium infrastructure (e.g., skating tracks, thrust stages, camera cranes) that reduces safe seating or wheelchair capacity below the baseline figures in Section 2, the **stricter** limit is automatically elevated to **Rank 1 (`PREC-01`)** enforcement. No `DealMemo` may ever relax a statutory limit above the baselines below.

---

## 2. Auditorium Zone Capacities and Wheelchair Bay Limits (`TRG-SAF-01`)

### 2.1 Standard Auditorium Configuration (`750` Total Seats; `10` Standard Wheelchair Bays)

| `AuditoriumZone` | Standard Seating Capacity | Standard Wheelchair Bay Limit | Step-Free Access & Egress Standard |
| :--- | :---: | :---: | :--- |
| `STALLS` | `420` | **`6` spaces** | Level foyer entry; rear/aisle bays in Rows G & N; minimum clear egress corridor `1,200 mm` |
| `DRESS_CIRCLE` | `210` | **`4` spaces** | Step-free via Foyer Lift A; dedicated fire-refuge bay & Evac+Chair egress point |
| `UPPER_CIRCLE` | `100` | **`0` spaces** | Stepped access only; no compliant step-free emergency evacuation route |
| `BOXES` | `20` | **`0` spaces** | Heritage doors (`< 750 mm` clear opening); unsuitable for wheelchair bays |

2.2 **Hard Wheelchair Allocation Formula:**
- For every `AuditoriumZone` on any `Performance`:
  $$\text{effective\_wheelchair\_capacity} = \min(\text{standard\_wheelchair\_capacity},\ \text{deal\_memo\_wheelchair\_cap})$$
- **Zero Over-Allocation Rule:** A new `WHEELCHAIR_BAY` allocation MUST be rejected if:
  $$\text{wheelchair\_spaces\_booked} + \text{requested\_wheelchair\_spaces} > \text{effective\_wheelchair\_capacity}$$
- Each `WHEELCHAIR_BAY` allocation entitles the patron to `1` adjacent `COMPANION` seat (which counts toward general zone capacity, not wheelchair bay capacity).

2.3 **Evacuation Clearance Verification:**
- Prior to confirming any wheelchair booking, `foh_retail_mcp` must verify `AuditoriumZone.evacuation_clearance_status`:
  - `CLEAR`: Standard booking permitted up to `effective_wheelchair_capacity`.
  - `RESTRICTED_TRACK_CROSSING`: Permitted strictly up to the reduced `effective_wheelchair_capacity` AND requires confirmed `ACCESS_STEWARD` / `evacuation_marshals_assigned` coverage (minimum `1` dedicated access steward when `wheelchair_spaces_booked >= 3` in the affected zone).
  - `BLOCKED`: **Hard halt** on all wheelchair bookings in that zone; emit `HumanEscalationPacket` to `DutyManager`.

---

## 3. Auditorium Infrastructure Overrides and Sightline Safety (`TRG-SAF-02`)

3.1 Whenever `Production.auditorium_config_override == true`:
- The Supervisor **must** mount `contract://productions/{slug}/deal-memo` before any seat map query or allocation.
- **Removed Rows (`AuditoriumZone.removed_rows`):** All seats in removed rows must carry `SeatAllocation.lifecycle_state = BLOCKED_INFRASTRUCTURE`. Any attempt to book them is deterministically blocked.
- **Restricted Sightline / Proximity Warning Rows (`AuditoriumZone.restricted_sightline_rows`):** Seats adjacent to stage tracks, technical desks, or scenic overhang may only be confirmed when `SeatAllocation.sightline_warning_acknowledged == true` is explicitly recorded.

---

## 4. Minimum FOH Usher-to-Patron Safety Ratios (`TRG-FOH-01`)

### 4.1 Mandatory Staffing Ratios
To satisfy Premises Licence emergency evacuation times (`<= 2.5 minutes` to place of safety), the following minimum FOH usher (`StaffShift.department == FOH_USHER`) ratios are enforced:

| Audience Profile | Trigger Condition | Minimum Usher-to-Patron Ratio | Hard Floor |
| :--- | :--- | :---: | :--- |
| **Standard Adult / Mixed Audience** | Cumulative `booked_under_16_count <= 30` | **`1:100`** (`1` usher per `100` patrons, rounded up) | Minimum **`4` FOH ushers** + `1` `DutyManager` per open performance |
| **Under-16 School / Youth Groups** | Single `GroupBooking.under_16_count > 30` OR cumulative `Performance.booked_under_16_count > 30` | **`1:50`** (`1` usher per `50` under-16 patrons, rounded up) | Minimum **`4` FOH ushers** + `1` `DutyManager`; under-16 supervision briefing mandatory |

### 4.2 Deterministic Required Usher Calculation
When total under-16 patrons on a performance exceed `30` (triggering `TRG-FOH-01`):

$$\text{required\_ushers} = \max\left(4,\ \left\lceil \frac{\text{adult\_patrons}}{100} \right\rceil + \left\lceil \frac{\text{under\_16\_patrons}}{50} \right\rceil \right)$$

Otherwise (when total under-16 patrons $\le 30$):

$$\text{required\_ushers} = \max\left(4,\ \left\lceil \frac{\text{total\_patrons}}{100} \right\rceil \right)$$

*Note: Complimentary teachers (`COMPLIMENTARY_TEACHER`) are counted within `adult_patrons`.*

### 4.3 Roster Deficit Enforcement
- Before confirming any group booking triggering `TRG-FOH-01`, `foh_retail_mcp` must inspect `StaffShift` for the target `Performance`.
- If `required_staff_count > assigned_staff_count`:
  1. Flag `StaffShift.lifecycle_state = UNDERSTAFFED_ALERT`.
  2. Calculate the exact usher shortfall (`delta = required_staff_count - assigned_staff_count`).
  3. **Do not** confirm the booking as safety-cleared until additional `FOH_USHER` cover is rostered or the `DutyManager` authorises an operational staffing plan via `HumanEscalationPacket`.
- **Evacuation Marshals:** At least `2` certified evacuation marshals (`evacuation_marshals_assigned >= 2`) must be assigned per open auditorium level.

---

## 5. Interval Ice Cream and Hospitality Pre-Order Rules (`TRG-RET-01` — Rank 4 SOP)

5.1 **Scope:** Applies to group pre-orders of interval ice cream tubs, soft drinks, programmes, and foyer hospitality packages (`RetailInventory`).

5.2 **Mandatory 48-Hour Advance Notice:**
- All group interval hospitality pre-orders must be confirmed at least **`48` hours prior to curtain** (`RetailInventory.preorder_lead_time_hours = 48`).
- Pre-order requests received inside `48` hours of `Performance.performance_datetime` cannot be auto-confirmed and must be escalated to the `DutyManager` for kitchen/freezer feasibility review.

5.3 **Mandatory Live Stock Check and Allocation:**
- Before confirming a pre-order, `foh_retail_mcp` **must** query live `RetailInventory`:
  - Verify `RetailInventory.lifecycle_state NOT IN ['OUT_OF_STOCK', 'DISCONTINUED']`.
  - Verify `RetailInventory.stock_available >= requested_quantity` (where `stock_available = stock_on_hand - stock_reserved`).
- Upon confirmation, the requested quantity is immediately added to `stock_reserved` to prevent double-selling across concurrent school groups.
- If `stock_available < requested_quantity`, never over-commit; offer available quantity or escalate to `DutyManager`.

5.4 **Standard Pricing, Allergens, and Payment:**
- Published standard price for interval ice cream tubs (120ml Vanilla, Strawberry, and Dairy-Free Sorbet): **`£2.50` per tub** (VAT inclusive).
- For school and youth bookings (`SCHOOL_PRIMARY`, `SCHOOL_SECONDARY`, `YOUTH_GROUP`), Box Office must communicate `RetailInventory.allergen_flags` (e.g., `MILK`, `EGGS`, `MAY_CONTAIN_NUTS`) and record dairy-free/allergen substitutions no later than `48` hours before curtain.
- Hospitality pre-orders are billed on the same payment schedule as the parent `GroupBooking` under `POL-FIN-04`.

---

## 6. Hard Numerical Threshold Summary (Cognitive MCP Reference)

```yaml
policy_id: POL-FOH-02
precedence_rank_safety: 1
precedence_rank_hospitality: 4
thresholds:
  standard_auditorium_capacity:
    STALLS: 420
    DRESS_CIRCLE: 210
    UPPER_CIRCLE: 100
    BOXES: 20
    TOTAL: 750
  standard_wheelchair_capacity:
    STALLS: 6
    DRESS_CIRCLE: 4
    UPPER_CIRCLE: 0
    BOXES: 0
    TOTAL: 10
  min_egress_corridor_width_mm: 1200
  max_evacuation_time_minutes: 2.5
  standard_usher_ratio_patrons_per_usher: 100
  under_16_trigger_threshold_patrons: 30
  under_16_usher_ratio_patrons_per_usher: 50
  min_foh_ushers_floor: 4
  min_duty_managers_per_performance: 1
  min_evacuation_marshals_per_level: 2
  restricted_track_access_steward_threshold_wheelchairs: 3
  hospitality_preorder_min_notice_hours: 48
  standard_ice_cream_tub_price_gbp: 2.50
```
