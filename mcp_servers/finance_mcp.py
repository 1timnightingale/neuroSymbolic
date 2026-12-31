#!/usr/bin/env python3
"""
Finance MCP Server (Scoped Credit & Settlement Worker Tools) for The Creswell Grand Theatre.

Backed by `data/theatre_ops.db`. Exposes scoped Finance tools:
  - get_customer_credit_status(school_or_org_name)
  - validate_payment_terms(account_id, requested_terms, days_before_curtain)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp_servers._common import FastMCP, get_db_connection

mcp = FastMCP(
    name="creswell-finance-mcp",
    instructions=(
        "Scoped Finance operational tools for The Creswell Grand Theatre. "
        "Queries customer credit accounts and validates payment terms against POL-FIN-04."
    ),
)

ELIGIBLE_POST_SHOW_TYPES = {"LEA_SCHOOL", "VETTED_CORPORATE"}


def _normalize_org_query(text: str) -> str:
    """Normalize smart/curly quotes and punctuation for reliable organisation lookup."""
    return (
        text.strip()
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .lower()
    )


def _strip_punct(text: str) -> str:
    return "".join(ch for ch in _normalize_org_query(text) if ch.isalnum() or ch.isspace()).strip()


def _find_account_row(conn: Any, query: str) -> Any | None:
    norm = _normalize_org_query(query)
    stripped = _strip_punct(query)
    rows = conn.execute("SELECT * FROM customer_accounts").fetchall()

    # Exact account_id match
    for r in rows:
        if r["account_id"].lower() == norm:
            return r
    # Exact normalized organisation_name match
    for r in rows:
        if _normalize_org_query(r["organisation_name"]) == norm:
            return r
    # Substring match on normalized or punctuation-stripped names
    for r in rows:
        org_norm = _normalize_org_query(r["organisation_name"])
        org_strip = _strip_punct(r["organisation_name"])
        if norm in org_norm or org_norm in norm or (stripped and (stripped in org_strip or org_strip in stripped)):
            return r
    return None


def _row_to_account_dict(row: Any) -> dict[str, Any]:
    credit_limit = float(row["credit_limit_gbp"])
    balance = float(row["current_balance_gbp"])
    return {
        "found": True,
        "account_id": row["account_id"],
        "organisation_name": row["organisation_name"],
        "account_type": row["account_type"],
        "account_status": row["account_status"],
        "credit_approved": bool(row["credit_approved"]),
        "post_show_invoicing_eligible": bool(row["post_show_invoicing_eligible"]),
        "credit_limit_gbp": credit_limit,
        "current_balance_gbp": balance,
        "available_credit_headroom_gbp": round(max(0.0, credit_limit - balance), 2),
        "payment_terms_days": int(row["payment_terms_days"]),
        "primary_contact_email": row["primary_contact_email"],
        "lifecycle_state": row["lifecycle_state"],
    }


@mcp.tool()
def get_customer_credit_status(school_or_org_name: str) -> dict[str, Any]:
    """
    Look up live CustomerAccount credit status, approval flag, and credit headroom
    by organisation name or account ID.

    Args:
        school_or_org_name: School or organisation name (partial match supported) or account_id.
    """
    query = school_or_org_name.strip()
    if not query:
        return {"found": False, "error": "school_or_org_name must not be empty."}

    conn = get_db_connection(readonly=True)
    try:
        row = _find_account_row(conn, query)

        if row is None:
            return {
                "found": False,
                "query": query,
                "account_status": "UNREGISTERED",
                "credit_approved": False,
                "post_show_invoicing_eligible": False,
                "message": (
                    f"No CustomerAccount matching '{query}'. Unregistered organisations are treated as "
                    "non-credit-approved and require pre-payment under POL-FIN-04."
                ),
            }
        return _row_to_account_dict(row)
    finally:
        conn.close()


@mcp.tool()
def validate_payment_terms(
    account_id: str,
    requested_terms: str,
    days_before_curtain: int,
    booking_total_net_gbp: float = 0.0,
    gm_override_approval_ref: str | None = None,
    required_prepayment_days: int = 14,
) -> dict[str, Any]:
    """
    Validate requested payment terms for a CustomerAccount against POL-FIN-04
    CreditTerms rules and live account standing.

    Args:
        account_id: CustomerAccount ID (e.g., 'ACC-STJUDES' or 'ACC-STAFFORD').
        requested_terms: Requested payment method ('POST_SHOW_INVOICE', 'PREPAID_BACS', 'PREPAID_CARD').
        days_before_curtain: Number of calendar days remaining before the performance.
        booking_total_net_gbp: Optional net GBP booking value for credit-limit headroom check.
        gm_override_approval_ref: Optional written General Manager waiver reference.
        required_prepayment_days: Pre-payment window in days (default 14 per POL-FIN-04; injectable by Supervisor).
    """
    conn = get_db_connection(readonly=True)
    try:
        row = _find_account_row(conn, account_id)

        if row is None:
            return {
                "approved": False,
                "status": "ACCOUNT_NOT_FOUND",
                "enforced_terms": "PREPAID_BACS_OR_CARD",
                "required_prepayment_days": required_prepayment_days,
                "escalation_role": "FinanceController",
                "reason": f"CustomerAccount '{account_id}' does not exist in operational records.",
            }

        account = _row_to_account_dict(row)
        req_norm = requested_terms.strip().upper()
        wants_post_show = req_norm in {"POST_SHOW_INVOICE", "POST_SHOW", "INVOICE", "NET_30"}

        if wants_post_show:
            within_limit = (account["current_balance_gbp"] + booking_total_net_gbp) <= account["credit_limit_gbp"]
            eligible = (
                account["account_status"] == "ACTIVE"
                and account["credit_approved"]
                and account["post_show_invoicing_eligible"]
                and account["account_type"] in ELIGIBLE_POST_SHOW_TYPES
                and within_limit
            )
            if eligible:
                return {
                    "approved": True,
                    "status": "APPROVED_POST_SHOW_INVOICE",
                    "account_id": account["account_id"],
                    "organisation_name": account["organisation_name"],
                    "enforced_terms": "POST_SHOW_INVOICE",
                    "payment_terms_days": account["payment_terms_days"] or 30,
                    "available_credit_headroom_gbp": account["available_credit_headroom_gbp"],
                    "reason": (
                        f"{account['organisation_name']} is an ACTIVE, credit-approved {account['account_type']} "
                        f"with £{account['available_credit_headroom_gbp']:.2f} available credit headroom."
                    ),
                }

            if gm_override_approval_ref:
                return {
                    "approved": True,
                    "status": "APPROVED_VIA_GM_OVERRIDE",
                    "account_id": account["account_id"],
                    "organisation_name": account["organisation_name"],
                    "enforced_terms": "POST_SHOW_INVOICE",
                    "gm_override_approval_ref": gm_override_approval_ref,
                    "reason": f"Approved under verified General Manager waiver '{gm_override_approval_ref}'.",
                }

            is_credit_hold_or_limit = account["account_status"] in {"CREDIT_HOLD", "SUSPENDED"} or (
                account["credit_approved"] and not within_limit
            )
            escalation_role = "FinanceController" if is_credit_hold_or_limit else "GeneralManager"
            immediate_payment = days_before_curtain < required_prepayment_days

            return {
                "approved": False,
                "status": "DENIED_PREPAYMENT_REQUIRED",
                "account_id": account["account_id"],
                "organisation_name": account["organisation_name"],
                "account_status": account["account_status"],
                "credit_approved": account["credit_approved"],
                "enforced_terms": "PREPAID_BACS_OR_CARD",
                "required_prepayment_days": required_prepayment_days,
                "days_before_curtain": days_before_curtain,
                "immediate_cleared_payment_required": immediate_payment,
                "waiver_authority": "GeneralManager",
                "escalation_role": escalation_role,
                "reason": (
                    f"{account['organisation_name']} (status={account['account_status']}, "
                    f"credit_approved={account['credit_approved']}) is not eligible for post-show invoicing "
                    f"under POL-FIN-04. Cleared payment is required {required_prepayment_days} days prior to curtain"
                    + (" (immediate payment required as show is within window)." if immediate_payment else ".")
                ),
            }

        # Prepayment requested directly
        immediate_payment = days_before_curtain < required_prepayment_days
        return {
            "approved": True,
            "status": "APPROVED_IMMEDIATE_PREPAYMENT" if immediate_payment else "APPROVED_PREPAYMENT",
            "account_id": account["account_id"],
            "organisation_name": account["organisation_name"],
            "enforced_terms": req_norm,
            "required_prepayment_days": required_prepayment_days,
            "days_before_curtain": days_before_curtain,
            "immediate_cleared_payment_required": immediate_payment,
            "reason": (
                f"Cleared payment required immediately ({days_before_curtain} days before curtain < {required_prepayment_days}-day cut-off)."
                if immediate_payment
                else f"Pre-payment accepted; cleared funds due at least {required_prepayment_days} days before curtain."
            ),
        }
    finally:
        conn.close()


@mcp.tool()
def get_production_settlement_summary(production_slug_or_id: str) -> dict[str, Any]:
    """
    Retrieve the live provisional box office settlement estimate, First-Call guarantee,
    Producer/Venue split percentages, and itemised Contra Charges for a Production
    from `data/theatre_ops.db` (POL-FIN-04 / TRG-FIN-02).
    """
    query = production_slug_or_id.strip().lower()
    conn = get_db_connection(readonly=True)
    try:
        row = conn.execute(
            """
            SELECT s.*, pr.slug, pr.title, pr.producer_name,
                   dm.deal_structure, dm.allowable_contra_charges, dm.mcp_resource_uri
            FROM production_settlements s
            JOIN productions pr ON pr.production_id = s.production_id
            JOIN deal_memos dm ON dm.deal_memo_id = s.deal_memo_id
            WHERE LOWER(pr.slug) = ? OR LOWER(pr.production_id) = ? OR LOWER(pr.title) LIKE ?
            LIMIT 1
            """,
            (query, query, f"%{query}%"),
        ).fetchone()
        if row is None:
            return {
                "found": False,
                "error": f"No settlement record found for production '{production_slug_or_id}'.",
            }

        nbor = float(row["nbor_gbp"])
        first_call = float(row["first_call_guarantee_gbp"])
        post_first_call = max(0.0, nbor - first_call)
        producer_split = float(row["producer_split_pct"])
        venue_split = float(row["venue_split_pct"])
        producer_gross_share = round(first_call + post_first_call * (producer_split / 100.0), 2)
        venue_gross_share = round(post_first_call * (venue_split / 100.0), 2)
        total_contras = float(row["total_contras_gbp"])
        producer_net_remittance = round(producer_gross_share - total_contras, 2)

        return {
            "found": True,
            "settlement_id": row["settlement_id"],
            "production_id": row["production_id"],
            "production_slug": row["slug"],
            "production_title": row["title"],
            "producer_name": row["producer_name"],
            "deal_memo_id": row["deal_memo_id"],
            "deal_memo_uri": row["mcp_resource_uri"],
            "deal_structure": row["deal_structure"],
            "settlement_status": row["settlement_status"],
            "gross_box_office_gbp": float(row["gross_box_office_gbp"]),
            "vat_gbp": float(row["vat_gbp"]),
            "restoration_levy_gbp": float(row["restoration_levy_gbp"]),
            "nbor_gbp": nbor,
            "first_call_guarantee_gbp": first_call,
            "producer_split_pct": producer_split,
            "venue_split_pct": venue_split,
            "producer_gross_share_gbp": producer_gross_share,
            "venue_gross_share_gbp": venue_gross_share,
            "allowable_contra_charges": json.loads(row["allowable_contra_charges"]),
            "itemised_contras_gbp": {
                "CARD_COMMISSION": float(row["contra_card_commission_gbp"]),
                "PRS_FEES": float(row["contra_prs_fees_gbp"]),
                "TECHNICAL_STAFFING_RECHARGE": float(row["contra_technical_staffing_gbp"]),
                "OTHER": float(row["contra_other_gbp"]),
            },
            "card_plus_prs_subtotal_gbp": round(
                float(row["contra_card_commission_gbp"]) + float(row["contra_prs_fees_gbp"]), 2
            ),
            "total_contras_gbp": total_contras,
            "producer_net_remittance_gbp": producer_net_remittance,
            "deduction_rule": (
                "Per POL-FIN-04 Section 3-4: NBOR = Gross - VAT - £1.50 restoration levy; "
                "First-Call guarantee is satisfied first from NBOR, remaining NBOR splits per DealMemo, "
                "and allowable Contra Charges are deducted from the Producer's settlement share."
            ),
        }
    finally:
        conn.close()


if __name__ == "__main__":
    mcp.run(transport="stdio")
