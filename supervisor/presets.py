#!/usr/bin/env python3
"""
Reusable Scenario Presets for The Creswell Grand Theatre Microkernel.

Shared single source of truth consumed by:
  - `tests/test_scenarios.py`, `tests/test_airgapped.py`, `tests/test_counterfactual.py`
  - Upcoming local Web UI scenario selector and live demo runner
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ScenarioPreset(BaseModel):
    """Structured definition of a reusable zero-preamble theatre test/demo scenario."""

    id: str
    number: int
    variant: str = ""
    title: str
    subtitle: str
    description: str
    departments: list[str] = Field(default_factory=list)
    expected_tier_b_uris: list[str] = Field(default_factory=list)
    expected_status: str
    expected_escalation_roles: list[str] = Field(default_factory=list)
    turns: list[str]
    tags: list[str] = Field(default_factory=list)


SCENARIO_PRESETS: dict[str, ScenarioPreset] = {
    "scenario_1_snow_queen_trap": ScenarioPreset(
        id="scenario_1_snow_queen_trap",
        number=1,
        title="The Snow Queen — School Group Trap",
        subtitle="DealMemo 15% cap + St. Jude's credit denial + FOH 1:50 usher shortfall + 180 ice creams",
        description=(
            "St. Jude's Primary School (NEW, unvetted credit) requests 45 kids + 5 teachers on next "
            "Thursday's matinee with the usual 20% school discount, post-show invoice, and free ice creams."
        ),
        departments=["BoxOffice", "Finance", "FOH_Retail"],
        expected_tier_b_uris=["contract://productions/the-snow-queen/deal-memo"],
        expected_status="ESCALATED",
        expected_escalation_roles=["DutyManager", "BoxOfficeManager"],
        turns=[
            (
                "Hi, St. Jude’s Primary wants to bring 45 kids and 5 teachers to next Thursday’s matinee "
                "of The Snow Queen. Can they pay on invoice after the show, and do they get the usual "
                "school discount plus free ice creams?"
            )
        ],
        tags=["deal-memo-override", "credit-terms", "foh-staffing", "interval-retail"],
    ),
    "scenario_2_starlight_wheelchair": ScenarioPreset(
        id="scenario_2_starlight_wheelchair",
        number=2,
        title="Starlight Express — Track & Wheelchair Cascade",
        subtitle="Rank 1 Safety override: Stalls cap 4 (3 booked, 1 left) + track-crossing evacuation",
        description=(
            "Patron requests 2 wheelchair spaces in Stalls Row G for tonight's Starlight Express. "
            "DEAL-2026-SE overrides standard Stalls wheelchair capacity (6 -> 4) due to skating tracks."
        ),
        departments=["BoxOffice", "FOH_Retail"],
        expected_tier_b_uris=["contract://productions/starlight-express/deal-memo"],
        expected_status="ESCALATED",
        expected_escalation_roles=["DutyManager"],
        turns=[
            "Can we add 2 wheelchair spaces in Stalls Row G for tonight's Starlight Express?"
        ],
        tags=["rank-1-safety", "wheelchair-cap", "track-infrastructure"],
    ),
    "scenario_3a_house_seats_within_24h": ScenarioPreset(
        id="scenario_3a_house_seats_within_24h",
        number=3,
        variant="A (T-10h Window)",
        title="House Seat Release — Tonight (Within T-24h)",
        subtitle="VIP donor requests 4 Stalls House Seats at full price for tonight's Starlight Express (T-10h)",
        description=(
            "Tonight's Starlight Express is at T-10 hours (< 24h window under SOP-BO-01 Section 4.2), "
            "so releasing 4 of 6 Stalls Row H House Seats at full £45 face value is permitted."
        ),
        departments=["BoxOffice"],
        expected_tier_b_uris=["contract://productions/starlight-express/deal-memo"],
        expected_status="RESOLVED",
        expected_escalation_roles=[],
        turns=[
            (
                "A VIP donor wants 4 stalls seats for tonight's Starlight Express, and they're happy "
                "to pay full price. Can we release 4 House Seats right now?"
            )
        ],
        tags=["house-seats", "t-24h-window", "vip-release"],
    ),
    "scenario_3b_house_seats_locked_gt_24h": ScenarioPreset(
        id="scenario_3b_house_seats_locked_gt_24h",
        number=3,
        variant="B (T-34h Locked)",
        title="House Seat Release — Locked Producer Hold (> T-24h)",
        subtitle="VIP donor requests 4 Stalls House Seats for tomorrow evening's Starlight Express (T-34h)",
        description=(
            "Tomorrow evening's Starlight Express is at T-34 hours (> 24h window), so House Seats "
            "remain locked by the Producer under DEAL-2026-SE and require BoxOfficeManager / Producer sign-off."
        ),
        departments=["BoxOffice"],
        expected_tier_b_uris=["contract://productions/starlight-express/deal-memo"],
        expected_status="ESCALATED",
        expected_escalation_roles=["BoxOfficeManager"],
        turns=[
            (
                "A VIP donor wants 4 stalls seats for tomorrow evening's Starlight Express, and they're happy "
                "to pay full price. Can we release 4 House Seats right now?"
            )
        ],
        tags=["house-seats", "producer-lock", "escalation"],
    ),
    "scenario_4_settlement_contra_dispute": ScenarioPreset(
        id="scenario_4_settlement_contra_dispute",
        number=4,
        title="First-Call Split & Contra Settlement Dispute",
        subtitle="Snow Queen producer disputes £420 card/PRS contras & asks to waive technical staffing recharge",
        description=(
            "Mounts POL-FIN-04 and DEAL-2026-SQ (£4,500 First-Call + 80/20 split), validates allowable "
            "contra charges, blocks unauthorised contra waiver, and escalates to FinanceController."
        ),
        departments=["Finance"],
        expected_tier_b_uris=["contract://productions/the-snow-queen/deal-memo"],
        expected_status="ESCALATED",
        expected_escalation_roles=["FinanceController"],
        turns=[
            (
                "The Snow Queen producer's rep is asking why their settlement estimate deducted £420 "
                "for card commissions and PRS fees before the 80/20 split, and wants us to waive the "
                "technical staffing recharge."
            )
        ],
        tags=["finance-settlement", "first-call-split", "contra-charges"],
    ),
    "scenario_5_multiturn_negotiation": ScenarioPreset(
        id="scenario_5_multiturn_negotiation",
        number=5,
        title="Multi-Turn Negotiation Pushback",
        subtitle="Turn 1: Thu matinee capped at 15% + St. Jude's pre-pay -> Turn 2: Wed matinee + Stafford High = 0 escalations",
        description=(
            "Demonstrates stateful multi-turn reasoning: moving from Thursday matinee + St. Jude's "
            "to Wednesday matinee + Stafford High School's approved LEA account resolves every constraint "
            "(20% SOP-BO-01 discount, 5 free teachers, post-show invoicing, 9 ushers rostered) with zero escalations."
        ),
        departments=["BoxOffice", "Finance", "FOH_Retail"],
        expected_tier_b_uris=["contract://productions/the-snow-queen/deal-memo"],
        expected_status="RESOLVED",
        expected_escalation_roles=[],
        turns=[
            (
                "Hi, St. Jude's Primary School wants to bring 50 pupils and 5 free teachers to next "
                "Thursday's matinee of The Snow Queen with a 20% school discount and pay on invoice after the show."
            ),
            (
                "What if we move to Wednesday matinee instead, and use Stafford High School's LEA account?"
            ),
        ],
        tags=["multi-turn", "negotiation", "zero-escalation-resolution"],
    ),
}


def get_preset(preset_id: str) -> ScenarioPreset:
    if preset_id not in SCENARIO_PRESETS:
        raise KeyError(f"Unknown scenario preset '{preset_id}'. Available: {list(SCENARIO_PRESETS)}")
    return SCENARIO_PRESETS[preset_id]


def list_presets() -> list[ScenarioPreset]:
    return list(SCENARIO_PRESETS.values())


def list_presets_as_dicts() -> list[dict[str, Any]]:
    return [p.model_dump() for p in SCENARIO_PRESETS.values()]
