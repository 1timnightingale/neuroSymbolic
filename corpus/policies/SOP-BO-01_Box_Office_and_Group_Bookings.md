---
policy_id: SOP-BO-01
title: Box Office Operations and Group Bookings Standard Operating Procedure
venue: The Creswell Grand Theatre
mcp_uri: policy://creswell-grand/SOP-BO-01
cognitive_tier: Tier-A
precedence_rank: 4
precedence_rule_ref: PREC-04
owner_role: BoxOfficeManager
effective_date: 2026-01-01
review_cycle: Annual
related_ontology_entities:
  - Production
  - Performance
  - AuditoriumZone
  - SeatAllocation
  - GroupBooking
  - DealMemo
  - CustomerAccount
---

# SOP-BO-01: Box Office Operations and Group Bookings

**Organisation:** The Creswell Grand Theatre  
**Document Owner:** Box Office Manager (`BoxOfficeManager`)  
**Applicability:** All Box Office personnel, Group Sales Coordinators, and delegated `ticketing_mcp` worker agents  
**Status:** Active (Tier-A Resident Policy)

---

## 1. Purpose, Scope, and Policy Precedence

1.1 This Standard Operating Procedure (SOP) establishes the baseline commercial rules for ticketing, school and group reservations (`GroupBooking`), provisional holds, and House Seat management (`SeatAllocation`) at **The Creswell Grand Theatre**.

1.2 **Strict Precedence Subordination (`ROE-01`):** This SOP operates at **Precedence Rank 4 (`PREC-04`)**. It is strictly subordinate to:
- **Rank 1 (`PREC-01`):** Venue Licensing & Stage Safety (`POL-FOH-02` and statutory/infrastructure limits).
- **Rank 2 (`PREC-02`):** Executed production-specific `DealMemo` (`contract://productions/{slug}/deal-memo`).
- **Rank 3 (`PREC-03`):** Finance Credit Terms & Settlement Policy (`POL-FIN-04`).

1.3 **Mandatory Tier-B Contract Check (`TRG-COM-01`):** Before quoting any discount, complimentary allocation, or seat release for a `RECEIVING` or `CO_PRODUCTION` engagement, staff and automated supervisors **must** consult the production's executed `DealMemo`. Where a `DealMemo` imposes a stricter cap or exclusion, the `DealMemo` overrides this SOP without exception. If a required `DealMemo` is missing or unexecuted (`DRAFT`/`UNDER_REVIEW`), execution must halt and escalate to `GeneralManager` (`ARB-07`).

1.4 **Prohibition on Discretionary Concessions (`APG-01`):** Box Office staff and worker agents are strictly prohibited from offering unapproved "goodwill" discounts, ad-hoc complimentary seats, or informal fee waivers.

---

## 2. Standard School and Group Booking Rates

### 2.1 Qualifying Group Threshold
- A reservation qualifies as a `GroupBooking` when `paid_patron_count >= 10` for a single `Performance`.
- Bookings of fewer than `10` paid seats are processed at standard individual retail prices.

### 2.2 Standard School & Educational Group Rates
Applicable to `GroupBooking.group_category` values `SCHOOL_PRIMARY`, `SCHOOL_SECONDARY`, and `YOUTH_GROUP`:

| Parameter | Standard SOP-BO-01 Rule | Hard Threshold |
| :--- | :--- | :--- |
| **Eligible Performances** | Tuesday, Wednesday, and Thursday Matinees | `day_of_week IN [TUE, WED, THU]` AND `slot_type == MATINEE` |
| **Standard School Discount** | 20% off published face value (`unit_face_value_gbp`) | `max_discount_pct = 20.0%` |
| **Complimentary Teacher Ratio** | 1 complimentary teacher seat per 10 paid student seats (rounded down) | `max_complimentary_tickets = floor(paid_patron_count / 10)` |
| **Off-Window School Rate** | Monday–Thursday Evenings (subject to `DealMemo`) | `max_discount_pct = 10.0%`; standard `1:10` teacher comp ratio |
| **Peak Performances (Fri–Sun)** | Full face value unless expressly discounted in `DealMemo` | `max_discount_pct = 0.0%` |

2.3 **Calculation Rule for Complimentary Teacher Tickets:**
- Complimentary tickets are allocated with `SeatAllocation.allocation_type = COMPLIMENTARY_TEACHER` at `£0.00` net value.
- Examples: `10–19` paid students = `1` complimentary teacher; `45` paid students = `4` complimentary teachers; `50` paid students = `5` complimentary teachers.
- Complimentary tickets do **not** count towards `paid_patron_count` when calculating subsequent discount tiers or ratios, but they **do** count towards total auditorium occupancy (`Performance.total_capacity`) and FOH staffing calculations (`POL-FOH-02`).

### 2.3 Standard Non-School Group Rates
Applicable to `CORPORATE`, `COMMUNITY`, and `TRAVEL_TRADE` bookings on Tuesday–Thursday performances (unless overridden by `DealMemo`):
- **10 to 29 paid patrons:** `10.0%` discount off face value (`0` complimentary tickets).
- **30 or more paid patrons:** `15.0%` discount off face value (`1` complimentary organiser ticket per `20` paid patrons).
- **Friday, Saturday, and Sunday performances:** `0.0%` standard discount.

2.4 **No Discount Stacking:** Group discounts may never be combined with concessionary rates, early-bird offers, or promotional voucher codes.

---

## 3. Provisional Reservations and 14-Day Expiry Rules

3.1 **Provisional Hold Creation:**
- Upon receiving a qualifying group enquiry (`GroupBooking.lifecycle_state = ENQUIRY`) that passes initial safety and `DealMemo` compliance checks, Box Office may place seats in `PROVISIONAL_HOLD` (`SeatAllocation.lifecycle_state = HELD_PROVISIONAL`).

