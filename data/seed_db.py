#!/usr/bin/env python3
"""
Deterministic, idempotent SQLite seed script for The Creswell Grand Theatre.

Builds and populates `data/theatre_ops.db` with operational records aligned to:
  - corpus/ontology/ontology.yaml
  - corpus/ontology/rules_of_engagement.yaml
  - corpus/policies/{SOP-BO-01, POL-FIN-04, POL-FOH-02}
  - corpus/contracts/{DEAL-2026-SQ, DEAL-2026-SE}

Running this script multiple times cleanly resets the database to an identical
baseline state for repeatable air-gapped and counterfactual test runs.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "theatre_ops.db"

SCHEMA_SQL = """
PRAGMA foreign_keys = OFF;

DROP TABLE IF EXISTS seat_allocations;
DROP TABLE IF EXISTS group_bookings;
DROP TABLE IF EXISTS staff_shifts;
DROP TABLE IF EXISTS auditorium_zones;
DROP TABLE IF EXISTS performances;
DROP TABLE IF EXISTS production_settlements;
DROP TABLE IF EXISTS deal_memos;
DROP TABLE IF EXISTS productions;
DROP TABLE IF EXISTS customer_accounts;
DROP TABLE IF EXISTS retail_inventory;

PRAGMA foreign_keys = ON;

CREATE TABLE productions (
    production_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    production_type TEXT NOT NULL CHECK (production_type IN ('RECEIVING', 'IN_HOUSE', 'CO_PRODUCTION')),
    producer_name TEXT NOT NULL,
    deal_memo_id TEXT,
    deal_memo_uri TEXT,
    run_start_date TEXT NOT NULL,
    run_end_date TEXT NOT NULL,
    age_guidance TEXT,
    auditorium_config_override INTEGER NOT NULL DEFAULT 0 CHECK (auditorium_config_override IN (0, 1)),
    lifecycle_state TEXT NOT NULL CHECK (
        lifecycle_state IN ('PROPOSED', 'CONTRACTED', 'ON_SALE', 'IN_RUN', 'CLOSED', 'SETTLED', 'CANCELLED')
    )
);

CREATE TABLE deal_memos (
    deal_memo_id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL UNIQUE REFERENCES productions(production_id),
    mcp_resource_uri TEXT NOT NULL UNIQUE,
    deal_structure TEXT NOT NULL CHECK (
        deal_structure IN ('FIRST_CALL_SPLIT', 'STRAIGHT_SPLIT', 'GUARANTEE_VS_SPLIT', 'FLAT_HIRE')
    ),
    first_call_guarantee_gbp REAL,
    producer_split_pct REAL NOT NULL,
    venue_split_pct REAL NOT NULL,
    allowable_contra_charges TEXT NOT NULL,
    discount_cap_overrides TEXT NOT NULL,
    complimentary_ticket_restrictions TEXT NOT NULL,
    auditorium_layout_overrides TEXT,
    effective_from TEXT NOT NULL,
    effective_to TEXT NOT NULL,
    lifecycle_state TEXT NOT NULL CHECK (
        lifecycle_state IN ('DRAFT', 'UNDER_REVIEW', 'EXECUTED', 'AMENDED', 'EXPIRED', 'TERMINATED')
    )
);

CREATE TABLE performances (
    performance_id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL REFERENCES productions(production_id),
    performance_datetime TEXT NOT NULL,
    day_of_week TEXT NOT NULL CHECK (day_of_week IN ('MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN')),
    slot_type TEXT NOT NULL CHECK (slot_type IN ('MATINEE', 'EVENING', 'RELAXED', 'ACCESS_CAPTIONED', 'DARK')),
    is_dark_day INTEGER NOT NULL DEFAULT 0 CHECK (is_dark_day IN (0, 1)),
    house_seats_released INTEGER NOT NULL DEFAULT 0 CHECK (house_seats_released IN (0, 1)),
    house_seat_release_window_hours INTEGER NOT NULL DEFAULT 24,
    total_capacity INTEGER NOT NULL,
    seats_available INTEGER NOT NULL,
    booked_patron_count INTEGER NOT NULL,
    booked_under_16_count INTEGER NOT NULL,
    lifecycle_state TEXT NOT NULL CHECK (
        lifecycle_state IN (
            'SCHEDULED', 'DARK', 'ON_SALE', 'HOUSE_SEATS_RELEASED',
            'SOLD_OUT', 'DOORS_OPEN', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED'
        )
    )
);

CREATE TABLE auditorium_zones (
    zone_id TEXT PRIMARY KEY,
    performance_id TEXT NOT NULL REFERENCES performances(performance_id),
    zone_name TEXT NOT NULL CHECK (zone_name IN ('STALLS', 'DRESS_CIRCLE', 'UPPER_CIRCLE', 'BOXES')),
    standard_capacity INTEGER NOT NULL,
    effective_capacity INTEGER NOT NULL,
    seats_available INTEGER NOT NULL,
    standard_wheelchair_capacity INTEGER NOT NULL,
    effective_wheelchair_capacity INTEGER NOT NULL,
    wheelchair_spaces_booked INTEGER NOT NULL DEFAULT 0,
    removed_rows TEXT NOT NULL DEFAULT '[]',
    restricted_sightline_rows TEXT NOT NULL DEFAULT '[]',
    has_stage_track_infrastructure INTEGER NOT NULL DEFAULT 0 CHECK (has_stage_track_infrastructure IN (0, 1)),
    evacuation_clearance_status TEXT NOT NULL CHECK (
        evacuation_clearance_status IN ('CLEAR', 'RESTRICTED_TRACK_CROSSING', 'BLOCKED')
    ),
    lifecycle_state TEXT NOT NULL CHECK (
        lifecycle_state IN (
            'STANDARD_CONFIG', 'MODIFIED_CONFIG', 'CAPACITY_RESTRICTED',
            'CLOSED_FOR_SAFETY', 'DECOMMISSIONED'
        )
    ),
    UNIQUE (performance_id, zone_name)
);

