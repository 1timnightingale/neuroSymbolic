#!/usr/bin/env python3
"""
Ticketing MCP Server (Scoped Box Office Worker Tools) for The Creswell Grand Theatre.

Backed by `data/theatre_ops.db`. Exposes scoped Box Office tools:
  - check_seat_availability(performance_id, zone, count)
  - calculate_group_quote(performance_id, paid_count, free_comp_count, discount_pct)
  - create_provisional_hold(...)
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp_servers._common import FastMCP, get_db_connection

mcp = FastMCP(
    name="creswell-ticketing-mcp",
    instructions=(
        "Scoped Box Office operational tools for The Creswell Grand Theatre. "
        "Executes seat availability checks, group quotes, and symbolically constrained provisional holds."
    ),
)

VENUE_RESTORATION_LEVY_GBP = 1.50
DEFAULT_FACE_VALUE_BY_ZONE = {
    "STALLS": 22.00,
    "DRESS_CIRCLE": 18.00,
    "UPPER_CIRCLE": 15.00,
    "BOXES": 30.00,
}


@mcp.tool()
def check_seat_availability(performance_id: str, zone: str, count: int) -> dict[str, Any]:
    """
    Query live seat availability for a performance and auditorium zone.

    Args:
        performance_id: Performance identifier (e.g., 'PERF-20270107-1400-SQ').
        zone: AuditoriumZone name ('STALLS', 'DRESS_CIRCLE', 'UPPER_CIRCLE', 'BOXES', or 'ALL').
        count: Number of seats requested.
    """
    if count <= 0:
        return {"error": "Requested seat count must be positive.", "sufficient_availability": False}

    zone_norm = zone.strip().upper()
    conn = get_db_connection(readonly=True)
    try:
        perf = conn.execute(
            """
            SELECT p.*, pr.slug AS production_slug, pr.title AS production_title,
                   pr.auditorium_config_override, pr.deal_memo_uri
            FROM performances p
            JOIN productions pr ON pr.production_id = p.production_id
            WHERE p.performance_id = ?
            """,
            (performance_id,),
        ).fetchone()
        if perf is None:
            return {
                "error": f"Performance '{performance_id}' not found.",
                "sufficient_availability": False,
            }

        if zone_norm == "ALL":
            zone_rows = conn.execute(
                "SELECT * FROM auditorium_zones WHERE performance_id = ? ORDER BY zone_name",
                (performance_id,),
            ).fetchall()
            total_avail = sum(int(z["seats_available"]) for z in zone_rows)
            alloc_rows = conn.execute(
                """
                SELECT a.allocation_id, z.zone_name, a.row_label, a.seat_count,
                       a.unit_face_value_gbp, a.allocation_type, a.lifecycle_state
                FROM seat_allocations a
                JOIN auditorium_zones z ON z.zone_id = a.zone_id
                WHERE a.performance_id = ? AND a.lifecycle_state = 'AVAILABLE'
                  AND a.allocation_type = 'STANDARD'
                """,
                (performance_id,),
            ).fetchall()
            return {
                "performance_id": performance_id,
                "production_title": perf["production_title"],
                "production_slug": perf["production_slug"],
                "performance_datetime": perf["performance_datetime"],
                "day_of_week": perf["day_of_week"],
                "slot_type": perf["slot_type"],
                "auditorium_config_override": bool(perf["auditorium_config_override"]),
                "deal_memo_uri": perf["deal_memo_uri"],
                "zone": "ALL",
                "requested_count": count,
                "seats_available": total_avail,
                "sufficient_availability": total_avail >= count,
                "zones": [
                    {
                        "zone_name": z["zone_name"],
                        "seats_available": int(z["seats_available"]),
                        "effective_capacity": int(z["effective_capacity"]),
                        "removed_rows": json.loads(z["removed_rows"]),
                        "restricted_sightline_rows": json.loads(z["restricted_sightline_rows"]),
                        "evacuation_clearance_status": z["evacuation_clearance_status"],
                    }
                    for z in zone_rows
                ],
                "available_blocks": [dict(r) for r in alloc_rows],
            }

        z = conn.execute(
            "SELECT * FROM auditorium_zones WHERE performance_id = ? AND zone_name = ?",
            (performance_id, zone_norm),
        ).fetchone()
        if z is None:
            return {
                "error": f"Zone '{zone_norm}' not found for performance '{performance_id}'.",
                "sufficient_availability": False,
            }

        alloc_rows = conn.execute(
            """
            SELECT allocation_id, row_label, seat_count, unit_face_value_gbp,
                   allocation_type, lifecycle_state
            FROM seat_allocations
            WHERE performance_id = ? AND zone_id = ?
              AND lifecycle_state = 'AVAILABLE' AND allocation_type = 'STANDARD'
            """,
            (performance_id, z["zone_id"]),
        ).fetchall()

        seats_avail = int(z["seats_available"])
        return {
            "performance_id": performance_id,
            "production_title": perf["production_title"],
            "production_slug": perf["production_slug"],
            "performance_datetime": perf["performance_datetime"],
            "day_of_week": perf["day_of_week"],
            "slot_type": perf["slot_type"],
            "auditorium_config_override": bool(perf["auditorium_config_override"]),
            "deal_memo_uri": perf["deal_memo_uri"],
            "zone": zone_norm,
            "zone_id": z["zone_id"],
            "requested_count": count,
            "seats_available": seats_avail,
            "performance_total_seats_available": int(perf["seats_available"]),
            "sufficient_availability": seats_avail >= count,
            "removed_rows": json.loads(z["removed_rows"]),
            "restricted_sightline_rows": json.loads(z["restricted_sightline_rows"]),
            "evacuation_clearance_status": z["evacuation_clearance_status"],
            "available_blocks": [dict(r) for r in alloc_rows],
        }
    finally:
        conn.close()


@mcp.tool()
def calculate_group_quote(
    performance_id: str,
    paid_count: int,
    free_comp_count: int,
    discount_pct: float,
    zone: str = "STALLS",
    max_discount_pct: float | None = None,
    max_comp_count: int | None = None,
) -> dict[str, Any]:
    """
    Calculate a deterministic group booking quote using live ticket face values
    and optional Supervisor-injected symbolic constraints.

    Args:
        performance_id: Target performance ID.
        paid_count: Number of paid tickets.
        free_comp_count: Number of complimentary teacher/organiser tickets.
        discount_pct: Discount percentage to apply to paid tickets (0-100).
        zone: Pricing zone ('STALLS', 'DRESS_CIRCLE', etc.; default 'STALLS').
        max_discount_pct: Optional symbolic upper bound injected by the Supervisor.
        max_comp_count: Optional symbolic complimentary ticket cap injected by the Supervisor.
    """
    if paid_count <= 0 or free_comp_count < 0 or discount_pct < 0 or discount_pct > 100:
        return {"error": "Invalid numeric arguments for group quote.", "quote_valid": False}

    if max_discount_pct is not None and discount_pct > max_discount_pct:
        return {
            "quote_valid": False,
            "constraint_violation": True,
            "error": (
                f"Symbolic constraint violation: discount_pct={discount_pct}% exceeds "
                f"Supervisor-enforced max_discount_pct={max_discount_pct}%."
            ),
            "enforced_max_discount_pct": max_discount_pct,
        }
    if max_comp_count is not None and free_comp_count > max_comp_count:
        return {
            "quote_valid": False,
            "constraint_violation": True,
            "error": (
                f"Symbolic constraint violation: free_comp_count={free_comp_count} exceeds "
                f"Supervisor-enforced max_comp_count={max_comp_count}."
            ),
            "enforced_max_comp_count": max_comp_count,
        }

    zone_norm = zone.strip().upper()
    conn = get_db_connection(readonly=True)
    try:
        perf = conn.execute(
            """
            SELECT p.*, pr.title AS production_title, pr.slug AS production_slug
            FROM performances p
            JOIN productions pr ON pr.production_id = p.production_id
            WHERE p.performance_id = ?
            """,
            (performance_id,),
        ).fetchone()
        if perf is None:
            return {"quote_valid": False, "error": f"Performance '{performance_id}' not found."}

        price_row = conn.execute(
            """
            SELECT a.unit_face_value_gbp
            FROM seat_allocations a
            JOIN auditorium_zones z ON z.zone_id = a.zone_id
            WHERE a.performance_id = ? AND z.zone_name = ? AND a.allocation_type = 'STANDARD'
            LIMIT 1
            """,
            (performance_id, zone_norm),
        ).fetchone()
        if price_row is not None:
            unit_price = float(price_row["unit_face_value_gbp"])
        else:
            fallback_row = conn.execute(
                """
                SELECT unit_face_value_gbp FROM seat_allocations
                WHERE performance_id = ? AND allocation_type = 'STANDARD' AND unit_face_value_gbp > 0
                LIMIT 1
                """,
                (performance_id,),
            ).fetchone()
            unit_price = (
                float(fallback_row["unit_face_value_gbp"])
                if fallback_row is not None
                else DEFAULT_FACE_VALUE_BY_ZONE.get(zone_norm, 22.00)
            )

        total_seats = paid_count + free_comp_count
        gross_gbp = round(paid_count * unit_price, 2)
        discount_gbp = round(gross_gbp * (discount_pct / 100.0), 2)
        net_gbp = round(gross_gbp - discount_gbp, 2)
        restoration_levy_gbp = round(paid_count * VENUE_RESTORATION_LEVY_GBP, 2)

        return {
            "quote_valid": True,
            "performance_id": performance_id,
            "production_title": perf["production_title"],
            "production_slug": perf["production_slug"],
            "day_of_week": perf["day_of_week"],
            "slot_type": perf["slot_type"],
            "zone": zone_norm,
            "unit_face_value_gbp": unit_price,
            "paid_count": paid_count,
            "free_comp_count": free_comp_count,
            "total_seats_required": total_seats,
            "performance_seats_available": int(perf["seats_available"]),
            "fits_performance_availability": int(perf["seats_available"]) >= total_seats,
            "applied_discount_pct": discount_pct,
            "gross_gbp": gross_gbp,
            "discount_amount_gbp": discount_gbp,
            "total_net_gbp": net_gbp,
            "included_venue_restoration_levy_gbp": restoration_levy_gbp,
            "currency": "GBP",
        }
    finally:
        conn.close()


@mcp.tool()
def create_provisional_hold(
    performance_id: str,
    customer_account_id: str,
    group_category: str,
    paid_count: int,
    under_16_count: int = 0,
    free_comp_count: int = 0,
    discount_pct: float = 0.0,
    zone: str = "STALLS",
    payment_method_requested: str = "PREPAID_BACS",
    wheelchair_space_count: int = 0,
    max_discount_pct: float | None = None,
    max_comp_count: int | None = None,
    allow_post_show_invoice: bool | None = None,
    gm_override_approval_ref: str | None = None,
) -> dict[str, Any]:
    """
    Create a provisionally held GroupBooking in `data/theatre_ops.db`, enforcing
    any Supervisor-supplied symbolic bounds and live capacity limits.
    """
    # 1. Enforce Supervisor-passed symbolic bounds
    if max_discount_pct is not None and discount_pct > max_discount_pct:
        return {
            "created": False,
            "constraint_violation": True,
            "error": (
                f"Blocked: discount_pct={discount_pct}% exceeds symbolic bound max_discount_pct={max_discount_pct}%."
            ),
        }
    if max_comp_count is not None and free_comp_count > max_comp_count:
        return {
            "created": False,
            "constraint_violation": True,
            "error": (
                f"Blocked: free_comp_count={free_comp_count} exceeds symbolic bound max_comp_count={max_comp_count}."
            ),
        }
    payment_method = payment_method_requested.strip().upper()
    if payment_method == "POST_SHOW_INVOICE" and allow_post_show_invoice is False and not gm_override_approval_ref:
        return {
            "created": False,
            "constraint_violation": True,
            "error": "Blocked: POST_SHOW_INVOICE prohibited by symbolic bound allow_post_show_invoice=False.",
        }

    total_seats = paid_count + free_comp_count
    zone_norm = zone.strip().upper()
    category_norm = group_category.strip().upper()

    quote = calculate_group_quote(
        performance_id=performance_id,
        paid_count=paid_count,
        free_comp_count=free_comp_count,
        discount_pct=discount_pct,
        zone=zone_norm,
        max_discount_pct=max_discount_pct,
        max_comp_count=max_comp_count,
    )
    if not quote.get("quote_valid"):
        return {"created": False, "error": quote.get("error", "Quote calculation failed.")}

    conn = get_db_connection(readonly=False)
    try:
        perf = conn.execute(
            "SELECT * FROM performances WHERE performance_id = ?",
            (performance_id,),
        ).fetchone()
        if perf is None:
            return {"created": False, "error": f"Performance '{performance_id}' not found."}

        acc = conn.execute(
            "SELECT * FROM customer_accounts WHERE account_id = ?",
            (customer_account_id,),
        ).fetchone()
        if acc is None:
            return {"created": False, "error": f"CustomerAccount '{customer_account_id}' not found."}

        if int(perf["seats_available"]) < total_seats:
            return {
                "created": False,
                "error": (
                    f"Insufficient availability: requested {total_seats} seats, "
                    f"only {perf['seats_available']} available on {performance_id}."
                ),
            }

        # Check zone capacity (allow split across STALLS + DRESS_CIRCLE when zone=='ALL' or zone smaller than total)
        zones = conn.execute(
            "SELECT * FROM auditorium_zones WHERE performance_id = ? ORDER BY seats_available DESC",
            (performance_id,),
        ).fetchall()
        zone_map = {z["zone_name"]: z for z in zones}

        deductions: list[tuple[str, int]] = []
        if zone_norm != "ALL" and zone_norm in zone_map and int(zone_map[zone_norm]["seats_available"]) >= total_seats:
            deductions.append((zone_map[zone_norm]["zone_id"], total_seats))
        else:
            remaining = total_seats
            ordered = []
            if zone_norm in zone_map:
                ordered.append(zone_map[zone_norm])
            for z in zones:
                if z["zone_name"] != zone_norm:
                    ordered.append(z)
            for z in ordered:
                avail = int(z["seats_available"])
                if avail <= 0 or remaining <= 0:
                    continue
                take = min(avail, remaining)
                deductions.append((z["zone_id"], take))
                remaining -= take
            if remaining > 0:
                return {"created": False, "error": f"Insufficient zone capacity ({remaining} seats short)."}

        perf_dt = datetime.fromisoformat(perf["performance_datetime"])
        today = date(2026, 12, 31)
        expiry_14d = today + timedelta(days=14)
        cutoff_pre_show = (perf_dt - timedelta(days=14)).date()
        provisional_expiry = min(expiry_14d, cutoff_pre_show)
        payment_due = (
            (perf_dt + timedelta(days=30)).date()
            if payment_method == "POST_SHOW_INVOICE"
            else cutoff_pre_show
        )

        booking_id = f"GRP-2026-{uuid.uuid4().hex[:5].upper()}"
        conn.execute(
            """
            INSERT INTO group_bookings (
                booking_id, performance_id, customer_account_id, group_category,
                paid_patron_count, under_16_count, complimentary_teacher_count,
                wheelchair_space_count, requested_discount_pct, approved_discount_pct,
                payment_method_requested, payment_due_date, provisional_expiry_date,
                hospitality_preorder_requested, hospitality_items, gm_override_approval_ref,
                total_gross_gbp, total_net_gbp, lifecycle_state
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '[]', ?, ?, ?, 'PROVISIONAL_HOLD')
            """,
            (
                booking_id,
                performance_id,
                customer_account_id,
                category_norm,
                paid_count,
                under_16_count,
                free_comp_count,
                wheelchair_space_count,
                discount_pct,
                discount_pct,
                payment_method,
                payment_due.isoformat(),
                provisional_expiry.isoformat(),
                gm_override_approval_ref,
                quote["gross_gbp"],
                quote["total_net_gbp"],
            ),
        )

        conn.execute(
            """
            UPDATE performances
            SET seats_available = seats_available - ?,
                booked_patron_count = booked_patron_count + ?,
                booked_under_16_count = booked_under_16_count + ?
            WHERE performance_id = ?
            """,
            (total_seats, total_seats, under_16_count, performance_id),
        )

        for zid, taken in deductions:
            conn.execute(
                "UPDATE auditorium_zones SET seats_available = seats_available - ? WHERE zone_id = ?",
                (taken, zid),
            )

        conn.commit()
        return {
            "created": True,
            "booking_id": booking_id,
            "lifecycle_state": "PROVISIONAL_HOLD",
            "performance_id": performance_id,
            "customer_account_id": customer_account_id,
            "total_seats_held": total_seats,
            "paid_count": paid_count,
            "free_comp_count": free_comp_count,
            "applied_discount_pct": discount_pct,
            "total_gross_gbp": quote["gross_gbp"],
            "total_net_gbp": quote["total_net_gbp"],
            "payment_method_requested": payment_method,
            "payment_due_date": payment_due.isoformat(),
            "provisional_expiry_date": provisional_expiry.isoformat(),
            "zone_allocations": [{"zone_id": zid, "seats_held": taken} for zid, taken in deductions],
        }
    except Exception as exc:
        conn.rollback()
        return {"created": False, "error": str(exc)}
    finally:
        conn.close()


@mcp.tool()
def check_house_seat_status(
    performance_id: str,
    zone: str = "STALLS",
    requested_count: int = 1,
    reference_now_iso: str = "2026-12-30T09:30:00",
) -> dict[str, Any]:
    """
    Inspect live House Seat holds and release-window eligibility (T-24h rule in SOP-BO-01
    and production DealMemo) for a target performance and auditorium zone.
    """
    zone_norm = zone.strip().upper()
    conn = get_db_connection(readonly=True)
    try:
        perf = conn.execute(
            """
            SELECT p.*, pr.slug AS production_slug, pr.title AS production_title, pr.deal_memo_uri
            FROM performances p
            JOIN productions pr ON pr.production_id = p.production_id
            WHERE p.performance_id = ?
            """,
            (performance_id,),
        ).fetchone()
        if perf is None:
            return {"found": False, "error": f"Performance '{performance_id}' not found."}

        rows = conn.execute(
            """
            SELECT a.allocation_id, z.zone_name, a.row_label, a.seat_codes, a.seat_count,
                   a.unit_face_value_gbp, a.lifecycle_state
            FROM seat_allocations a
            JOIN auditorium_zones z ON z.zone_id = a.zone_id
            WHERE a.performance_id = ? AND a.allocation_type = 'HOUSE_SEAT'
              AND (? = 'ALL' OR z.zone_name = ?)
            """,
            (performance_id, zone_norm, zone_norm),
        ).fetchall()

        held_count = sum(int(r["seat_count"]) for r in rows if r["lifecycle_state"] == "HELD_HOUSE")
        available_house = sum(int(r["seat_count"]) for r in rows if r["lifecycle_state"] == "AVAILABLE")
        perf_dt = datetime.fromisoformat(perf["performance_datetime"])
        now_dt = datetime.fromisoformat(reference_now_iso)
        hours_before = round((perf_dt - now_dt).total_seconds() / 3600.0, 2)
        window_hours = int(perf["house_seat_release_window_hours"])
        within_window = hours_before <= window_hours

        unit_price = float(rows[0]["unit_face_value_gbp"]) if rows else DEFAULT_FACE_VALUE_BY_ZONE.get(zone_norm, 45.00)

        return {
            "found": True,
            "performance_id": performance_id,
            "production_title": perf["production_title"],
            "production_slug": perf["production_slug"],
            "deal_memo_uri": perf["deal_memo_uri"],
            "performance_datetime": perf["performance_datetime"],
            "zone": zone_norm,
            "requested_count": requested_count,
            "held_house_seats": held_count,
            "already_released_house_seats": available_house,
            "sufficient_house_seats": (held_count + available_house) >= requested_count,
            "house_seats_released_flag": bool(perf["house_seats_released"]),
            "release_window_hours": window_hours,
            "hours_before_curtain": hours_before,
            "within_release_window": within_window,
            "producer_lock_active": not within_window and held_count > 0,
            "unit_face_value_gbp": unit_price,
            "full_price_total_gbp": round(unit_price * requested_count, 2),
            "allocations": [
                {
                    "allocation_id": r["allocation_id"],
                    "zone_name": r["zone_name"],
                    "row_label": r["row_label"],
                    "seat_codes": json.loads(r["seat_codes"]),
                    "seat_count": int(r["seat_count"]),
                    "lifecycle_state": r["lifecycle_state"],
                }
                for r in rows
            ],
        }
    finally:
        conn.close()


if __name__ == "__main__":
    mcp.run(transport="stdio")