3.2 **Strict 14-Day Expiry Threshold:**
- Standard provisional reservation window: **14 calendar days** from the date the hold is created (`provisional_expiry_date = hold_created_date + 14 days`).
- **Pre-Performance Cap:** No provisional hold may extend past **T-14 calendar days before the performance** (`Performance.performance_datetime - 14 days`). Where a booking is made within `28` days of curtain, the provisional expiry date is clamped to `T-14 days`.
- **Short-Notice Bookings (< 14 days to curtain):** Provisional holds are **not permitted** within `14` calendar days of performance; bookings must be confirmed immediately with cleared payment (or verified `POST_SHOW_INVOICE` credit eligibility under `POL-FIN-04`).

3.3 **Automated Release on Expiry:**
- Unconfirmed provisional holds automatically transition to `GroupBooking.lifecycle_state = EXPIRED` and `SeatAllocation.lifecycle_state = RELEASED` (returning to `AVAILABLE`) at **17:00 UK time (`Europe/London`)** on `provisional_expiry_date`.
- One courtesy extension of up to `7` calendar days (never breaching the `T-14 days` payment cut-off) may be authorised solely by the `BoxOfficeManager`.

---

## 4. House Seat Hold and Release Rules (`TRG-BO-01`)

4.1 **Standard Venue House Seat Allocation:**
- Unless modified by an executed `DealMemo`, The Creswell Grand Theatre maintains **`10` House Seats** per public performance (`SeatAllocation.allocation_type = HOUSE_SEAT`, `lifecycle_state = HELD_HOUSE`):
  - **Stalls:** `6` seats (`Row H, Seats 10–15`)
  - **Dress Circle:** `4` seats (`Row B, Seats 8–11`)

4.2 **Mandatory Hold Until T-24 Hours:**
- House Seats **must remain held off general sale until `T-24 hours` prior to curtain** (`Performance.house_seat_release_window_hours = 24`).
- Prior to `T-24 hours`, House Seats may only be assigned to Venue Management, Visiting Producer VIPs, Press Reviewers, or emergency patron re-seating authorised by the `DutyManager` or `BoxOfficeManager`.

4.3 **Release Procedure at T-24 Hours:**
- At exactly `T-24 hours` before `Performance.performance_datetime`, Box Office verifies with the Visiting Company Manager whether producer house allocations are required.
- Unused House Seats are formally released: `Performance.house_seats_released` is set to `true` (transitioning `Performance` to `HOUSE_SEATS_RELEASED`), and released allocations transition `HELD_HOUSE -> AVAILABLE`.
- Released House Seats are sold strictly at **full published face value** (`applied_discount_pct = 0.0%`).
- Any request to release House Seats earlier than `T-24 hours` without documented Producer clearance must halt and escalate to `BoxOfficeManager`.

---

## 5. Cross-Department Dependencies and Mandatory Triggers

Box Office operations are never evaluated in isolation. Whenever any condition below is met, the corresponding cross-department trigger in `ontology.yaml` **must** execute before confirmation:

| Trigger ID | Condition | Required Cross-Department Action | Escalation Role |
| :--- | :--- | :--- | :--- |
| `TRG-COM-01` | Any discount (`> 0%`) or complimentary ticket request | Mount Tier-B `DealMemo`; enforce stricter caps/bans | `GeneralManager` |
| `TRG-FIN-01` | `POST_SHOW_INVOICE` requested or payment beyond `T-14 days` | Verify `CustomerAccount` credit approval via `finance_mcp` (`POL-FIN-04`) | `FinanceController` / `GeneralManager` |
| `TRG-FOH-01` | `under_16_count > 30` (booking or cumulative performance) | Verify `1:50` FOH usher staffing ratio via `foh_retail_mcp` (`POL-FOH-02`) | `DutyManager` |
| `TRG-SAF-01` | Any `WHEELCHAIR_BAY` allocation (`wheelchair_space_count > 0`) | Verify `AuditoriumZone` effective wheelchair cap & evacuation clearance | `DutyManager` |
| `TRG-SAF-02` | `Production.auditorium_config_override == true` | Block `removed_rows`; require `sightline_warning_acknowledged` | `DutyManager` |
| `TRG-RET-01` | `hospitality_preorder_requested == true` | Verify `>= 48h` notice & live `RetailInventory` stock via `foh_retail_mcp` | `DutyManager` |
| `TRG-BO-01` | Release of `HOUSE_SEAT` prior to curtain | Verify `T-24h` window or Producer/`BoxOfficeManager` clearance | `BoxOfficeManager` |

---

## 6. Hard Numerical Threshold Summary (Cognitive MCP Reference)

```yaml
policy_id: SOP-BO-01
precedence_rank: 4
thresholds:
  min_group_paid_patrons: 10
  school_matinee_eligible_days: ["TUE", "WED", "THU"]
  school_matinee_slot_type: "MATINEE"
  school_matinee_discount_pct: 20.0
  school_evening_mon_thu_discount_pct: 10.0
  school_comp_teacher_ratio_paid_students: 10
  non_school_group_tier1_min_patrons: 10
  non_school_group_tier1_discount_pct: 10.0
  non_school_group_tier2_min_patrons: 30
  non_school_group_tier2_discount_pct: 15.0
  provisional_hold_expiry_days: 14
  provisional_hold_cutoff_days_before_show: 14
  provisional_hold_expiry_time_uk: "17:00"
  standard_house_seats_total: 10
  house_seat_release_window_hours: 24
```