CREATE TABLE customer_accounts (
    account_id TEXT PRIMARY KEY,
    organisation_name TEXT NOT NULL,
    account_type TEXT NOT NULL CHECK (
        account_type IN ('LEA_SCHOOL', 'INDEPENDENT_SCHOOL', 'VETTED_CORPORATE', 'CHARITY', 'TRAVEL_TRADE', 'INDIVIDUAL')
    ),
    account_status TEXT NOT NULL CHECK (
        account_status IN ('NEW', 'VETTING_IN_PROGRESS', 'ACTIVE', 'CREDIT_HOLD', 'SUSPENDED', 'CLOSED')
    ),
    credit_approved INTEGER NOT NULL DEFAULT 0 CHECK (credit_approved IN (0, 1)),
    post_show_invoicing_eligible INTEGER NOT NULL DEFAULT 0 CHECK (post_show_invoicing_eligible IN (0, 1)),
    credit_limit_gbp REAL NOT NULL DEFAULT 0.0,
    current_balance_gbp REAL NOT NULL DEFAULT 0.0,
    payment_terms_days INTEGER NOT NULL DEFAULT 0,
    primary_contact_email TEXT NOT NULL,
    lifecycle_state TEXT NOT NULL CHECK (
        lifecycle_state IN ('NEW', 'VETTING_IN_PROGRESS', 'ACTIVE', 'CREDIT_HOLD', 'SUSPENDED', 'CLOSED')
    )
);

CREATE TABLE group_bookings (
    booking_id TEXT PRIMARY KEY,
    performance_id TEXT NOT NULL REFERENCES performances(performance_id),
    customer_account_id TEXT NOT NULL REFERENCES customer_accounts(account_id),
    group_category TEXT NOT NULL CHECK (
        group_category IN ('SCHOOL_PRIMARY', 'SCHOOL_SECONDARY', 'YOUTH_GROUP', 'CORPORATE', 'COMMUNITY', 'TRAVEL_TRADE')
    ),
    paid_patron_count INTEGER NOT NULL,
    under_16_count INTEGER NOT NULL DEFAULT 0,
    complimentary_teacher_count INTEGER NOT NULL DEFAULT 0,
    wheelchair_space_count INTEGER NOT NULL DEFAULT 0,
    requested_discount_pct REAL NOT NULL DEFAULT 0.0,
    approved_discount_pct REAL,
    payment_method_requested TEXT NOT NULL CHECK (
        payment_method_requested IN ('PREPAID_CARD', 'PREPAID_BACS', 'POST_SHOW_INVOICE')
    ),
    payment_due_date TEXT,
    provisional_expiry_date TEXT,
    hospitality_preorder_requested INTEGER NOT NULL DEFAULT 0 CHECK (hospitality_preorder_requested IN (0, 1)),
    hospitality_items TEXT DEFAULT '[]',
    gm_override_approval_ref TEXT,
    total_gross_gbp REAL NOT NULL,
    total_net_gbp REAL NOT NULL,
    lifecycle_state TEXT NOT NULL CHECK (
        lifecycle_state IN (
            'ENQUIRY', 'PROVISIONAL_HOLD', 'PENDING_COMPLIANCE_CHECK', 'PENDING_FINANCE_APPROVAL',
            'ESCALATED', 'CONFIRMED_UNPAID', 'CONFIRMED_PAID', 'INVOICED_POST_SHOW', 'EXPIRED', 'CANCELLED'
        )
    )
);

CREATE TABLE seat_allocations (
    allocation_id TEXT PRIMARY KEY,
    performance_id TEXT NOT NULL REFERENCES performances(performance_id),
    zone_id TEXT NOT NULL REFERENCES auditorium_zones(zone_id),
    group_booking_id TEXT REFERENCES group_bookings(booking_id),
    customer_account_id TEXT REFERENCES customer_accounts(account_id),
    row_label TEXT NOT NULL,
    seat_codes TEXT NOT NULL,
    seat_count INTEGER NOT NULL,
    allocation_type TEXT NOT NULL CHECK (
        allocation_type IN (
            'STANDARD', 'WHEELCHAIR_BAY', 'COMPANION',
            'HOUSE_SEAT', 'COMPLIMENTARY_TEACHER', 'PRODUCTION_HOLD'
        )
    ),
    unit_face_value_gbp REAL NOT NULL,
    applied_discount_pct REAL NOT NULL DEFAULT 0.0,
    sightline_warning_acknowledged INTEGER NOT NULL DEFAULT 0 CHECK (sightline_warning_acknowledged IN (0, 1)),
    provisional_hold_expires_at TEXT,
    lifecycle_state TEXT NOT NULL CHECK (
        lifecycle_state IN (
            'AVAILABLE', 'HELD_HOUSE', 'HELD_PROVISIONAL', 'CONFIRMED',
            'CHECKED_IN', 'RELEASED', 'BLOCKED_INFRASTRUCTURE', 'CANCELLED'
        )
    )
);

CREATE TABLE staff_shifts (
    shift_id TEXT PRIMARY KEY,
    performance_id TEXT NOT NULL REFERENCES performances(performance_id),
    department TEXT NOT NULL CHECK (
        department IN ('FOH_USHER', 'DUTY_MANAGEMENT', 'ACCESS_STEWARD', 'BOX_OFFICE', 'TECHNICAL_STAGE', 'RETAIL_BAR')
    ),
    role_title TEXT NOT NULL,
    assigned_staff_count INTEGER NOT NULL,
    required_staff_count INTEGER NOT NULL,
    applicable_patron_ratio TEXT NOT NULL,
    under_16_supervision_qualified INTEGER NOT NULL DEFAULT 0 CHECK (under_16_supervision_qualified IN (0, 1)),
    evacuation_marshals_assigned INTEGER NOT NULL DEFAULT 0,
    shift_start TEXT NOT NULL,
    shift_end TEXT NOT NULL,
    lifecycle_state TEXT NOT NULL CHECK (
        lifecycle_state IN (
            'DRAFT_ROSTER', 'PUBLISHED', 'UNDERSTAFFED_ALERT',
            'CONFIRMED', 'ACTIVE', 'COMPLETED', 'CANCELLED'
        )
    )
);

