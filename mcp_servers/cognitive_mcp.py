#!/usr/bin/env python3
"""
Cognitive MCP Server (Read-Only Shared Cognitive Baseline) for The Creswell Grand Theatre.

Exposes:
  - Tier-A resident global ontology, rules of engagement, and SOP/policy resources:
      ontology://core
      rules://engagement
      policy://box-office
      policy://finance
      policy://foh-safety
  - Tier-B dynamic demand-paged production deal memos:
      contract://productions/{slug}/deal-memo
  - Deterministic symbolic policy validator tool:
      validate_policy_compliance(action_type, parameters_json)

Reads corpus files dynamically on each request so counterfactual policy mutations
in tests take effect immediately without changing code.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import yaml

# Allow running both as `python mcp_servers/cognitive_mcp.py` and as a module
if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp_servers._common import (
    FastMCP,
    build_escalation_packet,
    extract_frontmatter,
    extract_yaml_payload,
    get_corpus_dir,
)

mcp = FastMCP(
    name="creswell-cognitive-mcp",
    instructions=(
        "Read-only Cognitive Baseline for The Creswell Grand Theatre. "
        "Provides Tier-A ontology/policies, Tier-B production DealMemos, and "
        "deterministic symbolic compliance validation."
    ),
)


# ------------------------------------------------------------------------------
# Dynamic Corpus Loaders
# ------------------------------------------------------------------------------

def _read_text(relative_path: str) -> str:
    path = get_corpus_dir() / relative_path
    if not path.exists():
        raise FileNotFoundError(f"Corpus file not found: {path}")
    return path.read_text(encoding="utf-8")


def _load_ontology() -> dict[str, Any]:
    return yaml.safe_load(_read_text("ontology/ontology.yaml"))


def _load_rules_of_engagement() -> dict[str, Any]:
    return yaml.safe_load(_read_text("ontology/rules_of_engagement.yaml"))


def _load_policy_thresholds(relative_path: str) -> dict[str, Any]:
    text = _read_text(relative_path)
    payload = extract_yaml_payload(text)
    return payload.get("thresholds", payload)


def _find_contract_by_slug(slug: str) -> tuple[Path, str, dict[str, Any], dict[str, Any]] | None:
    contracts_dir = get_corpus_dir() / "contracts"
    if not contracts_dir.exists():
        return None
    norm = slug.strip().lower()
    for md_file in sorted(contracts_dir.glob("*.md")):
        text = md_file.read_text(encoding="utf-8")
        fm = extract_frontmatter(text)
        payload = extract_yaml_payload(text)
        file_slug = str(payload.get("slug") or fm.get("slug") or "").strip().lower()
        if file_slug == norm:
            return md_file, text, fm, payload
    return None


def _matches_day_and_slot(rule: dict[str, Any], day_of_week: str, slot_type: str) -> bool:
    days = rule.get("days_of_week")
    if days is None and "day_of_week" in rule:
        days = [rule["day_of_week"]]
    slots = rule.get("slot_types")
    if slots is None and "slot_type" in rule:
        slots = [rule["slot_type"]]
    day_ok = True if not days else day_of_week in [str(d).upper() for d in days]
    slot_ok = True if not slots else slot_type in [str(s).upper() for s in slots]
    return day_ok and slot_ok


# ------------------------------------------------------------------------------
# Tier-A Resident Global Resources
# ------------------------------------------------------------------------------

@mcp.resource("ontology://core", mime_type="application/x-yaml")
def get_core_ontology() -> str:
    """Tier-A formal domain ontology for The Creswell Grand Theatre."""
    return _read_text("ontology/ontology.yaml")


@mcp.resource("rules://engagement", mime_type="application/x-yaml")
def get_rules_of_engagement() -> str:
    """Tier-A strict deterministic precedence and escalation rules."""
    return _read_text("ontology/rules_of_engagement.yaml")


@mcp.resource("policy://box-office", mime_type="text/markdown")
def get_box_office_policy() -> str:
    """Tier-A SOP-BO-01: Box Office and Group Bookings SOP."""
    return _read_text("policies/SOP-BO-01_Box_Office_and_Group_Bookings.md")


@mcp.resource("policy://finance", mime_type="text/markdown")
def get_finance_policy() -> str:
    """Tier-A POL-FIN-04: Credit Terms, Box Office Splits, and Contra Charges."""
    return _read_text("policies/POL-FIN-04_Credit_Terms_and_Splits.md")


@mcp.resource("policy://foh-safety", mime_type="text/markdown")
def get_foh_safety_policy() -> str:
    """Tier-A POL-FOH-02: Venue Safety, Accessibility, FOH Ratios, and Hospitality."""
    return _read_text("policies/POL-FOH-02_Safety_Accessibility_and_Hospitality.md")


# ------------------------------------------------------------------------------
# Tier-B Dynamic Demand-Paged Production Resources
# ------------------------------------------------------------------------------

@mcp.resource("contract://productions/{slug}/deal-memo", mime_type="text/markdown")
def get_production_deal_memo(slug: str) -> str:
    """Tier-B production-specific Deal Memo mounted dynamically on demand."""
    found = _find_contract_by_slug(slug)
    if found is None:
        raise ValueError(
            f"MISSING_REQUIRED_CONTRACT (ARB-07): No executed DealMemo found for production slug '{slug}'."
        )
    _, text, _, _ = found
    return text


# ------------------------------------------------------------------------------
# Deterministic Symbolic Validation Logic
# ------------------------------------------------------------------------------

def _validate_commercial_discount_and_comps(
    params: dict[str, Any],
    ontology: dict[str, Any],
) -> dict[str, Any]:
    sop = _load_policy_thresholds("policies/SOP-BO-01_Box_Office_and_Group_Bookings.md")
    mounted = ["ontology://core", "rules://engagement", "policy://box-office"]

    slug = params.get("production_slug") or params.get("slug")
    production_type = str(params.get("production_type", "RECEIVING" if slug else "IN_HOUSE")).upper()
    day_of_week = str(params.get("day_of_week", "")).upper()
    slot_type = str(params.get("slot_type", "MATINEE")).upper()
    group_category = str(params.get("group_category", "SCHOOL_PRIMARY")).upper()
    paid_count = int(params.get("paid_count", params.get("paid_patron_count", 0)))
    requested_discount = float(params.get("requested_discount_pct", params.get("discount_pct", 0.0)))
    requested_comp = int(params.get("requested_comp_count", params.get("complimentary_teacher_count", 0)))
    gm_ref = params.get("gm_override_approval_ref")

    valid_days = ontology["entities"]["Performance"]["attributes"]["day_of_week"]["values"]
    valid_slots = ontology["entities"]["Performance"]["attributes"]["slot_type"]["values"]
    valid_cats = ontology["entities"]["GroupBooking"]["attributes"]["group_category"]["values"]
    if day_of_week not in valid_days or slot_type not in valid_slots or group_category not in valid_cats:
        packet = build_escalation_packet(
            halt_reason_code="UNDEFINED_ONTOLOGICAL_STATE",
            target_role="BoxOfficeManager",
            secondary_notify_roles=["GeneralManager"],
            summary=(
                f"Invalid ontological attribute(s): day_of_week='{day_of_week}', "
                f"slot_type='{slot_type}', group_category='{group_category}'."
            ),
            blocking_question="Clarify valid ontological performance slot and group category before proceeding.",
            permitted_resolutions=["SUPPLY_VALID_ONTOLOGICAL_ATTRIBUTES", "CANCEL_ENQUIRY"],
            mounted_context_uris=mounted,
        )
        return {
            "decision": "ESCALATE",
            "target_role": "BoxOfficeManager",
            "precedence_rule": "ARB-06",
            "reason": packet["summary"],
            "escalation_packet": packet,
        }

    # 1. Compute Tier-A SOP-BO-01 baseline bounds
    min_group = int(sop.get("min_group_paid_patrons", 10))
    is_school = group_category in {"SCHOOL_PRIMARY", "SCHOOL_SECONDARY", "YOUTH_GROUP"}
    eligible_days = [str(d).upper() for d in sop.get("school_matinee_eligible_days", ["TUE", "WED", "THU"])]
    comp_ratio = int(sop.get("school_comp_teacher_ratio_paid_students", 10))

    if paid_count < min_group:
        sop_max_discount = 0.0
        sop_max_comp = 0
    elif is_school:
        if day_of_week in eligible_days and slot_type == "MATINEE":
            sop_max_discount = float(sop.get("school_matinee_discount_pct", 20.0))
            sop_max_comp = paid_count // comp_ratio
        elif day_of_week in {"MON", "TUE", "WED", "THU"} and slot_type == "EVENING":
            sop_max_discount = float(sop.get("school_evening_mon_thu_discount_pct", 10.0))
            sop_max_comp = paid_count // comp_ratio
        else:
            sop_max_discount = 0.0
            sop_max_comp = paid_count // comp_ratio
    else:
        if day_of_week in {"TUE", "WED", "THU"}:
            if paid_count >= int(sop.get("non_school_group_tier2_min_patrons", 30)):
                sop_max_discount = float(sop.get("non_school_group_tier2_discount_pct", 15.0))
                sop_max_comp = paid_count // 20
            else:
                sop_max_discount = float(sop.get("non_school_group_tier1_discount_pct", 10.0))
                sop_max_comp = 0
        else:
            sop_max_discount = 0.0
            sop_max_comp = 0

    # 2. Mount Tier-B DealMemo (mandatory for RECEIVING / CO_PRODUCTION)
    deal_payload: dict[str, Any] | None = None
    contract_uri: str | None = None
    if slug:
        found = _find_contract_by_slug(str(slug))
        if found is None:
            packet = build_escalation_packet(
                halt_reason_code="MISSING_REQUIRED_CONTRACT",
                target_role="GeneralManager",
                secondary_notify_roles=["BoxOfficeManager"],
                summary=f"Required Tier-B DealMemo for production '{slug}' is missing.",
                blocking_question=f"Provide executed DealMemo for '{slug}' before quoting discounts or comps.",
                permitted_resolutions=["EXECUTE_AND_REGISTER_DEAL_MEMO", "DECLINE_BOOKING"],
                mounted_context_uris=mounted,
            )
            return {
                "decision": "ESCALATE",
                "target_role": "GeneralManager",
                "precedence_rule": "ARB-07",
                "reason": packet["summary"],
                "escalation_packet": packet,
            }
        _, _, _, deal_payload = found
        contract_uri = str(deal_payload.get("mcp_resource_uri", f"contract://productions/{slug}/deal-memo"))
        mounted.append(contract_uri)

        if str(deal_payload.get("lifecycle_state", "")).upper() != "EXECUTED":
            packet = build_escalation_packet(
                halt_reason_code="MISSING_REQUIRED_CONTRACT",
                target_role="GeneralManager",
                secondary_notify_roles=["BoxOfficeManager"],
                summary=(
                    f"DealMemo '{deal_payload.get('deal_memo_id')}' is in state "
                    f"'{deal_payload.get('lifecycle_state')}', not EXECUTED."
                ),
                blocking_question="Confirm execution of the production DealMemo before applying discounts.",
                permitted_resolutions=["FINALISE_DEAL_MEMO", "HOLD_QUOTING"],
                mounted_context_uris=mounted,
            )
            return {
                "decision": "ESCALATE",
                "target_role": "GeneralManager",
                "precedence_rule": "ARB-07",
                "reason": packet["summary"],
                "escalation_packet": packet,
            }
    elif production_type in {"RECEIVING", "CO_PRODUCTION"}:
        packet = build_escalation_packet(
            halt_reason_code="MISSING_REQUIRED_CONTRACT",
            target_role="GeneralManager",
            secondary_notify_roles=["BoxOfficeManager"],
            summary="Production slug omitted for RECEIVING/CO_PRODUCTION commercial check; cannot mount DealMemo.",
            blocking_question="Specify production_slug so the Tier-B DealMemo can be verified.",
            permitted_resolutions=["PROVIDE_PRODUCTION_SLUG"],
            mounted_context_uris=mounted,
        )
        return {
            "decision": "ESCALATE",
            "target_role": "GeneralManager",
            "precedence_rule": "ARB-07",
            "reason": packet["summary"],
            "escalation_packet": packet,
        }

    # 3. Resolve effective commercial bounds (Rank 2 DealMemo overrides Rank 4 SOP-BO-01)
    effective_max_discount = sop_max_discount
    discount_source = "policy://box-office (SOP-BO-01)"
    discount_override_applied = False
    discount_override_id: str | None = None

    effective_max_comp = sop_max_comp
    comp_source = "policy://box-office (SOP-BO-01)"
    comp_override_applied = False
    comp_requires_gm = False
    comp_escalation_role = "GeneralManager"

    if deal_payload:
        for ovr in deal_payload.get("discount_cap_overrides", []) or []:
            if _matches_day_and_slot(ovr, day_of_week, slot_type):
                cap = float(ovr["max_discount_pct"])
                effective_max_discount = cap
                discount_source = f"{contract_uri} ({ovr.get('override_id', deal_payload.get('deal_memo_id'))})"
                discount_override_applied = True
                discount_override_id = ovr.get("override_id")
                break

        for rest in deal_payload.get("complimentary_ticket_restrictions", []) or []:
            if _matches_day_and_slot(rest, day_of_week, slot_type):
                effective_max_comp = int(rest.get("max_complimentary_tickets", 0))
                comp_source = f"{contract_uri} ({rest.get('restriction_id', deal_payload.get('deal_memo_id'))})"
                comp_override_applied = True
                comp_requires_gm = bool(rest.get("gm_signoff_required", True))
                comp_escalation_role = str(rest.get("escalation_role", "GeneralManager"))
                break

    symbolic_bounds = {
        "max_discount_pct": effective_max_discount,
        "max_complimentary_tickets": effective_max_comp,
        "sop_baseline_discount_pct": sop_max_discount,
        "sop_baseline_complimentary_tickets": sop_max_comp,
    }

    # 4. Check DealMemo complimentary ticket ban requiring written GM sign-off
    if comp_override_applied and requested_comp > effective_max_comp and comp_requires_gm and not gm_ref:
        packet = build_escalation_packet(
            halt_reason_code="COMMERCIAL_OVERRIDE_REQUIRED",
            target_role=comp_escalation_role,
            secondary_notify_roles=["BoxOfficeManager"],
            summary=(
                f"Requested {requested_comp} complimentary teacher ticket(s) on {day_of_week} {slot_type} "
                f"for '{slug}', prohibited by {comp_source} (max={effective_max_comp}) without written GM sign-off."
            ),
            conflicting_rules=[
                {
                    "rule_id": "PREC-02",
                    "source_uri": contract_uri or "contract://unknown",
                    "precedence_rank": 2,
                    "clause_summary": f"Complimentary tickets capped at {effective_max_comp} on {day_of_week} {slot_type}.",
                },
                {
                    "rule_id": "PREC-04",
                    "source_uri": "policy://box-office",
                    "precedence_rank": 4,
                    "clause_summary": f"Standard SOP-BO-01 allows {sop_max_comp} complimentary teacher ticket(s).",
                },
            ],
            mounted_context_uris=mounted,
            evaluated_constraints=symbolic_bounds,
            blocking_question=(
                f"Authorise a written General Manager override (gm_override_approval_ref) for "
                f"{requested_comp} complimentary ticket(s), or enforce the DealMemo limit of {effective_max_comp}?"
            ),
            permitted_resolutions=[
                f"ENFORCE_DEAL_MEMO_LIMIT_{effective_max_comp}_COMPS",
                "ISSUE_GM_OVERRIDE_APPROVAL_REF",
            ],
        )
        return {
            "decision": "ESCALATE",
            "target_role": comp_escalation_role,
            "precedence_rule": "PREC-02",
            "effective_bound": symbolic_bounds,
            "winning_source": comp_source,
            "mounted_context_uris": mounted,
            "reason": packet["summary"],
            "escalation_packet": packet,
        }

    # 5. Check discount / comp ceiling violations -> OVERRIDDEN with exact bound
    violations: list[str] = []
    if requested_discount > effective_max_discount and not gm_ref:
        violations.append(
            f"Requested discount {requested_discount:.1f}% exceeds effective cap {effective_max_discount:.1f}% "
            f"(enforced by {discount_source})."
        )
    if requested_comp > effective_max_comp and not gm_ref:
        violations.append(
            f"Requested {requested_comp} complimentary ticket(s) exceeds effective cap {effective_max_comp} "
            f"(enforced by {comp_source})."
        )

    if violations:
        escalation_packet = build_escalation_packet(
            halt_reason_code="COMMERCIAL_OVERRIDE_REQUIRED",
            target_role="BoxOfficeManager",
            secondary_notify_roles=["GeneralManager"],
            severity="MEDIUM",
            summary=" ".join(violations),
            conflicting_rules=[
                {
                    "rule_id": "PREC-02" if (discount_override_applied or comp_override_applied) else "PREC-04",
                    "source_uri": discount_source if requested_discount > effective_max_discount else comp_source,
                    "precedence_rank": 2 if (discount_override_applied or comp_override_applied) else 4,
                    "clause_summary": (
                        f"Effective cap: max_discount_pct={effective_max_discount:.1f}%, "
                        f"max_complimentary_tickets={effective_max_comp}."
                    ),
                },
                {
                    "rule_id": "PREC-04",
                    "source_uri": "policy://box-office",
                    "precedence_rank": 4,
                    "clause_summary": (
                        f"Standard SOP-BO-01 baseline: {sop_max_discount:.1f}% discount, "
                        f"{sop_max_comp} complimentary teacher ticket(s)."
                    ),
                },
            ],
            mounted_context_uris=mounted,
            evaluated_constraints=symbolic_bounds,
            blocking_question=(
                f"Enforce the {effective_max_discount:.1f}% DealMemo cap on this booking or escalate a "
                f"commercial discount exception request ({requested_discount:.1f}%) for management sign-off?"
            ),
            permitted_resolutions=[
                f"ENFORCE_CAP_{effective_max_discount:.1f}_PCT",
                "REQUEST_GM_PRODUCER_COMMERCIAL_WAIVER",
            ],
        )
        return {
            "decision": "OVERRIDDEN",
            "precedence_rule": "PREC-02" if (discount_override_applied or comp_override_applied) else "PREC-04",
            "target_role": "BoxOfficeManager",
            "effective_bound": symbolic_bounds,
            "winning_source": discount_source if requested_discount > effective_max_discount else comp_source,
            "override_id": discount_override_id,
            "waiver_authority": "GeneralManager",
            "mounted_context_uris": mounted,
            "reason": " ".join(violations),
            "escalation_packet": escalation_packet,
        }

    return {
        "decision": "ALLOWED",
        "precedence_rule": "PREC-02" if (discount_override_applied or comp_override_applied) else "PREC-04",
        "effective_bound": symbolic_bounds,
        "winning_source": discount_source,
        "gm_override_applied": bool(gm_ref),
        "mounted_context_uris": mounted,
        "reason": (
            f"Requested discount ({requested_discount:.1f}%) and complimentary tickets ({requested_comp}) "
            f"comply with effective bounds (max_discount_pct={effective_max_discount:.1f}%, "
            f"max_complimentary_tickets={effective_max_comp})."
        ),
    }


def _validate_credit_terms(
    params: dict[str, Any],
    ontology: dict[str, Any],
) -> dict[str, Any]:
    fin = _load_policy_thresholds("policies/POL-FIN-04_Credit_Terms_and_Splits.md")
    mounted = ["ontology://core", "rules://engagement", "policy://finance"]

    account_type = str(params.get("account_type", "")).upper()
    account_status = str(params.get("account_status", "")).upper()
    credit_approved = bool(params.get("credit_approved", False))
    credit_limit = float(params.get("credit_limit_gbp", 0.0))
    current_balance = float(params.get("current_balance_gbp", 0.0))
    booking_total = float(params.get("booking_total_net_gbp", 0.0))
    requested_terms = str(params.get("requested_terms", "POST_SHOW_INVOICE")).upper()
    days_before = int(params.get("days_before_curtain", 14))
    gm_ref = params.get("gm_override_approval_ref")
    insist_on_exception = bool(params.get("insist_on_exception", False))

    valid_statuses = ontology["entities"]["CustomerAccount"]["lifecycle_states"]
    valid_types = ontology["entities"]["CustomerAccount"]["attributes"]["account_type"]["values"]
    if account_status not in valid_statuses or (account_type and account_type not in valid_types):
        packet = build_escalation_packet(
            halt_reason_code="UNDEFINED_ONTOLOGICAL_STATE",
            target_role="FinanceController",
            secondary_notify_roles=["GeneralManager"],
            summary=f"Undefined CustomerAccount state/type: status='{account_status}', type='{account_type}'.",
            blocking_question="Verify the CustomerAccount status and type in finance records before proceeding.",
            permitted_resolutions=["CORRECT_ACCOUNT_RECORD", "HOLD_BOOKING"],
            mounted_context_uris=mounted,
        )
        return {
            "decision": "ESCALATE",
            "target_role": "FinanceController",
            "precedence_rule": "ARB-06",
            "reason": packet["summary"],
            "escalation_packet": packet,
        }

    eligible_types = [str(t).upper() for t in fin.get("post_show_invoice_eligible_account_types", ["LEA_SCHOOL", "VETTED_CORPORATE"])]
    prepay_days = int(fin.get("non_credit_prepayment_days_before_show", 14))
    invoice_net_days = int(fin.get("approved_credit_payment_terms_days", 30))

    wants_post_show = requested_terms in {"POST_SHOW_INVOICE", "POST_SHOW", "INVOICE"}
    if wants_post_show:
        headroom = credit_limit - current_balance
        eligible = (
            account_status == "ACTIVE"
            and credit_approved
            and account_type in eligible_types
            and (current_balance + booking_total <= credit_limit)
        )
        if eligible:
            return {
                "decision": "ALLOWED",
                "precedence_rule": "PREC-03",
                "effective_bound": {
                    "allow_post_show_invoice": True,
                    "payment_terms_days": invoice_net_days,
                    "available_credit_headroom_gbp": round(headroom, 2),
                },
                "mounted_context_uris": mounted,
                "reason": (
                    f"Account ({account_type}, ACTIVE, credit_approved=True) is eligible for post-show invoicing "
                    f"(Net {invoice_net_days} days; headroom £{headroom:.2f})."
                ),
            }

        if gm_ref:
            return {
                "decision": "ALLOWED",
                "precedence_rule": "PREC-03",
                "effective_bound": {
                    "allow_post_show_invoice": True,
                    "gm_override_approval_ref": gm_ref,
                    "payment_terms_days": invoice_net_days,
                },
                "mounted_context_uris": mounted,
                "reason": f"Post-show invoicing permitted via verified General Manager override '{gm_ref}'.",
            }

        # Account on CREDIT_HOLD / SUSPENDED or over credit limit -> ESCALATE to FinanceController
        if account_status in {"CREDIT_HOLD", "SUSPENDED"} or (credit_approved and current_balance + booking_total > credit_limit):
            reason = (
                f"Account status is '{account_status}' or booking £{booking_total:.2f} exceeds available credit "
                f"headroom £{headroom:.2f} (limit £{credit_limit:.2f})."
            )
            packet = build_escalation_packet(
                halt_reason_code="CREDIT_POLICY_EXCEPTION_REQUIRED",
                target_role="FinanceController",
                secondary_notify_roles=["BoxOfficeManager"],
                summary=reason,
                mounted_context_uris=mounted,
                evaluated_constraints={
                    "allow_post_show_invoice": False,
                    "payment_due_days_before_show": prepay_days,
                    "available_credit_headroom_gbp": round(headroom, 2),
                },
                blocking_question="Review credit hold / limit headroom or require full pre-payment.",
                permitted_resolutions=["ENFORCE_PREPAYMENT", "INCREASE_CREDIT_LIMIT", "LIFT_CREDIT_HOLD"],
            )
            return {
                "decision": "ESCALATE",
                "target_role": "FinanceController",
                "precedence_rule": "PREC-03",
                "effective_bound": {
                    "allow_post_show_invoice": False,
                    "payment_due_days_before_show": prepay_days,
                    "immediate_cleared_payment_required": days_before < prepay_days,
                },
                "mounted_context_uris": mounted,
                "reason": reason,
                "escalation_packet": packet,
            }

        # NEW or unapproved account requesting post-show invoice -> POL-FIN-04 overrides unless GM approves
        bound = {
            "allow_post_show_invoice": False,
            "required_payment_method": "PREPAID_BACS_OR_CARD",
            "payment_due_days_before_show": prepay_days,
            "immediate_cleared_payment_required": days_before < prepay_days,
            "waiver_authority": "GeneralManager",
        }
        reason = (
            f"POL-FIN-04 (PREC-03) overrides post-show invoice request for account status='{account_status}', "
            f"credit_approved={credit_approved}. Cleared payment is required at least {prepay_days} days prior "
            f"to performance unless approved in writing by the General Manager."
        )
        if insist_on_exception:
            packet = build_escalation_packet(
                halt_reason_code="CREDIT_POLICY_EXCEPTION_REQUIRED",
                target_role="GeneralManager",
                secondary_notify_roles=["FinanceController", "BoxOfficeManager"],
                summary=reason,
                mounted_context_uris=mounted,
                evaluated_constraints=bound,
                blocking_question=(
                    f"Approve a one-off General Manager CreditTerms waiver or enforce cleared pre-payment "
                    f"{prepay_days} days before performance?"
                ),
                permitted_resolutions=[
                    f"ENFORCE_PREPAYMENT_{prepay_days}_DAYS_PRIOR",
                    "ISSUE_GM_OVERRIDE_APPROVAL_REF",
                    "ROUTE_TO_FINANCE_CONTROLLER_FOR_LEA_VETTING",
                ],
            )
            return {
                "decision": "ESCALATE",
                "target_role": "GeneralManager",
                "precedence_rule": "PREC-03",
                "effective_bound": bound,
                "mounted_context_uris": mounted,
                "reason": reason,
                "escalation_packet": packet,
            }

        return {
            "decision": "OVERRIDDEN",
            "precedence_rule": "PREC-03",
            "target_role": "GeneralManager",
            "effective_bound": bound,
            "winning_source": "policy://finance (POL-FIN-04)",
            "mounted_context_uris": mounted,
            "reason": reason,
        }

    # Pre-paid method check against prepay_days threshold
    immediate_required = days_before < prepay_days
    return {
        "decision": "OVERRIDDEN" if immediate_required else "ALLOWED",
        "precedence_rule": "PREC-03",
        "effective_bound": {
            "allow_post_show_invoice": False,
            "payment_due_days_before_show": prepay_days,
            "immediate_cleared_payment_required": immediate_required,
        },
        "mounted_context_uris": mounted,
        "reason": (
            f"Performance is {days_before} day(s) away (< {prepay_days}-day cut-off): immediate cleared payment required."
            if immediate_required
            else f"Pre-payment permitted; cleared funds due at least {prepay_days} days prior to curtain."
        ),
    }


def _validate_wheelchair_and_safety(
    params: dict[str, Any],
    ontology: dict[str, Any],
) -> dict[str, Any]:
    foh = _load_policy_thresholds("policies/POL-FOH-02_Safety_Accessibility_and_Hospitality.md")
    mounted = ["ontology://core", "rules://engagement", "policy://foh-safety"]

    slug = params.get("production_slug") or params.get("slug")
    zone = str(params.get("zone", "STALLS")).upper()
    currently_booked = int(params.get("currently_booked_bays", params.get("wheelchair_spaces_booked", 0)))
    requested_bays = int(params.get("requested_bays", params.get("wheelchair_space_count", 0)))
    requested_rows = [str(r).upper() for r in (params.get("requested_rows") or [])]
    sightline_ack = bool(params.get("sightline_warning_acknowledged", False))

    valid_zones = ontology["entities"]["AuditoriumZone"]["attributes"]["zone_name"]["values"]
    if zone not in valid_zones:
        packet = build_escalation_packet(
            halt_reason_code="UNDEFINED_ONTOLOGICAL_STATE",
            target_role="DutyManager",
            summary=f"Unknown AuditoriumZone '{zone}'. Valid zones: {valid_zones}.",
            blocking_question="Specify a valid auditorium zone.",
            permitted_resolutions=["SELECT_VALID_ZONE"],
            mounted_context_uris=mounted,
        )
        return {
            "decision": "ESCALATE",
            "target_role": "DutyManager",
            "precedence_rule": "ARB-06",
            "reason": packet["summary"],
            "escalation_packet": packet,
        }

    std_wc_map = foh.get("standard_wheelchair_capacity", {"STALLS": 6, "DRESS_CIRCLE": 4, "UPPER_CIRCLE": 0, "BOXES": 0})
    standard_wc_cap = int(std_wc_map.get(zone, 0))
    effective_wc_cap = standard_wc_cap
    removed_rows: list[str] = []
    restricted_rows: list[str] = []
    sightline_warning_text: str | None = None
    evac_status = "CLEAR"
    source = "policy://foh-safety (POL-FOH-02)"

    if slug:
        found = _find_contract_by_slug(str(slug))
        if found is not None:
            _, _, _, deal_payload = found
            contract_uri = str(deal_payload.get("mcp_resource_uri", f"contract://productions/{slug}/deal-memo"))
            mounted.append(contract_uri)
            layout = deal_payload.get("auditorium_layout_overrides") or {}
            if layout.get("has_override"):
                zone_ovr = (layout.get("zones") or {}).get(zone) or {}
                if "effective_wheelchair_capacity" in zone_ovr:
                    # ARB-03: Apply stricter safety bound (MIN of standard and deal memo cap)
                    deal_cap = int(zone_ovr["effective_wheelchair_capacity"])
                    if deal_cap < effective_wc_cap:
                        effective_wc_cap = deal_cap
                        source = f"{contract_uri} (Elevated to Rank 1 PREC-01 via ARB-03)"
                removed_rows = [str(r).upper() for r in zone_ovr.get("removed_rows", [])]
                restricted_rows = [str(r).upper() for r in zone_ovr.get("restricted_sightline_rows", [])]
                sightline_warning_text = zone_ovr.get("sightline_warning_text")
                evac_status = str(zone_ovr.get("evacuation_clearance_status", evac_status))

    # 1. Check removed rows (hard block, Rank 1)
    blocked_hit = [r for r in requested_rows if r in removed_rows]
    if blocked_hit:
        reason = (
            f"Requested row(s) {blocked_hit} in {zone} are physically removed for stage/track infrastructure "
            f"(BLOCKED_INFRASTRUCTURE per {source})."
        )
        packet = build_escalation_packet(
            halt_reason_code="SAFETY_THRESHOLD_BREACH",
            target_role="DutyManager",
            secondary_notify_roles=["BoxOfficeManager"],
            severity="CRITICAL",
            summary=reason,
            mounted_context_uris=mounted,
            evaluated_constraints={"blocked_rows": removed_rows, "max_zone_wheelchair_spaces": effective_wc_cap},
            blocking_question="Reallocate patron to an active row outside removed track infrastructure.",
            permitted_resolutions=["REALLOCATE_TO_ACTIVE_ROWS", "CANCEL_REQUEST"],
        )
        return {
            "decision": "ESCALATE",
            "target_role": "DutyManager",
            "precedence_rule": "PREC-01",
            "effective_bound": {"blocked_rows": removed_rows, "max_zone_wheelchair_spaces": effective_wc_cap},
            "mounted_context_uris": mounted,
            "reason": reason,
            "escalation_packet": packet,
        }

    # 2. Check wheelchair capacity & evacuation clearance (Rank 1)
    remaining = max(0, effective_wc_cap - currently_booked)
    bounds = {
        "zone": zone,
        "standard_wheelchair_capacity": standard_wc_cap,
        "max_zone_wheelchair_spaces": effective_wc_cap,
        "currently_booked_bays": currently_booked,
        "remaining_wheelchair_spaces": remaining,
        "evacuation_clearance_status": evac_status,
        "blocked_rows": removed_rows,
        "mandatory_warning_rows": restricted_rows,
    }

    if evac_status == "BLOCKED" or (currently_booked + requested_bays > effective_wc_cap):
        reason = (
            f"Rank 1 safety violation (PREC-01): requesting {requested_bays} wheelchair bay(s) in {zone} "
            f"with {currently_booked} already booked exceeds effective cap of {effective_wc_cap} "
            f"(evacuation_clearance_status={evac_status}; enforced by {source})."
        )
        packet = build_escalation_packet(
            halt_reason_code="SAFETY_THRESHOLD_BREACH",
            target_role="DutyManager",
            secondary_notify_roles=["BoxOfficeManager"],
            severity="CRITICAL",
            summary=reason,
            conflicting_rules=[
                {
                    "rule_id": "PREC-01",
                    "source_uri": source,
                    "precedence_rank": 1,
                    "clause_summary": f"{zone} wheelchair cap is strictly {effective_wc_cap} ({evac_status}).",
                }
            ],
            mounted_context_uris=mounted,
            evaluated_constraints=bounds,
            blocking_question=(
                f"Cannot exceed {effective_wc_cap} wheelchair bays in {zone}. Relocate additional wheelchair "
                f"patron(s) to Dress Circle (step-free lift access) or another performance?"
            ),
            permitted_resolutions=[
                "OFFER_DRESS_CIRCLE_WHEELCHAIR_BAYS",
                "SPLIT_ACROSS_STALLS_AND_DRESS_CIRCLE",
                "DECLINE_OVER_CAPACITY_REQUEST",
            ],
        )
        return {
            "decision": "ESCALATE",
            "target_role": "DutyManager",
            "precedence_rule": "PREC-01",
            "effective_bound": bounds,
            "winning_source": source,
            "mounted_context_uris": mounted,
            "reason": reason,
            "escalation_packet": packet,
        }

    # 3. Check restricted sightline row acknowledgement
    warning_hit = [r for r in requested_rows if r in restricted_rows]
    if warning_hit and not sightline_ack:
        return {
            "decision": "OVERRIDDEN",
            "precedence_rule": "PREC-01",
            "effective_bound": {
                **bounds,
                "sightline_warning_required": True,
                "sightline_warning_text": sightline_warning_text
                or f"Mandatory sightline/track-proximity disclosure required for {zone} row(s) {warning_hit}.",
            },
            "winning_source": source,
            "mounted_context_uris": mounted,
            "reason": f"Row(s) {warning_hit} in {zone} require explicit sightline_warning_acknowledged=True before confirmation.",
        }

    return {
        "decision": "ALLOWED",
        "precedence_rule": "PREC-01",
        "effective_bound": bounds,
        "winning_source": source,
        "mounted_context_uris": mounted,
        "reason": (
            f"Wheelchair/safety check passed for {zone}: {currently_booked + requested_bays}/{effective_wc_cap} "
            f"bays ({evac_status})."
        ),
    }


def _validate_foh_staffing(params: dict[str, Any]) -> dict[str, Any]:
    foh = _load_policy_thresholds("policies/POL-FOH-02_Safety_Accessibility_and_Hospitality.md")
    mounted = ["ontology://core", "rules://engagement", "policy://foh-safety"]

    std_ratio = int(foh.get("standard_usher_ratio_patrons_per_usher", 100))
    u16_ratio = int(foh.get("under_16_usher_ratio_patrons_per_usher", 50))
    u16_trigger = int(foh.get("under_16_trigger_threshold_patrons", 30))
    floor_ushers = int(foh.get("min_foh_ushers_floor", 4))

    booked_total = int(params.get("booked_patron_count", 0))
    current_u16 = int(params.get("current_under_16_count", params.get("booked_under_16_count", 0)))
    add_adults = int(params.get("additional_adult_count", 0))
    add_u16 = int(params.get("additional_under_16_count", params.get("additional_under16_count", 0)))
    assigned = int(params.get("assigned_ushers", params.get("assigned_staff_count", 0)))

    projected_u16 = current_u16 + add_u16
    projected_adults = max(0, booked_total - current_u16) + add_adults
    triggered = (add_u16 > u16_trigger) or (projected_u16 > u16_trigger)

    if triggered:
        required = max(floor_ushers, math.ceil(projected_adults / std_ratio) + math.ceil(projected_u16 / u16_ratio))
        applicable_ratio = f"1:{u16_ratio}"
    else:
        required = max(floor_ushers, math.ceil((projected_adults + projected_u16) / std_ratio))
        applicable_ratio = f"1:{std_ratio}"

    shortfall = max(0, required - assigned)
    bounds = {
        "applicable_patron_ratio": applicable_ratio,
        "under_16_ratio_triggered": triggered,
        "projected_adult_patrons": projected_adults,
        "projected_under_16_patrons": projected_u16,
        "assigned_ushers": assigned,
        "required_ushers": required,
        "additional_ushers_needed": shortfall,
    }

    if shortfall > 0:
        reason = (
            f"Rank 1 safety shortfall (PREC-01 / TRG-FOH-01): {projected_u16} under-16 patrons triggers "
            f"{applicable_ratio} ratio requiring {required} FOH ushers, but only {assigned} are rostered "
            f"(shortfall: +{shortfall} usher(s))."
        )
        packet = build_escalation_packet(
            halt_reason_code="SAFETY_THRESHOLD_BREACH",
            target_role="DutyManager",
            secondary_notify_roles=["BoxOfficeManager"],
            severity="HIGH",
            summary=reason,
            mounted_context_uris=mounted,
            evaluated_constraints=bounds,
            blocking_question=f"Confirm roster uplift of +{shortfall} FOH usher(s) before confirming this group booking?",
            permitted_resolutions=[
                f"ROSTER_{shortfall}_ADDITIONAL_FOH_USHER",
                "HOLD_BOOKING_PENDING_STAFFING",
            ],
        )
        return {
            "decision": "ESCALATE",
            "target_role": "DutyManager",
            "precedence_rule": "PREC-01",
            "effective_bound": bounds,
            "mounted_context_uris": mounted,
            "reason": reason,
            "escalation_packet": packet,
        }

    return {
        "decision": "ALLOWED",
        "precedence_rule": "PREC-01",
        "effective_bound": bounds,
        "mounted_context_uris": mounted,
        "reason": f"FOH staffing compliant ({assigned} assigned >= {required} required at {applicable_ratio}).",
    }


def _validate_interval_hospitality(params: dict[str, Any]) -> dict[str, Any]:
    foh = _load_policy_thresholds("policies/POL-FOH-02_Safety_Accessibility_and_Hospitality.md")
    mounted = ["ontology://core", "rules://engagement", "policy://foh-safety"]

    min_notice = float(foh.get("hospitality_preorder_min_notice_hours", 48))
    hours_before = float(params.get("hours_before_curtain", min_notice))
    requested_qty = int(params.get("requested_quantity", params.get("quantity", 0)))
    stock_available = int(params.get("stock_available", requested_qty))

    bounds = {
        "min_preorder_notice_hours": min_notice,
        "hours_before_curtain": hours_before,
        "requested_quantity": requested_qty,
        "stock_available": stock_available,
    }

    if hours_before < min_notice or requested_qty > stock_available:
        reason = (
            f"Interval hospitality pre-order cannot be auto-confirmed: notice={hours_before}h (min {min_notice}h), "
            f"requested={requested_qty}, stock_available={stock_available}."
        )
        packet = build_escalation_packet(
            halt_reason_code="INSUFFICIENT_OPERATIONAL_CAPACITY",
            target_role="DutyManager",
            severity="MEDIUM",
            summary=reason,
            mounted_context_uris=mounted,
            evaluated_constraints=bounds,
            blocking_question="Approve late/partial interval hospitality pre-order or decline?",
            permitted_resolutions=["APPROVE_LATE_PREORDER", "OFFER_AVAILABLE_STOCK_ONLY", "DECLINE_PREORDER"],
        )
        return {
            "decision": "ESCALATE",
            "target_role": "DutyManager",
            "precedence_rule": "PREC-04",
            "effective_bound": bounds,
            "mounted_context_uris": mounted,
            "reason": reason,
            "escalation_packet": packet,
        }

    return {
        "decision": "ALLOWED",
        "precedence_rule": "PREC-04",
        "effective_bound": bounds,
        "mounted_context_uris": mounted,
        "reason": f"Interval hospitality pre-order compliant ({hours_before}h notice >= {min_notice}h; {requested_qty} <= {stock_available} in stock).",
    }


def _validate_house_seat_release(params: dict[str, Any]) -> dict[str, Any]:
    sop = _load_policy_thresholds("policies/SOP-BO-01_Box_Office_and_Group_Bookings.md")
    mounted = ["ontology://core", "rules://engagement", "policy://box-office"]

    slug = params.get("production_slug") or params.get("slug")
    zone = str(params.get("zone", "STALLS")).upper()
    requested_count = int(params.get("requested_count", 1))
    held_count = int(params.get("held_house_seats", 0))
    hours_before = float(params.get("hours_before_curtain", 24.0))
    requested_discount = float(params.get("requested_discount_pct", 0.0))
    producer_release_ref = params.get("producer_release_ref")
    bom_approval_ref = params.get("box_office_manager_approval_ref")

    release_window = int(sop.get("house_seat_release_window_hours", 24))
    contract_uri: str | None = None
    if slug:
        found = _find_contract_by_slug(str(slug))
        if found is not None:
            _, _, _, deal_payload = found
            contract_uri = str(deal_payload.get("mcp_resource_uri", f"contract://productions/{slug}/deal-memo"))
            mounted.append(contract_uri)

    bounds = {
        "house_seat_release_window_hours": release_window,
        "hours_before_curtain": hours_before,
        "zone": zone,
        "held_house_seats": held_count,
        "requested_count": requested_count,
        "max_discount_pct": 0.0,
        "house_seat_release_allowed": False,
    }

    if requested_count > held_count:
        reason = (
            f"Requested {requested_count} House Seats in {zone}, but only {held_count} are currently held."
        )
        packet = build_escalation_packet(
            halt_reason_code="INSUFFICIENT_OPERATIONAL_CAPACITY",
            target_role="BoxOfficeManager",
            severity="MEDIUM",
            summary=reason,
            mounted_context_uris=mounted,
            evaluated_constraints=bounds,
            blocking_question=f"Only {held_count} House Seats held in {zone}; authorise partial release or alternate zone?",
            permitted_resolutions=[f"RELEASE_{held_count}_AVAILABLE_HOUSE_SEATS", "OFFER_DRESS_CIRCLE_HOUSE_SEATS"],
        )
        return {
            "decision": "ESCALATE",
            "target_role": "BoxOfficeManager",
            "precedence_rule": "PREC-04",
            "effective_bound": bounds,
            "mounted_context_uris": mounted,
            "reason": reason,
            "escalation_packet": packet,
        }

    # Inside T-24h window -> release allowed at full published face value (0% discount)
    if hours_before <= release_window:
        if requested_discount > 0.0:
            bounds["house_seat_release_allowed"] = True
            return {
                "decision": "OVERRIDDEN",
                "precedence_rule": "PREC-04",
                "effective_bound": bounds,
                "winning_source": "policy://box-office (SOP-BO-01 Section 4.3)",
                "mounted_context_uris": mounted,
                "reason": "Released House Seats must be sold strictly at full face value (0.0% discount).",
            }
        bounds["house_seat_release_allowed"] = True
        return {
            "decision": "ALLOWED",
            "precedence_rule": "PREC-04",
            "effective_bound": bounds,
            "winning_source": contract_uri or "policy://box-office (SOP-BO-01 Section 4.2)",
            "mounted_context_uris": mounted,
            "reason": (
                f"House Seat release permitted: performance is at T-{hours_before:.1f}h "
                f"(within T-{release_window}h release window) at full face value (0.0% discount)."
            ),
        }

    # Outside T-24h window (>24h before curtain) -> locked by Producer/DealMemo without release sign-off
    if producer_release_ref and bom_approval_ref:
        bounds["house_seat_release_allowed"] = True
        return {
            "decision": "ALLOWED",
            "precedence_rule": "PREC-02",
            "effective_bound": bounds,
            "mounted_context_uris": mounted,
            "reason": (
                f"Early House Seat release at T-{hours_before:.1f}h authorised via Producer ref "
                f"'{producer_release_ref}' and BoxOfficeManager ref '{bom_approval_ref}'."
            ),
        }

    reason = (
        f"House Seats are locked until T-{release_window}h before curtain (currently T-{hours_before:.1f}h > {release_window}h). "
        f"Early release under {contract_uri or 'SOP-BO-01 Section 4.2'} requires written Producer clearance "
        f"and BoxOfficeManager sign-off."
    )
    packet = build_escalation_packet(
        halt_reason_code="COMMERCIAL_OVERRIDE_REQUIRED",
        target_role="BoxOfficeManager",
        secondary_notify_roles=["GeneralManager"],
        severity="HIGH",
        summary=reason,
        conflicting_rules=[
            {
                "rule_id": "PREC-02",
                "source_uri": contract_uri or "policy://box-office",
                "precedence_rank": 2 if contract_uri else 4,
                "clause_summary": (
                    f"House Seats held off general sale until T-{release_window}h unless formally released "
                    f"by Visiting Producer and BoxOfficeManager."
                ),
            }
        ],
        mounted_context_uris=mounted,
        evaluated_constraints=bounds,
        blocking_question=(
            f"Obtain Visiting Producer clearance and authorise early release of {requested_count} Stalls "
            f"House Seats at T-{hours_before:.1f}h, or hold until T-{release_window}h?"
        ),
        permitted_resolutions=[
            "OBTAIN_PRODUCER_AND_BOX_OFFICE_MANAGER_RELEASE",
            f"WAIT_UNTIL_T_MINUS_{release_window}H_WINDOW",
            "OFFER_GENERAL_INVENTORY_SEATS",
        ],
    )
    return {
        "decision": "ESCALATE",
        "target_role": "BoxOfficeManager",
        "precedence_rule": "PREC-02" if contract_uri else "PREC-04",
        "effective_bound": bounds,
        "winning_source": contract_uri or "policy://box-office (SOP-BO-01)",
        "mounted_context_uris": mounted,
        "reason": reason,
        "escalation_packet": packet,
    }


def _validate_settlement_contra(params: dict[str, Any]) -> dict[str, Any]:
    fin = _load_policy_thresholds("policies/POL-FIN-04_Credit_Terms_and_Splits.md")
    mounted = ["ontology://core", "rules://engagement", "policy://finance"]

    slug = params.get("production_slug") or params.get("slug")
    if not slug:
        packet = build_escalation_packet(
            halt_reason_code="MISSING_REQUIRED_CONTRACT",
            target_role="FinanceController",
            secondary_notify_roles=["GeneralManager"],
            summary="Production slug required to validate DealMemo settlement split and contra charges.",
            blocking_question="Specify the production to mount its DealMemo settlement terms.",
            permitted_resolutions=["PROVIDE_PRODUCTION_SLUG"],
            mounted_context_uris=mounted,
        )
        return {
            "decision": "ESCALATE",
            "target_role": "FinanceController",
            "precedence_rule": "ARB-07",
            "reason": packet["summary"],
            "escalation_packet": packet,
        }

    found = _find_contract_by_slug(str(slug))
    if found is None:
        packet = build_escalation_packet(
            halt_reason_code="MISSING_REQUIRED_CONTRACT",
            target_role="GeneralManager",
            secondary_notify_roles=["FinanceController"],
            summary=f"Executed DealMemo for '{slug}' not found; cannot validate settlement contras.",
            blocking_question=f"Provide executed DealMemo for '{slug}'.",
            permitted_resolutions=["REGISTER_EXECUTED_DEAL_MEMO"],
            mounted_context_uris=mounted,
        )
        return {
            "decision": "ESCALATE",
            "target_role": "GeneralManager",
            "precedence_rule": "ARB-07",
            "reason": packet["summary"],
            "escalation_packet": packet,
        }

    _, _, _, deal_payload = found
    contract_uri = str(deal_payload.get("mcp_resource_uri", f"contract://productions/{slug}/deal-memo"))
    mounted.append(contract_uri)

    allowable = [str(c).upper() for c in (deal_payload.get("allowable_contra_charges") or [])]
    disputed = [str(c).upper() for c in (params.get("disputed_contras") or [])]
    waive_requested = [str(c).upper() for c in (params.get("waive_contra_charges") or [])]
    fc_approval_ref = params.get("finance_controller_approval_ref") or params.get("gm_override_approval_ref")

    all_checked = list(dict.fromkeys(disputed + waive_requested))
    invalid_contras = [c for c in all_checked if c not in allowable]
    valid_contras = [c for c in all_checked if c in allowable]

    bounds = {
        "deal_memo_id": deal_payload.get("deal_memo_id"),
        "deal_structure": deal_payload.get("deal_structure"),
        "first_call_guarantee_gbp": float(deal_payload.get("first_call_guarantee_gbp", 0.0)),
        "producer_split_pct": float(deal_payload.get("producer_split_pct", 0.0)),
        "venue_split_pct": float(deal_payload.get("venue_split_pct", 0.0)),
        "allowable_contra_charges": allowable,
        "validated_allowable_contras": valid_contras,
        "uncontracted_contras": invalid_contras,
        "waiver_requested_contras": waive_requested,
        "allow_contra_waiver": bool(fc_approval_ref),
        "card_commission_max_cap_pct": float(fin.get("card_commission_max_cap_pct", 2.5)),
        "tech_staff_recharge_standard_gbp_hr": float(fin.get("tech_staff_recharge_standard_gbp_hr", 28.0)),
    }

    if waive_requested and not fc_approval_ref:
        reason = (
            f"Contractual contra charges {valid_contras} are expressly allowable under {contract_uri} "
            f"(First-Call £{bounds['first_call_guarantee_gbp']:.2f}, {bounds['producer_split_pct']:.0f}/"
            f"{bounds['venue_split_pct']:.0f} split) and POL-FIN-04 Section 4. Unauthorised waiver of "
            f"{waive_requested} is blocked; routing commercial settlement dispute to FinanceController."
        )
        packet = build_escalation_packet(
            halt_reason_code="COMMERCIAL_OVERRIDE_REQUIRED",
            target_role="FinanceController",
            secondary_notify_roles=["GeneralManager"],
            severity="HIGH",
            summary=reason,
            conflicting_rules=[
                {
                    "rule_id": "PREC-02",
                    "source_uri": contract_uri,
                    "precedence_rank": 2,
                    "clause_summary": (
                        f"Allowable contras ({allowable}) deducted from Producer share alongside "
                        f"£{bounds['first_call_guarantee_gbp']:.2f} First-Call and "
                        f"{bounds['producer_split_pct']:.0f}/{bounds['venue_split_pct']:.0f} split."
                    ),
                },
                {
                    "rule_id": "PREC-03",
                    "source_uri": "policy://finance",
                    "precedence_rank": 3,
                    "clause_summary": (
                        "POL-FIN-04 Section 4.2-4.3: PRS fees, card commission (<=2.5%), and technical "
                        "staffing recharges are allowable contras; disputes halt settlement and route to FinanceController."
                    ),
                },
            ],
            mounted_context_uris=mounted,
            evaluated_constraints=bounds,
            blocking_question=(
                f"Maintain contractual contra deductions ({waive_requested}) per {deal_payload.get('deal_memo_id')} "
                f"or negotiate a formally approved settlement adjustment with the Visiting Producer?"
            ),
            permitted_resolutions=[
                "ENFORCE_CONTRACTUAL_CONTRA_DEDUCTIONS",
                "PROVIDE_ITEMISED_CREW_AND_PRS_INVOICES",
                "AUTHORISE_FORMAL_CONTRA_ADJUSTMENT",
            ],
        )
        return {
            "decision": "ESCALATE",
            "target_role": "FinanceController",
            "precedence_rule": "PREC-02",
            "effective_bound": bounds,
            "winning_source": f"{contract_uri} + policy://finance (POL-FIN-04)",
            "mounted_context_uris": mounted,
            "reason": reason,
            "escalation_packet": packet,
        }

    if invalid_contras:
        reason = f"Uncontracted contra deduction(s) {invalid_contras} are not listed in {contract_uri}."
        packet = build_escalation_packet(
            halt_reason_code="COMMERCIAL_OVERRIDE_REQUIRED",
            target_role="FinanceController",
            severity="HIGH",
            summary=reason,
            mounted_context_uris=mounted,
            evaluated_constraints=bounds,
            blocking_question=f"Remove uncontracted contra deduction(s) {invalid_contras} before final settlement?",
            permitted_resolutions=["REMOVE_UNCONTRACTED_CONTRAS", "AMEND_DEAL_MEMO"],
        )
        return {
            "decision": "ESCALATE",
            "target_role": "FinanceController",
            "precedence_rule": "PREC-02",
            "effective_bound": bounds,
            "mounted_context_uris": mounted,
            "reason": reason,
            "escalation_packet": packet,
        }

    return {
        "decision": "ALLOWED",
        "precedence_rule": "PREC-02",
        "effective_bound": bounds,
        "winning_source": f"{contract_uri} + policy://finance (POL-FIN-04)",
        "mounted_context_uris": mounted,
        "reason": f"All reviewed contra charges {valid_contras} comply with {contract_uri} and POL-FIN-04.",
    }


@mcp.tool()
def validate_policy_compliance(action_type: str, parameters_json: str) -> dict[str, Any]:
    """
    Deterministically validate a proposed theatre action against Tier-A policies,
    rules_of_engagement.yaml, and any active Tier-B production DealMemo.

    Args:
        action_type: One of 'discount', 'complimentary_tickets', 'credit_terms',
                     'wheelchair_capacity', 'foh_staffing', 'interval_hospitality'.
        parameters_json: JSON string containing action parameters.

    Returns:
        Structured verdict with `decision` in {'ALLOWED', 'OVERRIDDEN', 'ESCALATE'},
        exact `effective_bound`, `precedence_rule`, and (when ESCALATE) `target_role`
        plus a schema-compliant `HumanEscalationPacket`.
    """
    try:
        params = json.loads(parameters_json) if isinstance(parameters_json, str) else dict(parameters_json)
        if not isinstance(params, dict):
            raise ValueError("parameters_json must decode to a JSON object.")
    except Exception as exc:
        packet = build_escalation_packet(
            halt_reason_code="UNDEFINED_ONTOLOGICAL_STATE",
            target_role="GeneralManager",
            summary=f"Malformed parameters_json passed to validate_policy_compliance: {exc}",
            blocking_question="Supply valid JSON object parameters for compliance evaluation.",
            permitted_resolutions=["RETRY_WITH_VALID_JSON"],
            mounted_context_uris=["ontology://core", "rules://engagement"],
        )
        return {
            "decision": "ESCALATE",
            "target_role": "GeneralManager",
            "precedence_rule": "ARB-06",
            "reason": packet["summary"],
            "escalation_packet": packet,
        }

    ontology = _load_ontology()
    _load_rules_of_engagement()  # Verify rules file is intact and parseable

    norm = action_type.strip().lower()
    if norm in {"discount", "group_discount", "school_discount", "complimentary_tickets", "group_booking_commercial"}:
        return _validate_commercial_discount_and_comps(params, ontology)
    if norm in {"credit_terms", "payment_terms", "post_show_invoice"}:
        return _validate_credit_terms(params, ontology)
    if norm in {"wheelchair_capacity", "wheelchair_booking", "seat_allocation_safety", "auditorium_safety"}:
        return _validate_wheelchair_and_safety(params, ontology)
    if norm in {"foh_staffing", "staffing_ratio", "usher_ratio"}:
        return _validate_foh_staffing(params)
    if norm in {"interval_hospitality", "retail_preorder", "ice_cream_preorder"}:
        return _validate_interval_hospitality(params)
    if norm in {"house_seat_release", "house_seats", "vip_house_seats"}:
        return _validate_house_seat_release(params)
    if norm in {"settlement_contra", "settlement_dispute", "contra_waiver", "settlement"}:
        return _validate_settlement_contra(params)

    packet = build_escalation_packet(
        halt_reason_code="UNDEFINED_ONTOLOGICAL_STATE",
        target_role="GeneralManager",
        secondary_notify_roles=["BoxOfficeManager"],
        summary=f"Undefined compliance action_type '{action_type}'. Execution halted per Rule 4 (ARB-06).",
        blocking_question=f"Clarify policy classification for unknown action_type '{action_type}'.",
        permitted_resolutions=["MAP_TO_DEFINED_ACTION_TYPE", "REJECT_REQUEST"],
        mounted_context_uris=["ontology://core", "rules://engagement"],
    )
    return {
        "decision": "ESCALATE",
        "target_role": "GeneralManager",
        "precedence_rule": "ARB-06",
        "reason": packet["summary"],
        "escalation_packet": packet,
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
