#!/usr/bin/env python3
"""
FOH, Accessibility & Retail MCP Server (Scoped Worker Tools) for The Creswell Grand Theatre.

Backed by `data/theatre_ops.db`. Exposes scoped FOH & Retail tools:
  - check_foh_staffing_ratio(performance_id, additional_under16_count)
  - check_wheelchair_capacity(performance_id, zone, requested_bays)
  - check_interval_retail_stock(item_name, quantity)
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp_servers._common import FastMCP, get_db_connection

mcp = FastMCP(
    name="creswell-foh-retail-mcp",
    instructions=(
        "Scoped Front of House, Accessibility, Safety, and Interval Retail tools "
        "for The Creswell Grand Theatre."
    ),
)

STANDARD_RATIO = 100
UNDER_16_RATIO = 50
UNDER_16_TRIGGER_THRESHOLD = 30
MIN_FOH_USHERS_FLOOR = 4
MIN_PREORDER_NOTICE_HOURS = 48


@mcp.tool()
def check_foh_staffing_ratio(
    performance_id: str,
    additional_under16_count: int,
    additional_adult_count: int = 0,
) -> dict[str, Any]:
    """
    Verify Front-of-House usher-to-patron safety ratios (POL-FOH-02 / TRG-FOH-01)
    for a performance given additional incoming under-16 and adult patrons.

    Args:
        performance_id: Performance identifier (e.g., 'PERF-20270107-1400-SQ').
        additional_under16_count: Additional under-16 patrons being added.
        additional_adult_count: Additional adult/teacher patrons being added (default 0).
    """
    if additional_under16_count < 0 or additional_adult_count < 0:
        return {"compliant": False, "error": "Additional patron counts cannot be negative."}

    conn = get_db_connection(readonly=True)
    try:
        perf = conn.execute(
            """
            SELECT p.*, pr.title AS production_title
            FROM performances p
            JOIN productions pr ON pr.production_id = p.production_id
            WHERE p.performance_id = ?
            """,
            (performance_id,),
        ).fetchone()
        if perf is None:
            return {"compliant": False, "error": f"Performance '{performance_id}' not found."}

        usher_shift = conn.execute(
            """
            SELECT * FROM staff_shifts
            WHERE performance_id = ? AND department = 'FOH_USHER'
            LIMIT 1
            """,
            (performance_id,),
        ).fetchone()
        if usher_shift is None:
            return {
                "compliant": False,
                "escalation_role": "DutyManager",
                "error": f"No FOH_USHER shift rostered for performance '{performance_id}'.",
            }

        current_total = int(perf["booked_patron_count"])
        current_u16 = int(perf["booked_under_16_count"])
        current_adults = max(0, current_total - current_u16)

        projected_u16 = current_u16 + additional_under16_count
        projected_adults = current_adults + additional_adult_count
        projected_total = projected_adults + projected_u16

        u16_triggered = (additional_under16_count > UNDER_16_TRIGGER_THRESHOLD) or (
            projected_u16 > UNDER_16_TRIGGER_THRESHOLD
        )

        if u16_triggered:
            required_ushers = max(
                MIN_FOH_USHERS_FLOOR,
                math.ceil(projected_adults / STANDARD_RATIO) + math.ceil(projected_u16 / UNDER_16_RATIO),
            )
            applicable_ratio = f"1:{UNDER_16_RATIO}"
        else:
            required_ushers = max(
                MIN_FOH_USHERS_FLOOR,
                math.ceil(projected_total / STANDARD_RATIO),
            )
            applicable_ratio = f"1:{STANDARD_RATIO}"

        assigned_ushers = int(usher_shift["assigned_staff_count"])
        additional_needed = max(0, required_ushers - assigned_ushers)
        compliant = additional_needed == 0

        return {
            "compliant": compliant,
            "performance_id": performance_id,
            "production_title": perf["production_title"],
            "shift_id": usher_shift["shift_id"],
            "current_booked_patrons": current_total,
            "current_under16_patrons": current_u16,
            "projected_adult_patrons": projected_adults,
            "projected_under16_patrons": projected_u16,
            "projected_total_patrons": projected_total,
            "under16_ratio_triggered": u16_triggered,
            "previous_ratio": usher_shift["applicable_patron_ratio"],
            "applicable_patron_ratio": applicable_ratio,
            "assigned_ushers": assigned_ushers,
            "required_ushers": required_ushers,
            "additional_ushers_needed": additional_needed,
            "recommended_shift_state": "CONFIRMED" if compliant else "UNDERSTAFFED_ALERT",
            "escalation_role": None if compliant else "DutyManager",
            "reason": (
                f"Roster sufficient ({assigned_ushers} assigned >= {required_ushers} required at {applicable_ratio})."
                if compliant
                else (
                    f"FOH staffing shortfall: adding {additional_under16_count} under-16 patron(s) triggers "
                    f"{applicable_ratio} ratio requiring {required_ushers} ushers, but only {assigned_ushers} "
                    f"are rostered (+{additional_needed} additional usher(s) required; escalate to DutyManager)."
                )
            ),
        }
    finally:
        conn.close()


@mcp.tool()
def check_wheelchair_capacity(
    performance_id: str,
    zone: str,
    requested_bays: int,
) -> dict[str, Any]:
    """
    Check live wheelchair bay capacity, DealMemo track-crossing evacuation clearances,
    and Access Steward coverage for a performance and zone (POL-FOH-02 / TRG-SAF-01).

    Args:
        performance_id: Performance identifier (e.g., 'PERF-20261230-1930-SE').
        zone: AuditoriumZone name ('STALLS', 'DRESS_CIRCLE', 'UPPER_CIRCLE', 'BOXES').
        requested_bays: Number of wheelchair bays requested.
    """
    if requested_bays <= 0:
        return {"allowed": False, "error": "requested_bays must be positive."}

    zone_norm = zone.strip().upper()
    conn = get_db_connection(readonly=True)
    try:
        perf = conn.execute(
            """
            SELECT p.*, pr.title AS production_title, pr.slug AS production_slug,
                   pr.auditorium_config_override, pr.deal_memo_uri
            FROM performances p
            JOIN productions pr ON pr.production_id = p.production_id
            WHERE p.performance_id = ?
            """,
            (performance_id,),
        ).fetchone()
        if perf is None:
            return {"allowed": False, "error": f"Performance '{performance_id}' not found."}

        z = conn.execute(
            "SELECT * FROM auditorium_zones WHERE performance_id = ? AND zone_name = ?",
            (performance_id, zone_norm),
        ).fetchone()
        if z is None:
            return {
                "allowed": False,
                "escalation_role": "DutyManager",
                "error": f"AuditoriumZone '{zone_norm}' not found for performance '{performance_id}'.",
            }

        eff_cap = int(z["effective_wheelchair_capacity"])
        std_cap = int(z["standard_wheelchair_capacity"])
        booked = int(z["wheelchair_spaces_booked"])
        remaining = max(0, eff_cap - booked)
        evac_status = z["evacuation_clearance_status"]
        has_track = bool(z["has_stage_track_infrastructure"])

        # Check Access Steward / Evacuation Marshal staffing
        access_shift = conn.execute(
            """
            SELECT assigned_staff_count, evacuation_marshals_assigned
            FROM staff_shifts
            WHERE performance_id = ? AND department = 'ACCESS_STEWARD'
            LIMIT 1
            """,
            (performance_id,),
        ).fetchone()
        access_stewards = int(access_shift["assigned_staff_count"]) if access_shift else 0
        track_marshals = int(access_shift["evacuation_marshals_assigned"]) if access_shift else 0

        projected_bays = booked + requested_bays
        capacity_ok = (projected_bays <= eff_cap) and (evac_status != "BLOCKED")
        steward_ok = True
        if evac_status == "RESTRICTED_TRACK_CROSSING" and projected_bays >= 3:
            steward_ok = access_stewards >= 1 and track_marshals >= 2

        allowed = capacity_ok and steward_ok

        # Find alternative step-free zones with available wheelchair bays
        alt_rows = conn.execute(
            """
            SELECT zone_name, effective_wheelchair_capacity, wheelchair_spaces_booked,
                   evacuation_clearance_status
            FROM auditorium_zones
            WHERE performance_id = ? AND zone_name != ?
              AND (effective_wheelchair_capacity - wheelchair_spaces_booked) > 0
              AND evacuation_clearance_status != 'BLOCKED'
            """,
            (performance_id, zone_norm),
        ).fetchall()
        alternatives = [
            {
                "zone_name": r["zone_name"],
                "remaining_wheelchair_bays": int(r["effective_wheelchair_capacity"]) - int(r["wheelchair_spaces_booked"]),
                "effective_wheelchair_capacity": int(r["effective_wheelchair_capacity"]),
                "evacuation_clearance_status": r["evacuation_clearance_status"],
            }
            for r in alt_rows
        ]

        if not capacity_ok:
            reason = (
                f"BLOCKED (Rank 1 PREC-01): {zone_norm} has {booked}/{eff_cap} wheelchair bays booked "
                f"(standard {std_cap}, remaining {remaining}, evacuation_clearance_status={evac_status}). "
                f"Cannot accommodate {requested_bays} additional wheelchair bay(s)."
            )
        elif not steward_ok:
            reason = (
                f"BLOCKED (Rank 1 PREC-01): {zone_norm} has RESTRICTED_TRACK_CROSSING requiring >=1 ACCESS_STEWARD "
                f"and >=2 track evacuation marshals when >=3 bays booked (found stewards={access_stewards}, marshals={track_marshals})."
            )
        else:
            reason = (
                f"ALLOWED: {zone_norm} can accommodate {requested_bays} wheelchair bay(s) "
                f"({projected_bays}/{eff_cap}; evacuation_clearance_status={evac_status})."
            )

        return {
            "allowed": allowed,
            "performance_id": performance_id,
            "production_title": perf["production_title"],
            "production_slug": perf["production_slug"],
            "deal_memo_uri": perf["deal_memo_uri"],
            "zone": zone_norm,
            "standard_wheelchair_capacity": std_cap,
            "effective_wheelchair_capacity": eff_cap,
            "wheelchair_spaces_booked": booked,
            "remaining_wheelchair_bays": remaining,
            "requested_bays": requested_bays,
            "has_stage_track_infrastructure": has_track,
            "evacuation_clearance_status": evac_status,
            "removed_rows": json.loads(z["removed_rows"]),
            "restricted_sightline_rows": json.loads(z["restricted_sightline_rows"]),
            "access_stewards_assigned": access_stewards,
            "track_evacuation_marshals_assigned": track_marshals,
            "alternative_wheelchair_zones": alternatives,
            "escalation_role": None if allowed else "DutyManager",
            "reason": reason,
        }
    finally:
        conn.close()


@mcp.tool()
def check_interval_retail_stock(
    item_name: str,
    quantity: int,
    hours_before_curtain: float | None = None,
) -> dict[str, Any]:
    """
    Check live interval hospitality / ice cream stock availability and 48h pre-order
    lead-time compliance against `data/theatre_ops.db` (POL-FOH-02 / TRG-RET-01).

    Args:
        item_name: Item name, flavour(s), SKU ID, or category (e.g., 'ice cream',
                   'vanilla/strawberry', 'vanilla', 'RET-IC-VAN').
        quantity: Requested quantity of units.
        hours_before_curtain: Optional hours remaining until curtain for 48h notice check.
    """
    if quantity <= 0:
        return {"available": False, "error": "Requested quantity must be positive."}

    raw = item_name.strip().lower()
    conn = get_db_connection(readonly=True)
    try:
        all_rows = conn.execute(
            "SELECT * FROM retail_inventory WHERE lifecycle_state NOT IN ('OUT_OF_STOCK', 'DISCONTINUED')"
        ).fetchall()

        # Tokenize combined flavour queries like "vanilla/strawberry" or "vanilla and strawberry"
        matched = []
        dairy_free_alternatives = []
        tokens = [t for t in raw.replace("/", " ").replace(",", " ").replace(" and ", " ").split() if len(t) > 2]
        wants_sorbet = ("sorbet" in raw) or ("dairy-free" in raw) or ("dairy free" in raw) or ("mango" in raw)
        for r in all_rows:
            haystack = f"{r['sku_id']} {r['item_name']} {r['category']}".lower()
            is_sorbet_row = "sorbet" in r["item_name"].lower()
            if is_sorbet_row and not wants_sorbet:
                if "ice" in raw or "cream" in raw or "vanilla" in raw or "strawberry" in raw:
                    dairy_free_alternatives.append(
                        {
                            "sku_id": r["sku_id"],
                            "item_name": r["item_name"],
                            "stock_available": int(r["stock_available"]),
                            "unit_price_gbp": float(r["unit_price_gbp"]),
                        }
                    )
                continue

            if raw in haystack:
                matched.append(r)
            elif any(tok in haystack for tok in tokens) and (
                "ice" in raw or "cream" in raw or "vanilla" in raw or "strawberry" in raw or "sorbet" in raw
                or "programme" in raw or r["sku_id"].lower() == raw
            ):
                matched.append(r)

        if not matched:
            return {
                "available": False,
                "item_query": item_name,
                "requested_quantity": quantity,
                "total_stock_available": 0,
                "escalation_role": "DutyManager",
                "error": f"No active RetailInventory SKU matching '{item_name}'.",
            }

        total_avail = sum(int(r["stock_available"]) for r in matched)
        min_notice = max(int(r["preorder_lead_time_hours"]) for r in matched)
        notice_ok = True if hours_before_curtain is None else (hours_before_curtain >= min_notice)
        stock_ok = total_avail >= quantity
        unit_price = float(matched[0]["unit_price_gbp"])

        items = [
            {
                "sku_id": r["sku_id"],
                "item_name": r["item_name"],
                "category": r["category"],
                "unit_price_gbp": float(r["unit_price_gbp"]),
                "stock_on_hand": int(r["stock_on_hand"]),
                "stock_reserved": int(r["stock_reserved"]),
                "stock_available": int(r["stock_available"]),
                "allergen_flags": json.loads(r["allergen_flags"]),
                "preorder_lead_time_hours": int(r["preorder_lead_time_hours"]),
            }
            for r in matched
        ]

        return {
            "available": stock_ok and notice_ok,
            "stock_sufficient": stock_ok,
            "notice_compliant": notice_ok,
            "item_query": item_name,
            "requested_quantity": quantity,
            "total_stock_available": total_avail,
            "unit_price_gbp": unit_price,
            "estimated_total_gbp": round(unit_price * quantity, 2),
            "min_preorder_notice_hours": min_notice,
            "hours_before_curtain": hours_before_curtain,
            "matched_skus": items,
            "dairy_free_alternatives": dairy_free_alternatives,
            "escalation_role": None if (stock_ok and notice_ok) else "DutyManager",
            "reason": (
                f"Stock and lead-time verified: {total_avail} available (>= {quantity} requested at £{unit_price:.2f} each)."
                if (stock_ok and notice_ok)
                else (
                    f"Pre-order requires DutyManager review: stock_available={total_avail} vs requested={quantity}, "
                    f"hours_before_curtain={hours_before_curtain} (min {min_notice}h)."
                )
            ),
        }
    finally:
        conn.close()


if __name__ == "__main__":
    mcp.run(transport="stdio")
