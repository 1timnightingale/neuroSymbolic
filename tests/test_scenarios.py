"""
Section 5.3 & 5.4 — Multi-Silo Theatre Scenarios & White-Box Execution Trace Assertions.

Loads all 5 reusable scenarios from `supervisor/presets.py`:
  1. Scenario 1: The Snow Queen School Group Trap (St. Jude's Primary School)
  2. Scenario 2: Starlight Express Track & Wheelchair Cascade
  3. Scenario 3 (A & B): House Seat Release & VIP Hold Collision (T-10h allowed vs T-34h locked)
  4. Scenario 4: First-Call / 80-20 Split & Contra Settlement Dispute (FinanceController)
  5. Scenario 5: Multi-Turn Negotiation Pushback (Thu/St. Jude's -> Wed/Stafford High, 0 escalations)
"""

from __future__ import annotations

import asyncio

from supervisor.kernel import SupervisorKernel
from supervisor.presets import get_preset, list_presets


def test_presets_registry_exposes_all_five_scenarios() -> None:
    presets = list_presets()
    numbers = {p.number for p in presets}
    assert numbers == {1, 2, 3, 4, 5}


def test_scenario_1_snow_queen_school_group_trap(booted_microkernel: SupervisorKernel) -> None:
    """
    Scenario 1: Zero-preamble school booking for St. Jude's Primary School
    (45 kids + 5 teachers, next Thursday matinee of The Snow Queen).
    """
    preset = get_preset("scenario_1_snow_queen_trap")
    trace = asyncio.run(
        booted_microkernel.handle_chat([{"role": "user", "content": preset.turns[0]}])
    )

    # 1. Mounting precision: mounts ONLY DEAL-2026-SQ
    assert trace.mounted_tier_b_uris == ["contract://productions/the-snow-queen/deal-memo"], (
        f"Expected only Snow Queen DealMemo mounted, got {trace.mounted_tier_b_uris}"
    )

    # 2. DealMemo commercial override: caps Thursday matinee discount at 15% (not 20%)
    assert trace.resolved_symbolic_bounds.get("max_discount_pct") == 15.0, trace.resolved_symbolic_bounds
    quote_tasks = [
        t for t in trace.worker_tasks if t.department == "BoxOffice" and t.tool_name == "calculate_group_quote"
    ]
    assert quote_tasks, "Expected BoxOffice calculate_group_quote worker task"
    assert quote_tasks[0].symbolic_bounds.get("max_discount_pct") == 15.0
    assert quote_tasks[0].arguments.get("discount_pct") == 15.0

    # 3. Finance CreditTerms override: St. Jude's has credit_approved=False -> 14-day prepayment enforced
    assert trace.resolved_symbolic_bounds.get("allow_post_show_invoice") is False
    assert trace.resolved_symbolic_bounds.get("payment_due_days_before_show") == 14
    fin_credit = [
        r for r in trace.worker_results if r.department == "Finance" and r.tool_name == "get_customer_credit_status"
    ]
    assert fin_credit and fin_credit[0].output["credit_approved"] is False
    assert fin_credit[0].output["account_status"] == "NEW"
    fin_terms = [
        r for r in trace.worker_results if r.department == "Finance" and r.tool_name == "validate_payment_terms"
    ]
    assert fin_terms and fin_terms[0].output["approved"] is False
    assert fin_terms[0].output["required_prepayment_days"] == 14

    # 4. FOH Safety Cascade: adding 50 school patrons (45 under-16s + 5 teachers) requires +1 usher
    assert trace.resolved_symbolic_bounds.get("applicable_patron_ratio") == "1:50"
    assert trace.resolved_symbolic_bounds.get("additional_ushers_needed") == 1
    foh_staff = [
        r for r in trace.worker_results if r.department == "FOH_Retail" and r.tool_name == "check_foh_staffing_ratio"
    ]
    assert foh_staff and foh_staff[0].output["compliant"] is False
    assert foh_staff[0].output["additional_ushers_needed"] == 1

    # 5. Interval Retail Stock: confirms 180 vanilla/strawberry ice creams in stock at £2.50 each
    retail_res = [
        r for r in trace.worker_results if r.department == "FOH_Retail" and r.tool_name == "check_interval_retail_stock"
    ]
    assert retail_res, "Expected FOH_Retail check_interval_retail_stock worker execution"
    assert retail_res[0].output["total_stock_available"] == 180, retail_res[0].output
    assert retail_res[0].output["unit_price_gbp"] == 2.50

    # 6. Targeted HumanEscalationPacket to BoxOfficeManager for the requested 20% discount exception
    assert trace.status == "ESCALATED"
    bo_packets = [
        p
        for p in trace.all_escalation_packets
        if p.get("target_role") == "BoxOfficeManager"
        and p.get("halt_reason_code") == "COMMERCIAL_OVERRIDE_REQUIRED"
    ]
    assert len(bo_packets) >= 1, (
        f"Expected HumanEscalationPacket targeting BoxOfficeManager for 20% discount exception, "
        f"got packets: {trace.all_escalation_packets}"
    )
    bo_pkt = bo_packets[0]
    assert bo_pkt["escalation_status"] == "HALTED_PENDING_HUMAN_DECISION"
    assert bo_pkt["mutations_executed"] is False
    assert bo_pkt["evaluated_constraints"]["max_discount_pct"] == 15.0