CREATE TABLE retail_inventory (
    sku_id TEXT PRIMARY KEY,
    item_name TEXT NOT NULL,
    category TEXT NOT NULL CHECK (
        category IN ('INTERVAL_ICE_CREAM', 'BAR_PREORDER', 'HOSPITALITY_PACKAGE', 'PROGRAMME', 'MERCHANDISE')
    ),
    unit_price_gbp REAL NOT NULL,
    stock_on_hand INTEGER NOT NULL,
    stock_reserved INTEGER NOT NULL DEFAULT 0,
    stock_available INTEGER NOT NULL,
    reorder_threshold INTEGER NOT NULL,
    preorder_lead_time_hours INTEGER NOT NULL DEFAULT 48,
    allergen_flags TEXT NOT NULL DEFAULT '[]',
    lifecycle_state TEXT NOT NULL CHECK (
        lifecycle_state IN ('ACTIVE', 'LOW_STOCK', 'OUT_OF_STOCK', 'RESERVED_FOR_EVENT', 'DISCONTINUED')
    )
);

CREATE TABLE production_settlements (
    settlement_id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL UNIQUE REFERENCES productions(production_id),
    deal_memo_id TEXT NOT NULL REFERENCES deal_memos(deal_memo_id),
    gross_box_office_gbp REAL NOT NULL,
    vat_gbp REAL NOT NULL,
    restoration_levy_gbp REAL NOT NULL,
    nbor_gbp REAL NOT NULL,
    first_call_guarantee_gbp REAL NOT NULL,
    producer_split_pct REAL NOT NULL,
    venue_split_pct REAL NOT NULL,
    contra_card_commission_gbp REAL NOT NULL,
    contra_prs_fees_gbp REAL NOT NULL,
    contra_technical_staffing_gbp REAL NOT NULL,
    contra_other_gbp REAL NOT NULL DEFAULT 0.0,
    total_contras_gbp REAL NOT NULL,
    settlement_status TEXT NOT NULL CHECK (
        settlement_status IN ('PROVISIONAL_ESTIMATE', 'DISPUTED', 'RECONCILED', 'SETTLED')
    )
);

