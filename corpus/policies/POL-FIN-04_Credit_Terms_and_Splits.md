---
policy_id: POL-FIN-04
title: Credit Terms, Invoicing Eligibility, Box Office Splits, and Contra Charges Policy
venue: The Creswell Grand Theatre
mcp_uri: policy://creswell-grand/POL-FIN-04
cognitive_tier: Tier-A
precedence_rank: 3
precedence_rule_ref: PREC-03
owner_role: FinanceController
override_authority: GeneralManager
effective_date: 2026-01-01
review_cycle: Annual
related_ontology_entities:
  - CustomerAccount
  - GroupBooking
  - DealMemo
  - Production
  - Performance
---

# POL-FIN-04: Credit Terms, Box Office Splits, and Contra Charges

**Organisation:** The Creswell Grand Theatre  
**Document Owner:** Finance Controller (`FinanceController`)  
**Policy Waiver Authority:** General Manager (`GeneralManager`) — written `gm_override_approval_ref` mandatory  
**Applicability:** Finance Department, Box Office Group Sales, Visiting Company Settlement Clerks, and delegated `finance_mcp` worker agents  
**Status:** Active (Tier-A Resident Policy)

---

## 1. Purpose, Scope, and Precedence

1.1 This policy governs customer credit vetting, post-show invoicing eligibility, pre-payment deadlines, receiving-house box office settlement splits (`First-Call` / `Second-Call`), and allowable `Contra Charges` for **The Creswell Grand Theatre**.

1.2 **Precedence Rule (`PREC-03`):** Finance `CreditTerms` in Section 2 **override all customer payment requests and standard Box Office SOPs (`SOP-BO-01`)** unless a formal written waiver has been issued by the `GeneralManager` (verified via `GroupBooking.gm_override_approval_ref`).

1.3 **Subordination:** This policy is subordinate to Rank 1 Venue Licensing & Stage Safety (`PREC-01`). For production settlement splits and contra deductions (Sections 3–4), an executed Tier-B `DealMemo` (`PREC-02`) governs exact percentages and guarantees for that specific `Production`.

---

## 2. Customer Credit Terms and Post-Show Invoicing Eligibility (`TRG-FIN-01`)

### 2.1 Mandatory Criteria for Post-Show Invoicing (`POST_SHOW_INVOICE`)
Post-show invoicing is strictly restricted. A `GroupBooking` may be approved for `payment_method_requested == POST_SHOW_INVOICE` **only if all five conditions below are verified as true** via `finance_mcp`:

1. **Eligible Account Type:** `CustomerAccount.account_type` is strictly `LEA_SCHOOL` (UK Local Education Authority maintained school) or `VETTED_CORPORATE`.
2. **Active Standing:** `CustomerAccount.account_status == ACTIVE`. Accounts with status `NEW`, `VETTING_IN_PROGRESS`, `CREDIT_HOLD`, `SUSPENDED`, or `CLOSED` are strictly ineligible.
3. **Formal Credit Approval:** `CustomerAccount.credit_approved == true` AND `CustomerAccount.post_show_invoicing_eligible == true`.
4. **Credit Headroom Compliance:** `CustomerAccount.current_balance_gbp + GroupBooking.total_net_gbp <= CustomerAccount.credit_limit_gbp`.
5. **Valid Purchase Order:** An official school/corporate Purchase Order (PO) number is logged prior to confirmation.

2.2 **Approved Credit Account Payment Terms:**
- Post-show invoices are raised within **`3` working days** after `Performance.lifecycle_state` reaches `COMPLETED`.
- Standard invoice settlement period: **Net `30` calendar days** from invoice date (`CustomerAccount.payment_terms_days = 30`).
- Accounts exceeding `45` days overdue are automatically moved to `CREDIT_HOLD`.

### 2.3 Mandatory Pre-Payment Rule (All Non-Eligible Accounts)
- **Universal 14-Day Pre-Payment Cut-Off:** Every organisation or individual not satisfying Section 2.1 — including **`NEW` schools**, unvetted academies/independent schools, charities, community groups, travel trade without active credit, and individual patrons — **must remit 100% cleared payment (BACS or payment card) at least `14` calendar days prior to the performance** (`payment_due_days_before_show = 14`).
- **Late Bookings (`< 14` days prior to curtain):** Full cleared payment is required immediately upon confirmation (`0` days credit).
- **No Unpaid Ticket Release:** Tickets for non-credit accounts must never be printed, dispatched, or released for admission until cleared funds are reconciled.

### 2.4 Exception Handling and Waiver Prohibition (`APG-02`)
- Box Office staff and automated agents **must never** promise post-show invoicing to a `NEW` or `credit_approved == false` account, nor confirm tickets pending future credit approval.
- **Credit Vetting / Limit Increase Requests:** Route via `HumanEscalationPacket` to `FinanceController` (standard LEA/corporate credit vetting requires `5` working days and trade/LEA verification).
- **One-Off CreditTerms Policy Waiver:** Only the `GeneralManager` may waive the 14-day pre-payment requirement. Without a verified `gm_override_approval_ref`, execution must enforce pre-payment or halt and emit a `HumanEscalationPacket` targeting `GeneralManager` (with `secondary_notify_roles: [FinanceController, BoxOfficeManager]`).

---

## 3. Box Office Settlement: First-Call and Second-Call Split Mechanics (`TRG-FIN-02`)

### 3.1 Definition of Net Box Office Receipts (NBOR)
All receiving-house splits are calculated strictly on **Net Box Office Receipts (NBOR)**:

$$\text{NBOR} = \text{Gross Ticket Receipts} - \text{Applicable VAT} - \text{Venue Restoration Levy}$$

- **UK VAT:** Deducted at the prevailing HMRC standard rate (`20.0%`) where the production is VAT-taxable (excluding verified cultural-exemption engagements).
- **Venue Restoration Levy:** **`£1.50` per paid ticket**, ring-fenced `100%` to The Creswell Grand Theatre Capital Maintenance Fund and excluded from producer splits.

### 3.2 Standard Split Structures
The exact commercial structure is governed by the production's executed `DealMemo` (`DealMemo.deal_structure`):

1. **First-Call Guarantee + Split (`FIRST_CALL_SPLIT`):**
   - Step 1: The contracted weekly **First-Call Guarantee** (`DealMemo.first_call_guarantee_gbp`) is allocated first from NBOR to the guaranteed party (typically the Visiting Producer on touring commercial engagements, or the Venue on minimum-hire risk deals, as specified in the `DealMemo`).
   - Step 2: Remaining NBOR above the First-Call threshold is split strictly per `DealMemo.producer_split_pct` and `DealMemo.venue_split_pct` (must sum to `100.0%`).
2. **First-Call / Second-Call Split (`GUARANTEE_VS_SPLIT`):**
   - Step 1: Satisfy **First-Call** (e.g., Producer guarantee).
   - Step 2: Satisfy **Second-Call** (e.g., Venue fixed weekly operating call — standard benchmark `£3,000` per week for full-stage musicals, `£2,000` for plays).
   - Step 3: Remaining NBOR above First-Call + Second-Call is distributed at the contracted split ratio.
3. **Straight Split (`STRAIGHT_SPLIT`):**
   - NBOR is split from pound one at the contracted percentages (venue benchmark for mid-scale receiving productions where not otherwise specified: **`70%` Producer / `30%` Venue**).

### 3.3 Settlement Schedule
- **Provisional Box Office Return:** Issued to the Visiting Producer within **`48` hours** of final curtain (`Production.lifecycle_state = CLOSED`).
- **Final Reconciliation & Remittance:** Signed settlement statement and BACS transfer completed within **`14` working days** of run closure (`Production.lifecycle_state = SETTLED`).

---

## 4. Allowable Contra Charges (`DealMemo.allowable_contra_charges`)

4.1 **Definition:** Contra Charges are direct, verifiable production-attributable costs incurred by The Creswell Grand Theatre that are deducted from the Visiting Producer's gross settlement share prior to final remittance.

4.2 **Standard Allowable Contra Charges:**
Only categories explicitly listed below **and** present in `DealMemo.allowable_contra_charges` may be deducted:

| Contra Code | Category | Standard Rate / Cap | Notes |
| :--- | :--- | :--- | :--- |
| `PRS_FEES` | PRS for Music Public Performance Royalty | `3.0%`–`4.2%` of NBOR (musicals); `1.0%` of NBOR (incidental music in plays) | Charged at exact UK PRS Theatre Tariff T invoice value |
| `CARD_COMMISSION` | Merchant Payment Card Processing Fee | Actual blended acquiring rate (`2.2%`), **capped at `2.5%`** of gross card sales | Applied strictly to card-settled ticket volume |
| `TECHNICAL_STAFFING_RECHARGE` | Additional Stage, Rigging, LX/Sound & Track Crew | `£28.00/hr` standard; `£42.00/hr` overtime, overnight (`23:00–07:00`), Sundays & Bank Holidays | Applies only to hours above standard in-house crew complement defined in technical rider |
| `MARKETING_RECHARGE` | Approved Joint Publicity & Print Spend | At cost, strictly capped at written Marketing Budget Cap | Requires pre-approved PO from Visiting Producer |
| `PROGRAMME_COMMISSION` | FOH Programme Sales Commission | `25.0%` of gross programme sales | Applies where venue FOH staff sell producer-supplied programmes |

4.3 **Prohibited Deductions & Dispute Protocol:**
- Unitemised venue overheads, general FOH usher staffing within standard operating complement, and unapproved marketing costs may **not** be charged as contras.
- Any discrepancy between actual incurred charges and `DealMemo.allowable_contra_charges` must halt transition to `SETTLED` and emit a `HumanEscalationPacket` to `FinanceController`.

---

## 5. Hard Numerical Threshold Summary (Cognitive MCP Reference)

```yaml
policy_id: POL-FIN-04
precedence_rank: 3
thresholds:
  post_show_invoice_eligible_account_types: ["LEA_SCHOOL", "VETTED_CORPORATE"]
  post_show_invoice_required_status: "ACTIVE"
  post_show_invoice_requires_credit_approved: true
  approved_credit_payment_terms_days: 30
  credit_hold_overdue_days: 45
  non_credit_prepayment_days_before_show: 14
  credit_vetting_sla_working_days: 5
  venue_restoration_levy_gbp_per_ticket: 1.50
  uk_vat_standard_rate_pct: 20.0
  default_benchmark_producer_split_pct: 70.0
  default_benchmark_venue_split_pct: 30.0
  provisional_return_hours_post_close: 48
  final_settlement_working_days: 14
  card_commission_standard_pct: 2.2
  card_commission_max_cap_pct: 2.5
  prs_musical_tariff_range_pct: [3.0, 4.2]
  prs_play_incidental_tariff_pct: 1.0
  tech_staff_recharge_standard_gbp_hr: 28.00
  tech_staff_recharge_overtime_gbp_hr: 42.00
  policy_waiver_authority: "GeneralManager"
```