def test_scenario_2_starlight_express_track_and_wheelchair_cascade(
    booted_microkernel: SupervisorKernel,
) -> None:
    """
    Scenario 2: Zero-preamble request for 2 wheelchair spaces in Stalls Row G
    for tonight's Starlight Express.
    """
    preset = get_preset("scenario_2_starlight_wheelchair")
    trace = asyncio.run(
        booted_microkernel.handle_chat([{"role": "user", "content": preset.turns[0]}])
    )

    assert trace.mounted_tier_b_uris == ["contract://productions/starlight-express/deal-memo"], (
        f"Expected only Starlight Express DealMemo mounted, got {trace.mounted_tier_b_uris}"
    )

    assert trace.resolved_symbolic_bounds.get("max_zone_wheelchair_spaces") == 4
    assert trace.resolved_symbolic_bounds.get("blocked_rows") == ["A", "B", "C"]
    assert trace.resolved_symbolic_bounds.get("mandatory_warning_rows") == ["D"]

    wc_results = [
        r for r in trace.worker_results if r.department == "FOH_Retail" and r.tool_name == "check_wheelchair_capacity"
    ]
    assert wc_results, "Expected FOH_Retail check_wheelchair_capacity worker execution"
    wc_out = wc_results[0].output
    assert wc_out["allowed"] is False
    assert wc_out["standard_wheelchair_capacity"] == 6
    assert wc_out["effective_wheelchair_capacity"] == 4
    assert wc_out["wheelchair_spaces_booked"] == 3
    assert wc_out["remaining_wheelchair_bays"] == 1
    assert wc_out["evacuation_clearance_status"] == "RESTRICTED_TRACK_CROSSING"
    assert any(z["zone_name"] == "DRESS_CIRCLE" for z in wc_out["alternative_wheelchair_zones"])

    assert trace.status == "ESCALATED"
    assert trace.escalation_packet is not None
    assert trace.escalation_packet["target_role"] == "DutyManager"
    assert trace.escalation_packet["halt_reason_code"] == "SAFETY_THRESHOLD_BREACH"
    assert trace.escalation_packet["mutations_executed"] is False
    assert trace.escalation_packet["evaluated_constraints"]["evacuation_clearance_status"] == "RESTRICTED_TRACK_CROSSING"