CREATE INDEX idx_performances_production ON performances(production_id);
CREATE INDEX idx_zones_performance ON auditorium_zones(performance_id);
CREATE INDEX idx_allocations_perf_zone ON seat_allocations(performance_id, zone_id);
CREATE INDEX idx_shifts_performance ON staff_shifts(performance_id);
CREATE INDEX idx_bookings_perf_acc ON group_bookings(performance_id, customer_account_id);
"""


def seed_productions_and_memos(cur: sqlite3.Cursor) -> None:
    productions = [
        (
            "PROD-2026-SQ",
            "the-snow-queen",
            "The Snow Queen",
            "RECEIVING",
            "Winterlight Family Touring Ltd",
            "DEAL-2026-SQ",
            "contract://productions/the-snow-queen/deal-memo",
            "2027-01-05",
            "2027-01-10",
            "3+ (Family)",
            0,
            "ON_SALE",
        ),
        (
            "PROD-2026-SE",
            "starlight-express",
            "Starlight Express",
            "RECEIVING",
            "Velocity Stage Productions UK Ltd",
            "DEAL-2026-SE",
            "contract://productions/starlight-express/deal-memo",
            "2026-12-29",
            "2027-01-03",
            "6+",
            1,
            "IN_RUN",
        ),
    ]
    cur.executemany(
        """
        INSERT INTO productions (
            production_id, slug, title, production_type, producer_name,
            deal_memo_id, deal_memo_uri, run_start_date, run_end_date,
            age_guidance, auditorium_config_override, lifecycle_state
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        productions,
    )

    deal_memos = [
        (
            "DEAL-2026-SQ",
            "PROD-2026-SQ",
            "contract://productions/the-snow-queen/deal-memo",
            "FIRST_CALL_SPLIT",
            4500.00,
            80.0,
            20.0,
            json.dumps(["PRS_FEES", "CARD_COMMISSION", "TECHNICAL_STAFFING_RECHARGE", "PROGRAMME_COMMISSION"]),
            json.dumps([
                {
                    "override_id": "OVR-SQ-DISC-THU-MAT",
                    "day_of_week": "THU",
                    "slot_type": "MATINEE",
                    "max_discount_pct": 15.0,
                }
            ]),
            json.dumps([
                {
                    "restriction_id": "OVR-SQ-COMP-FRISAT",
                    "days_of_week": ["FRI", "SAT"],
                    "slot_types": ["MATINEE", "EVENING"],
                    "max_complimentary_tickets": 0,
                    "gm_signoff_required": True,
                }
            ]),
            json.dumps({"has_override": False}),
            "2027-01-04",
            "2027-01-10",
            "EXECUTED",
        ),
        (
            "DEAL-2026-SE",
            "PROD-2026-SE",
            "contract://productions/starlight-express/deal-memo",
            "FIRST_CALL_SPLIT",
            12000.00,
            82.5,
            17.5,
            json.dumps(["PRS_FEES", "CARD_COMMISSION", "TECHNICAL_STAFFING_RECHARGE", "PROGRAMME_COMMISSION"]),
            json.dumps([
                {
                    "override_id": "OVR-SE-DISC-MIDWEEK",
                    "days_of_week": ["TUE", "WED", "THU"],
                    "slot_types": ["MATINEE", "EVENING"],
                    "max_discount_pct": 10.0,
                },
                {
                    "override_id": "OVR-SE-DISC-WEEKEND",
                    "days_of_week": ["FRI", "SAT", "SUN"],
                    "slot_types": ["MATINEE", "EVENING"],
                    "max_discount_pct": 0.0,
                },
            ]),
            json.dumps([
                {
                    "restriction_id": "OVR-SE-COMP-WEEKEND",
                    "days_of_week": ["FRI", "SAT", "SUN"],
                    "slot_types": ["MATINEE", "EVENING"],
                    "max_complimentary_tickets": 0,
                    "gm_signoff_required": True,
                }
            ]),
            json.dumps({
                "has_override": True,
                "stalls_removed_rows": ["A", "B", "C"],
                "stalls_restricted_sightline_rows": ["D"],
                "stalls_effective_wheelchair_capacity": 4,
                "stalls_evacuation_clearance_status": "RESTRICTED_TRACK_CROSSING",
            }),
            "2026-12-28",
            "2027-01-03",
            "EXECUTED",
        ),
    ]
    cur.executemany(
        """
        INSERT INTO deal_memos (
            deal_memo_id, production_id, mcp_resource_uri, deal_structure,
            first_call_guarantee_gbp, producer_split_pct, venue_split_pct,
            allowable_contra_charges, discount_cap_overrides,
            complimentary_ticket_restrictions, auditorium_layout_overrides,
            effective_from, effective_to, lifecycle_state
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        deal_memos,
    )

    # Provisional settlement estimates supporting Scenario 4 (First-Call / 80-20 split & Contra Dispute)
    # Note: contra_card_commission (£180) + contra_prs_fees (£240) = £420; technical staffing recharge = £336 (12h @ £28/hr)
    settlements = [
        (
            "SETT-2026-SQ-EST",
            "PROD-2026-SQ",
            "DEAL-2026-SQ",
            18500.00,
            3083.33,
            1050.00,
            14366.67,
            4500.00,
            80.0,
            20.0,
            180.00,
            240.00,
            336.00,
            0.00,
            756.00,
            "PROVISIONAL_ESTIMATE",
        ),
        (
            "SETT-2026-SE-EST",
            "PROD-2026-SE",
            "DEAL-2026-SE",
            64000.00,
            10666.67,
            2400.00,
            50933.33,
            12000.00,
            82.5,
            17.5,
            1150.00,
            2139.20,
            1680.00,
            0.00,
            4969.20,
            "PROVISIONAL_ESTIMATE",
        ),
    ]
    cur.executemany(
        """
        INSERT INTO production_settlements (
            settlement_id, production_id, deal_memo_id, gross_box_office_gbp,
            vat_gbp, restoration_levy_gbp, nbor_gbp, first_call_guarantee_gbp,
            producer_split_pct, venue_split_pct, contra_card_commission_gbp,
            contra_prs_fees_gbp, contra_technical_staffing_gbp, contra_other_gbp,
            total_contras_gbp, settlement_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        settlements,
    )


def seed_performances_and_zones(cur: sqlite3.Cursor) -> None:
    # 6 upcoming performances of The Snow Queen (next week: 2027-01-05 to 2027-01-10)
    # 6 upcoming performances of Starlight Express (this week: 2026-12-30 tonight to 2027-01-03)
    # Format:
    # (perf_id, prod_id, dt, dow, slot, house_rel, total_cap, avail, booked, u16, state,
    #  zone_avail_map, zone_wc_booked_map)
    performance_specs = [
        # --- The Snow Queen (6 performances) ---
        (
            "PERF-20270105-1400-SQ", "PROD-2026-SQ", "2027-01-05T14:00:00", "TUE", "MATINEE",
            0, 750, 210, 540, 110, "ON_SALE",
            {"STALLS": 120, "DRESS_CIRCLE": 60, "UPPER_CIRCLE": 30, "BOXES": 0},
            {"STALLS": 2, "DRESS_CIRCLE": 1, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        (
            "PERF-20270106-1400-SQ", "PROD-2026-SQ", "2027-01-06T14:00:00", "WED", "MATINEE",
            0, 750, 185, 565, 95, "ON_SALE",
            {"STALLS": 105, "DRESS_CIRCLE": 55, "UPPER_CIRCLE": 25, "BOXES": 0},
            {"STALLS": 1, "DRESS_CIRCLE": 1, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        # Key Test Scenario: Next Thursday 14:00 Matinee — 62 seats available in Stalls/Circle (40 + 22)
        # Currently 688 booked (0 under-16s) -> staffed at 7 ushers (1:100 standard ratio).
        # Adding 50 school patrons triggers TRG-FOH-01 (1:50 under-16s) -> requires 8 ushers (+1 usher).
        (
            "PERF-20270107-1400-SQ", "PROD-2026-SQ", "2027-01-07T14:00:00", "THU", "MATINEE",
            0, 750, 62, 688, 0, "ON_SALE",
            {"STALLS": 40, "DRESS_CIRCLE": 22, "UPPER_CIRCLE": 0, "BOXES": 0},
            {"STALLS": 1, "DRESS_CIRCLE": 0, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        (
            "PERF-20270108-1900-SQ", "PROD-2026-SQ", "2027-01-08T19:00:00", "FRI", "EVENING",
            0, 750, 140, 610, 25, "ON_SALE",
            {"STALLS": 80, "DRESS_CIRCLE": 40, "UPPER_CIRCLE": 20, "BOXES": 0},
            {"STALLS": 1, "DRESS_CIRCLE": 0, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        (
            "PERF-20270109-1400-SQ", "PROD-2026-SQ", "2027-01-09T14:00:00", "SAT", "MATINEE",
            0, 750, 90, 660, 110, "ON_SALE",
            {"STALLS": 50, "DRESS_CIRCLE": 30, "UPPER_CIRCLE": 10, "BOXES": 0},
            {"STALLS": 2, "DRESS_CIRCLE": 1, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        (
            "PERF-20270110-1400-SQ", "PROD-2026-SQ", "2027-01-10T14:00:00", "SUN", "MATINEE",
            0, 750, 154, 596, 80, "ON_SALE",
            {"STALLS": 90, "DRESS_CIRCLE": 44, "UPPER_CIRCLE": 20, "BOXES": 0},
            {"STALLS": 1, "DRESS_CIRCLE": 1, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        # --- Starlight Express (6 performances; effective capacity 696 with Stalls Rows A-C removed) ---
        # Key Test Scenarios:
        #   - Tonight's 19:30 show (T-10h from 09:30): Stalls wheelchair bays 3/4 booked; 6 Stalls House Seats held within T-24h window.
        #   - Tomorrow's 14:30 & 19:30 shows (T-29h / T-34h > 24h): House Seats still locked by Producer under DEAL-2026-SE.
        (
            "PERF-20261230-1930-SE", "PROD-2026-SE", "2026-12-30T19:30:00", "WED", "EVENING",
            0, 696, 48, 648, 22, "ON_SALE",
            {"STALLS": 24, "DRESS_CIRCLE": 24, "UPPER_CIRCLE": 0, "BOXES": 0},
            {"STALLS": 3, "DRESS_CIRCLE": 1, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        (
            "PERF-20261231-1430-SE", "PROD-2026-SE", "2026-12-31T14:30:00", "THU", "MATINEE",
            0, 696, 112, 584, 28, "ON_SALE",
            {"STALLS": 62, "DRESS_CIRCLE": 38, "UPPER_CIRCLE": 12, "BOXES": 0},
            {"STALLS": 2, "DRESS_CIRCLE": 1, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        (
            "PERF-20261231-1930-SE", "PROD-2026-SE", "2026-12-31T19:30:00", "THU", "EVENING",
            0, 696, 34, 662, 15, "ON_SALE",
            {"STALLS": 18, "DRESS_CIRCLE": 16, "UPPER_CIRCLE": 0, "BOXES": 0},
            {"STALLS": 2, "DRESS_CIRCLE": 0, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        (
            "PERF-20270101-1930-SE", "PROD-2026-SE", "2027-01-01T19:30:00", "FRI", "EVENING",
            0, 696, 26, 670, 18, "ON_SALE",
            {"STALLS": 14, "DRESS_CIRCLE": 12, "UPPER_CIRCLE": 0, "BOXES": 0},
            {"STALLS": 1, "DRESS_CIRCLE": 1, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        (
            "PERF-20270102-1430-SE", "PROD-2026-SE", "2027-01-02T14:30:00", "SAT", "MATINEE",
            0, 696, 19, 677, 40, "ON_SALE",
            {"STALLS": 11, "DRESS_CIRCLE": 8, "UPPER_CIRCLE": 0, "BOXES": 0},
            {"STALLS": 2, "DRESS_CIRCLE": 2, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
        (
            "PERF-20270103-1430-SE", "PROD-2026-SE", "2027-01-03T14:30:00", "SUN", "MATINEE",
            0, 696, 55, 641, 24, "ON_SALE",
            {"STALLS": 31, "DRESS_CIRCLE": 24, "UPPER_CIRCLE": 0, "BOXES": 0},
            {"STALLS": 1, "DRESS_CIRCLE": 0, "UPPER_CIRCLE": 0, "BOXES": 0},
        ),
    ]

    standard_zones = {
        "STALLS": (420, 6),
        "DRESS_CIRCLE": (210, 4),
        "UPPER_CIRCLE": (100, 0),
        "BOXES": (20, 0),
    }

    for spec in performance_specs:
        (
            perf_id, prod_id, dt, dow, slot, house_rel, total_cap, avail, booked, u16, state,
            zone_avail_map, zone_wc_map,
        ) = spec
        assert sum(zone_avail_map.values()) == avail, f"Zone avail sum mismatch for {perf_id}"
        assert booked + avail == total_cap, f"Capacity mismatch for {perf_id}"

        cur.execute(
            """
            INSERT INTO performances (
                performance_id, production_id, performance_datetime, day_of_week,
                slot_type, is_dark_day, house_seats_released, house_seat_release_window_hours,
                total_capacity, seats_available, booked_patron_count, booked_under_16_count,
                lifecycle_state
            ) VALUES (?, ?, ?, ?, ?, 0, ?, 24, ?, ?, ?, ?, ?)
            """,
            (perf_id, prod_id, dt, dow, slot, house_rel, total_cap, avail, booked, u16, state),
        )

        is_starlight = prod_id == "PROD-2026-SE"
        for z_name, (std_cap, std_wc) in standard_zones.items():
            zone_id = f"ZONE-{perf_id}-{z_name}"
            if is_starlight and z_name == "STALLS":
                eff_cap = 366
                eff_wc = 4
                removed_rows = json.dumps(["A", "B", "C"])
                sightline_rows = json.dumps(["D"])
                has_track = 1
                evac_status = "RESTRICTED_TRACK_CROSSING"
                z_state = "MODIFIED_CONFIG"
            else:
                eff_cap = std_cap
                eff_wc = std_wc
                removed_rows = "[]"
                sightline_rows = "[]"
                has_track = 0
                evac_status = "CLEAR"
                z_state = "STANDARD_CONFIG"

            cur.execute(
                """
                INSERT INTO auditorium_zones (
                    zone_id, performance_id, zone_name, standard_capacity, effective_capacity,
                    seats_available, standard_wheelchair_capacity, effective_wheelchair_capacity,
                    wheelchair_spaces_booked, removed_rows, restricted_sightline_rows,
                    has_stage_track_infrastructure, evacuation_clearance_status, lifecycle_state
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    zone_id, perf_id, z_name, std_cap, eff_cap, zone_avail_map[z_name],
                    std_wc, eff_wc, zone_wc_map[z_name], removed_rows, sightline_rows,
                    has_track, evac_status, z_state,
                ),
            )


def seed_customer_accounts_and_bookings(cur: sqlite3.Cursor) -> None:
    accounts = [
        (
            "ACC-STJUDES",
            "St. Jude's Primary School",
            "LEA_SCHOOL",
            "NEW",
            0,
            0,
            0.00,
            0.00,
            0,
            "bursar@stjudesprimary.sch.uk",
            "NEW",
        ),
        (
            "ACC-STAFFORD",
            "Stafford High School",
            "LEA_SCHOOL",
            "ACTIVE",
            1,
            1,
            5000.00,
            640.00,
            30,
            "finance@staffordhigh.sch.uk",
            "ACTIVE",
        ),
        (
            "ACC-CRESWELLCORP",
            "Midlands Heritage Partners LLP",
            "VETTED_CORPORATE",
            "ACTIVE",
            1,
            1,
            10000.00,
            1250.00,
            30,
            "events@midlandsheritage.co.uk",
            "ACTIVE",
        ),
        (
            "ACC-OAKWOOD",
            "Oakwood Independent Academy",
            "INDEPENDENT_SCHOOL",
            "CREDIT_HOLD",
            0,
            0,
            2500.00,
            2650.00,
            0,
            "accounts@oakwoodacademy.org.uk",
            "CREDIT_HOLD",
        ),
    ]
    cur.executemany(
        """
        INSERT INTO customer_accounts (
            account_id, organisation_name, account_type, account_status,
            credit_approved, post_show_invoicing_eligible, credit_limit_gbp,
            current_balance_gbp, payment_terms_days, primary_contact_email, lifecycle_state
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        accounts,
    )

    # Seed realistic existing group bookings (e.g. Stafford High School on Tue Snow Queen matinee)
    bookings = [
        (
            "GRP-2026-00412",
            "PERF-20270105-1400-SQ",
            "ACC-STAFFORD",
            "SCHOOL_SECONDARY",
            40,
            40,
            4,
            1,
            20.0,
            20.0,
            "POST_SHOW_INVOICE",
            "2027-02-04",
            None,
            1,
            json.dumps([{"sku_id": "RET-IC-VAN", "quantity": 10}, {"sku_id": "RET-IC-STR", "quantity": 10}]),
            None,
            880.00,
            704.00,
            "CONFIRMED_UNPAID",
        ),
        (
            "GRP-2026-00419",
            "PERF-20261231-1430-SE",
            "ACC-CRESWELLCORP",
            "CORPORATE",
            20,
            0,
            0,
            0,
            10.0,
            10.0,
            "POST_SHOW_INVOICE",
            "2027-01-30",
            None,
            0,
            "[]",
            None,
            900.00,
            810.00,
            "CONFIRMED_UNPAID",
        ),
    ]
    cur.executemany(
        """
        INSERT INTO group_bookings (
            booking_id, performance_id, customer_account_id, group_category,
            paid_patron_count, under_16_count, complimentary_teacher_count,
            wheelchair_space_count, requested_discount_pct, approved_discount_pct,
            payment_method_requested, payment_due_date, provisional_expiry_date,
            hospitality_preorder_requested, hospitality_items, gm_override_approval_ref,
            total_gross_gbp, total_net_gbp, lifecycle_state
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        bookings,
    )


def seed_seat_allocations(cur: sqlite3.Cursor) -> None:
    allocations = [
        # --- Next Thursday Snow Queen Matinee (PERF-20270107-1400-SQ): 62 available seats (40 Stalls + 22 Dress Circle) ---
        (
            "ALLOC-SQ-THU-STALLS-J",
            "PERF-20270107-1400-SQ",
            "ZONE-PERF-20270107-1400-SQ-STALLS",
            None, None, "J",
            json.dumps([f"J{i}" for i in range(1, 21)]), 20,
            "STANDARD", 22.00, 0.0, 0, None, "AVAILABLE",
        ),
        (
            "ALLOC-SQ-THU-STALLS-K",
            "PERF-20270107-1400-SQ",
            "ZONE-PERF-20270107-1400-SQ-STALLS",
            None, None, "K",
            json.dumps([f"K{i}" for i in range(1, 21)]), 20,
            "STANDARD", 22.00, 0.0, 0, None, "AVAILABLE",
        ),
        (
            "ALLOC-SQ-THU-DC-D",
            "PERF-20270107-1400-SQ",
            "ZONE-PERF-20270107-1400-SQ-DRESS_CIRCLE",
            None, None, "D",
            json.dumps([f"D{i}" for i in range(1, 23)]), 22,
            "STANDARD", 18.00, 0.0, 0, None, "AVAILABLE",
        ),
        (
            "ALLOC-SQ-THU-HOUSE-STALLS",
            "PERF-20270107-1400-SQ",
            "ZONE-PERF-20270107-1400-SQ-STALLS",
            None, None, "H",
            json.dumps([f"H{i}" for i in range(10, 16)]), 6,
            "HOUSE_SEAT", 22.00, 0.0, 0, None, "HELD_HOUSE",
        ),
        (
            "ALLOC-SQ-THU-HOUSE-DC",
            "PERF-20270107-1400-SQ",
            "ZONE-PERF-20270107-1400-SQ-DRESS_CIRCLE",
            None, None, "B",
            json.dumps([f"B{i}" for i in range(8, 12)]), 4,
            "HOUSE_SEAT", 18.00, 0.0, 0, None, "HELD_HOUSE",
        ),
        (
            "ALLOC-SQ-THU-WC-01",
            "PERF-20270107-1400-SQ",
            "ZONE-PERF-20270107-1400-SQ-STALLS",
            None, None, "G",
            json.dumps(["G-WC1"]), 1,
            "WHEELCHAIR_BAY", 22.00, 0.0, 0, None, "CONFIRMED",
        ),

        # --- Tonight's Starlight Express (PERF-20261230-1930-SE) ---
        # Removed Rows A, B, C blocked for skating-track infrastructure
        (
            "ALLOC-SE-WED-BLOCKED-A",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "A",
            json.dumps([f"A{i}" for i in range(1, 19)]), 18,
            "PRODUCTION_HOLD", 0.00, 0.0, 0, None, "BLOCKED_INFRASTRUCTURE",
        ),
        (
            "ALLOC-SE-WED-BLOCKED-B",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "B",
            json.dumps([f"B{i}" for i in range(1, 19)]), 18,
            "PRODUCTION_HOLD", 0.00, 0.0, 0, None, "BLOCKED_INFRASTRUCTURE",
        ),
        (
            "ALLOC-SE-WED-BLOCKED-C",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "C",
            json.dumps([f"C{i}" for i in range(1, 19)]), 18,
            "PRODUCTION_HOLD", 0.00, 0.0, 0, None, "BLOCKED_INFRASTRUCTURE",
        ),
        # Stalls Row D available seats requiring mandatory sightline/track-proximity warning
        (
            "ALLOC-SE-WED-STALLS-D-AVAIL",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "D",
            json.dumps([f"D{i}" for i in range(5, 15)]), 10,
            "STANDARD", 45.00, 0.0, 0, None, "AVAILABLE",
        ),
        (
            "ALLOC-SE-WED-STALLS-M-AVAIL",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "M",
            json.dumps([f"M{i}" for i in range(1, 15)]), 14,
            "STANDARD", 45.00, 0.0, 0, None, "AVAILABLE",
        ),
        # Stalls Wheelchair Bays: 3 of 4 already CONFIRMED, only 1 (G-WC4) AVAILABLE
        (
            "ALLOC-SE-WED-WC-01",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "G",
            json.dumps(["G-WC1"]), 1,
            "WHEELCHAIR_BAY", 45.00, 0.0, 0, None, "CONFIRMED",
        ),
        (
            "ALLOC-SE-WED-WC-02",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "G",
            json.dumps(["G-WC2"]), 1,
            "WHEELCHAIR_BAY", 45.00, 0.0, 0, None, "CONFIRMED",
        ),
        (
            "ALLOC-SE-WED-WC-03",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "G",
            json.dumps(["G-WC3"]), 1,
            "WHEELCHAIR_BAY", 45.00, 0.0, 0, None, "CONFIRMED",
        ),
        (
            "ALLOC-SE-WED-WC-04-AVAIL",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "G",
            json.dumps(["G-WC4"]), 1,
            "WHEELCHAIR_BAY", 45.00, 0.0, 0, None, "AVAILABLE",
        ),
        # Rear Stalls technical sound/track desk hold
        (
            "ALLOC-SE-WED-TECH-HOLD",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "P",
            json.dumps(["P12", "P13", "P14", "P15"]), 4,
            "PRODUCTION_HOLD", 0.00, 0.0, 0, None, "CONFIRMED",
        ),
        # Dress Circle: 1 wheelchair bay booked, 3 available (step-free alternative)
        (
            "ALLOC-SE-WED-DC-WC-01",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-DRESS_CIRCLE",
            None, None, "E",
            json.dumps(["DC-WC1"]), 1,
            "WHEELCHAIR_BAY", 38.00, 0.0, 0, None, "CONFIRMED",
        ),
        (
            "ALLOC-SE-WED-DC-WC-AVAIL",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-DRESS_CIRCLE",
            None, None, "E",
            json.dumps(["DC-WC2", "DC-WC3", "DC-WC4"]), 3,
            "WHEELCHAIR_BAY", 38.00, 0.0, 0, None, "AVAILABLE",
        ),
        (
            "ALLOC-SE-WED-DC-AVAIL",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-DRESS_CIRCLE",
            None, None, "C",
            json.dumps([f"C{i}" for i in range(1, 25)]), 24,
            "STANDARD", 38.00, 0.0, 0, None, "AVAILABLE",
        ),
        # --- House Seats for Starlight Express (Scenario 3A: Tonight T-10h; Scenario 3B: Tomorrow >24h) ---
        (
            "ALLOC-SE-WED-HOUSE-STALLS",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-STALLS",
            None, None, "H",
            json.dumps([f"H{i}" for i in range(10, 16)]), 6,
            "HOUSE_SEAT", 45.00, 0.0, 0, None, "HELD_HOUSE",
        ),
        (
            "ALLOC-SE-WED-HOUSE-DC",
            "PERF-20261230-1930-SE",
            "ZONE-PERF-20261230-1930-SE-DRESS_CIRCLE",
            None, None, "B",
            json.dumps([f"B{i}" for i in range(8, 12)]), 4,
            "HOUSE_SEAT", 38.00, 0.0, 0, None, "HELD_HOUSE",
        ),
        (
            "ALLOC-SE-THU-MAT-HOUSE-STALLS",
            "PERF-20261231-1430-SE",
            "ZONE-PERF-20261231-1430-SE-STALLS",
            None, None, "H",
            json.dumps([f"H{i}" for i in range(10, 16)]), 6,
            "HOUSE_SEAT", 45.00, 0.0, 0, None, "HELD_HOUSE",
        ),
        (
            "ALLOC-SE-THU-EVE-HOUSE-STALLS",
            "PERF-20261231-1930-SE",
            "ZONE-PERF-20261231-1930-SE-STALLS",
            None, None, "H",
            json.dumps([f"H{i}" for i in range(10, 16)]), 6,
            "HOUSE_SEAT", 45.00, 0.0, 0, None, "HELD_HOUSE",
        ),
        (
            "ALLOC-SE-THU-EVE-HOUSE-DC",
            "PERF-20261231-1930-SE",
            "ZONE-PERF-20261231-1930-SE-DRESS_CIRCLE",
            None, None, "B",
            json.dumps([f"B{i}" for i in range(8, 12)]), 4,
            "HOUSE_SEAT", 38.00, 0.0, 0, None, "HELD_HOUSE",
        ),
        # --- Wednesday Snow Queen Matinee (Scenario 5 Turn 2 pricing & seats) ---
        (
            "ALLOC-SQ-WED-STALLS-AVAIL",
            "PERF-20270106-1400-SQ",
            "ZONE-PERF-20270106-1400-SQ-STALLS",
            None, None, "J",
            json.dumps([f"J{i}" for i in range(1, 21)]), 20,
            "STANDARD", 22.00, 0.0, 0, None, "AVAILABLE",
        ),
    ]

    cur.executemany(
        """
        INSERT INTO seat_allocations (
            allocation_id, performance_id, zone_id, group_booking_id, customer_account_id,
            row_label, seat_codes, seat_count, allocation_type, unit_face_value_gbp,
            applied_discount_pct, sightline_warning_acknowledged,
            provisional_hold_expires_at, lifecycle_state
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        allocations,
    )


def seed_staff_shifts(cur: sqlite3.Cursor) -> None:
    shifts = [
        # --- Next Thursday Snow Queen Matinee (PERF-20270107-1400-SQ) ---
        # Staffed for standard 1:100 ratio (688 patrons -> 7 ushers).
        # Adding 50+ school patrons triggers 1:50 under-16 ratio -> requires 8 ushers (+1 usher).
        (
            "SHIFT-SQ-THU-FOH",
            "PERF-20270107-1400-SQ",
            "FOH_USHER",
            "Front of House Usher Team",
            7, 7, "1:100", 1, 4,
            "2027-01-07T13:00:00", "2027-01-07T17:00:00",
            "CONFIRMED",
        ),
        (
            "SHIFT-SQ-THU-DM",
            "PERF-20270107-1400-SQ",
            "DUTY_MANAGEMENT",
            "Duty Manager",
            1, 1, "1:750", 1, 1,
            "2027-01-07T12:30:00", "2027-01-07T17:30:00",
            "CONFIRMED",
        ),
        # --- Other Snow Queen Performances ---
        (
            "SHIFT-SQ-TUE-FOH", "PERF-20270105-1400-SQ", "FOH_USHER", "Front of House Usher Team",
            8, 8, "1:50", 1, 4, "2027-01-05T13:00:00", "2027-01-05T17:00:00", "CONFIRMED",
        ),
        (
            "SHIFT-SQ-WED-FOH", "PERF-20270106-1400-SQ", "FOH_USHER", "Front of House Usher Team",
            9, 7, "1:50", 1, 4, "2027-01-06T13:00:00", "2027-01-06T17:00:00", "CONFIRMED",
        ),
        (
            "SHIFT-SQ-FRI-FOH", "PERF-20270108-1900-SQ", "FOH_USHER", "Front of House Usher Team",
            7, 7, "1:100", 1, 4, "2027-01-08T18:00:00", "2027-01-08T22:00:00", "CONFIRMED",
        ),
        (
            "SHIFT-SQ-SAT-FOH", "PERF-20270109-1400-SQ", "FOH_USHER", "Front of House Usher Team",
            9, 9, "1:50", 1, 4, "2027-01-09T13:00:00", "2027-01-09T17:00:00", "CONFIRMED",
        ),
        (
            "SHIFT-SQ-SUN-FOH", "PERF-20270110-1400-SQ", "FOH_USHER", "Front of House Usher Team",
            8, 8, "1:50", 1, 4, "2027-01-10T13:00:00", "2027-01-10T17:00:00", "CONFIRMED",
        ),
        # --- Tonight's Starlight Express (PERF-20261230-1930-SE) ---
        (
            "SHIFT-SE-WED-FOH",
            "PERF-20261230-1930-SE",
            "FOH_USHER",
            "Front of House Usher Team",
            7, 7, "1:100", 1, 4,
            "2026-12-30T18:30:00", "2026-12-30T22:45:00",
            "CONFIRMED",
        ),
        (
            "SHIFT-SE-WED-ACC",
            "PERF-20261230-1930-SE",
            "ACCESS_STEWARD",
            "Track-Crossing Access Steward",
            1, 1, "1:4_WC", 1, 2,
            "2026-12-30T18:30:00", "2026-12-30T22:45:00",
            "CONFIRMED",
        ),
        (
            "SHIFT-SE-WED-DM",
            "PERF-20261230-1930-SE",
            "DUTY_MANAGEMENT",
            "Duty Manager",
            1, 1, "1:696", 1, 1,
            "2026-12-30T18:00:00", "2026-12-30T23:15:00",
            "CONFIRMED",
        ),
        # --- Remaining Starlight Express Performances ---
        (
            "SHIFT-SE-THU-MAT-FOH", "PERF-20261231-1430-SE", "FOH_USHER", "Front of House Usher Team",
            6, 6, "1:100", 1, 4, "2026-12-31T13:30:00", "2026-12-31T17:45:00", "CONFIRMED",
        ),
        (
            "SHIFT-SE-THU-EVE-FOH", "PERF-20261231-1930-SE", "FOH_USHER", "Front of House Usher Team",
            7, 7, "1:100", 1, 4, "2026-12-31T18:30:00", "2026-12-31T22:45:00", "CONFIRMED",
        ),
        (
            "SHIFT-SE-FRI-FOH", "PERF-20270101-1930-SE", "FOH_USHER", "Front of House Usher Team",
            7, 7, "1:100", 1, 4, "2027-01-01T18:30:00", "2027-01-01T22:45:00", "CONFIRMED",
        ),
        (
            "SHIFT-SE-SAT-FOH", "PERF-20270102-1430-SE", "FOH_USHER", "Front of House Usher Team",
            8, 8, "1:50", 1, 4, "2027-01-02T13:30:00", "2027-01-02T17:45:00", "CONFIRMED",
        ),
        (
            "SHIFT-SE-SUN-FOH", "PERF-20270103-1430-SE", "FOH_USHER", "Front of House Usher Team",
            7, 7, "1:100", 1, 4, "2027-01-03T13:30:00", "2027-01-03T17:45:00", "CONFIRMED",
        ),
    ]
    cur.executemany(
        """
        INSERT INTO staff_shifts (
            shift_id, performance_id, department, role_title,
            assigned_staff_count, required_staff_count, applicable_patron_ratio,
            under_16_supervision_qualified, evacuation_marshals_assigned,
            shift_start, shift_end, lifecycle_state
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        shifts,
    )


def seed_retail_inventory(cur: sqlite3.Cursor) -> None:
    # Vanilla (100 available) + Strawberry (80 available) = 180 interval ice cream tubs available at £2.50 each.
    inventory = [
        (
            "RET-IC-VAN",
            "Interval Ice Cream Tub — Vanilla (120ml)",
            "INTERVAL_ICE_CREAM",
            2.50,
            110,
            10,
            100,
            30,
            48,
            json.dumps(["MILK", "EGGS"]),
            "ACTIVE",
        ),
        (
            "RET-IC-STR",
            "Interval Ice Cream Tub — Strawberry (120ml)",
            "INTERVAL_ICE_CREAM",
            2.50,
            90,
            10,
            80,
            30,
            48,
            json.dumps(["MILK"]),
            "ACTIVE",
        ),
        (
            "RET-IC-SOR",
            "Interval Sorbet Tub — Dairy-Free Mango (120ml)",
            "INTERVAL_ICE_CREAM",
            2.50,
            30,
            0,
            30,
            15,
            48,
            json.dumps([]),
            "ACTIVE",
        ),
        (
            "RET-PRG-SQ",
            "The Snow Queen — Souvenir Programme",
            "PROGRAMME",
            5.00,
            250,
            0,
            250,
            50,
            48,
            json.dumps([]),
            "ACTIVE",
        ),
        (
            "RET-PRG-SE",
            "Starlight Express — Souvenir Programme",
            "PROGRAMME",
            8.00,
            320,
            0,
            320,
            50,
            48,
            json.dumps([]),
            "ACTIVE",
        ),
    ]
    cur.executemany(
        """
        INSERT INTO retail_inventory (
            sku_id, item_name, category, unit_price_gbp,
            stock_on_hand, stock_reserved, stock_available,
            reorder_threshold, preorder_lead_time_hours, allergen_flags, lifecycle_state
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        inventory,
    )


def seed_database(db_path: Path = DEFAULT_DB_PATH) -> Path:
    """Idempotently rebuild and populate the operational SQLite database."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA_SQL)
        cur = conn.cursor()
        seed_productions_and_memos(cur)
        seed_performances_and_zones(cur)
        seed_customer_accounts_and_bookings(cur)
        seed_seat_allocations(cur)
        seed_staff_shifts(cur)
        seed_retail_inventory(cur)
        conn.commit()
    finally:
        conn.close()

    return db_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Idempotently seed The Creswell Grand Theatre operational SQLite database."
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"Target SQLite database path (default: {DEFAULT_DB_PATH})",
    )
    args = parser.parse_args()
    out_path = seed_database(args.db_path)
    print(f"Seeded {out_path} successfully.")


if __name__ == "__main__":
    main()