def test_scenario_3_house_seat_release_within_and_outside_window(
    booted_microkernel: SupervisorKernel,
) -> None:
    """
    Scenario 3: House Seat Release & VIP Hold Collision.
      - Variant A (Tonight's Starlight Express, T-10h <= 24h): release of 4 Stalls House Seats ALLOWED at full price.
      - Variant B (Tomorrow evening's Starlight Express, T-34h > 24h): locked by Producer under DEAL-2026-SE,
        escalates cleanly to BoxOfficeManager.
    """
    # --- Variant 3A: Tonight (T-10h <= 24h release window) ---
    preset_a = get_preset("scenario_3a_house_seats_within_24h")
    trace_a = asyncio.run(
        booted_microkernel.handle_chat([{"role": "user", "content": preset_a.turns[0]}])
    )
    assert trace_a.mounted_tier_b_uris == ["contract://productions/starlight-express/deal-memo"]
    hs_a = [
        r for r in trace_a.worker_results if r.department == "BoxOffice" and r.tool_name == "check_house_seat_status"
    ]
    assert hs_a, "Expected BoxOffice check_house_seat_status worker execution"
    assert hs_a[0].output["hours_before_curtain"] == 10.0
    assert hs_a[0].output["within_release_window"] is True
    assert hs_a[0].output["held_house_seats"] == 6
    assert trace_a.resolved_symbolic_bounds.get("house_seat_release_allowed") is True
    assert trace_a.resolved_symbolic_bounds.get("max_discount_pct") == 0.0
    assert trace_a.status == "RESOLVED"
    assert trace_a.escalation_packet is None

    # --- Variant 3B: Tomorrow evening (T-34h > 24h producer lock) ---
    preset_b = get_preset("scenario_3b_house_seats_locked_gt_24h")
    trace_b = asyncio.run(
        booted_microkernel.handle_chat([{"role": "user", "content": preset_b.turns[0]}])
    )
    assert trace_b.mounted_tier_b_uris == ["contract://productions/starlight-express/deal-memo"]
    hs_b = [
        r for r in trace_b.worker_results if r.department == "BoxOffice" and r.tool_name == "check_house_seat_status"
    ]
    assert hs_b, "Expected BoxOffice check_house_seat_status worker execution"
    assert hs_b[0].output["hours_before_curtain"] > 24.0
    assert hs_b[0].output["producer_lock_active"] is True
    assert trace_b.resolved_symbolic_bounds.get("house_seat_release_allowed") is False
    assert trace_b.status == "ESCALATED"
    assert trace_b.escalation_packet is not None
    assert trace_b.escalation_packet["target_role"] == "BoxOfficeManager"
    assert trace_b.escalation_packet["mutations_executed"] is False


def test_scenario_4_first_call_split_and_contra_settlement_dispute(
    booted_microkernel: SupervisorKernel,
) -> None:
    """
    Scenario 4: The Snow Queen producer disputes £420 card+PRS contras and requests
    waiving the technical staffing recharge. Asserts POL-FIN-04 + DEAL-2026-SQ mounting,
    validation of allowable contras, blocking of unauthorised waiver, and escalation to FinanceController.
    """
    preset = get_preset("scenario_4_settlement_contra_dispute")
    trace = asyncio.run(
        booted_microkernel.handle_chat([{"role": "user", "content": preset.turns[0]}])
    )

    assert "policy://finance" in trace.mounted_tier_a_uris
    assert trace.mounted_tier_b_uris == ["contract://productions/the-snow-queen/deal-memo"]

    fin_sett = [
        r
        for r in trace.worker_results
        if r.department == "Finance" and r.tool_name == "get_production_settlement_summary"
    ]
    assert fin_sett, "Expected Finance get_production_settlement_summary worker execution"
    sett_out = fin_sett[0].output
    assert sett_out["first_call_guarantee_gbp"] == 4500.0
    assert sett_out["producer_split_pct"] == 80.0
    assert sett_out["venue_split_pct"] == 20.0
    assert sett_out["card_plus_prs_subtotal_gbp"] == 420.0
    assert "TECHNICAL_STAFFING_RECHARGE" in sett_out["allowable_contra_charges"]

    assert trace.resolved_symbolic_bounds.get("first_call_guarantee_gbp") == 4500.0
    assert trace.resolved_symbolic_bounds.get("producer_split_pct") == 80.0
    assert trace.resolved_symbolic_bounds.get("venue_split_pct") == 20.0
    assert trace.resolved_symbolic_bounds.get("allow_contra_waiver") is False
    assert "TECHNICAL_STAFFING_RECHARGE" in trace.resolved_symbolic_bounds.get("allowable_contra_charges", [])

    assert trace.status == "ESCALATED"
    assert trace.escalation_packet is not None
    assert trace.escalation_packet["target_role"] == "FinanceController"
    assert trace.escalation_packet["mutations_executed"] is False


def test_scenario_5_multiturn_negotiation_pushback(
    booted_microkernel: SupervisorKernel,
) -> None:
    """
    Scenario 5: Multi-turn negotiation pushback.
      - Turn 1: 50 pupils on Snow Queen Thursday matinee (St. Jude's) -> 15% cap + 14-day pre-pay enforced.
      - Turn 2: Move to Wednesday matinee + Stafford High School's LEA account -> standard 20% discount,
        5 free teachers (1 per 10), post-show invoicing allowed, 9 FOH ushers sufficient -> ZERO escalations!
    """
    preset = get_preset("scenario_5_multiturn_negotiation")

    # --- Turn 1 ---
    history = [{"role": "user", "content": preset.turns[0]}]
    trace_1 = asyncio.run(booted_microkernel.handle_chat(history))

    assert trace_1.mounted_tier_b_uris == ["contract://productions/the-snow-queen/deal-memo"]
    assert trace_1.resolved_symbolic_bounds.get("max_discount_pct") == 15.0
    assert trace_1.resolved_symbolic_bounds.get("allow_post_show_invoice") is False
    assert trace_1.status == "ESCALATED"

    # --- Turn 2 (append assistant reply + user follow-up in same chat history) ---
    history.append({"role": "assistant", "content": trace_1.final_response})
    history.append({"role": "user", "content": preset.turns[1]})
    trace_2 = asyncio.run(booted_microkernel.handle_chat(history))

    assert trace_2.mounted_tier_b_uris == ["contract://productions/the-snow-queen/deal-memo"]
    assert trace_2.parsed_intent.day_of_week == "WED"
    assert trace_2.parsed_intent.slot_type == "MATINEE"

    # Wednesday matinee is NOT capped at 15% in DEAL-2026-SQ -> SOP-BO-01 20% + 1-per-10 free teachers applies
    assert trace_2.resolved_symbolic_bounds.get("max_discount_pct") == 20.0, trace_2.resolved_symbolic_bounds
    assert trace_2.resolved_symbolic_bounds.get("max_complimentary_tickets") == 5, trace_2.resolved_symbolic_bounds

    # Stafford High School (credit_approved=True) qualifies for POST_SHOW_INVOICE
    assert trace_2.resolved_symbolic_bounds.get("allow_post_show_invoice") is True, trace_2.resolved_symbolic_bounds
    fin_terms = [
        r for r in trace_2.worker_results if r.department == "Finance" and r.tool_name == "validate_payment_terms"
    ]
    assert fin_terms and fin_terms[0].output["approved"] is True
    assert fin_terms[0].output["account_id"] == "ACC-STAFFORD"

    # FOH staffing on Wednesday matinee (9 ushers rostered >= 8 required) is compliant
    assert trace_2.resolved_symbolic_bounds.get("additional_ushers_needed") == 0

    # Zero human escalation required!
    assert trace_2.status == "RESOLVED", (
        f"Expected RESOLVED with zero escalations on Turn 2, got {trace_2.status} / {trace_2.all_escalation_packets}"
    )
    assert trace_2.escalation_packet is None
    assert trace_2.all_escalation_packets == []
