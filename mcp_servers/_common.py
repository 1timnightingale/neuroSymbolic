"""Shared utilities for The Creswell Grand Theatre MCP servers."""

from __future__ import annotations

import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

try:
    from mcp.server.fastmcp import FastMCP  # mcp v1.x
except ModuleNotFoundError:
    from mcp.server.mcpserver import MCPServer as FastMCP  # mcp v2.x

ROOT_DIR = Path(__file__).resolve().parent.parent


def get_corpus_dir() -> Path:
    return Path(os.environ.get("THEATRE_CORPUS_DIR", str(ROOT_DIR / "corpus")))


def get_db_path() -> Path:
    return Path(os.environ.get("THEATRE_DB_PATH", str(ROOT_DIR / "data" / "theatre_ops.db")))


def get_db_connection(readonly: bool = False) -> sqlite3.Connection:
    db_path = get_db_path()
    if not db_path.exists():
        raise FileNotFoundError(
            f"Operational SQLite database not found at {db_path}. Run 'python data/seed_db.py' first."
        )
    if readonly:
        uri = f"file:{db_path}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
    else:
        conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def extract_frontmatter(markdown_text: str) -> dict[str, Any]:
    match = re.match(r"\A---\s*\n(.*?)\n---", markdown_text, flags=re.DOTALL)
    if not match:
        return {}
    data = yaml.safe_load(match.group(1))
    return data if isinstance(data, dict) else {}


def extract_yaml_payload(markdown_text: str) -> dict[str, Any]:
    blocks = re.findall(r"```yaml\s*\n(.*?)\n```", markdown_text, flags=re.DOTALL)
    for block in reversed(blocks):
        parsed = yaml.safe_load(block)
        if isinstance(parsed, dict):
            return parsed
    return {}


def build_escalation_packet(
    *,
    halt_reason_code: str,
    target_role: str,
    summary: str,
    blocking_question: str,
    permitted_resolutions: list[str],
    severity: str = "HIGH",
    secondary_notify_roles: list[str] | None = None,
    conflicting_rules: list[dict[str, Any]] | None = None,
    affected_entities: list[dict[str, Any]] | None = None,
    mounted_context_uris: list[str] | None = None,
    evaluated_constraints: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    packet_id = f"ESC-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    return {
        "packet_id": packet_id,
        "timestamp_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "escalation_status": "HALTED_PENDING_HUMAN_DECISION",
        "halt_reason_code": halt_reason_code,
        "target_role": target_role,
        "secondary_notify_roles": secondary_notify_roles or [],
        "severity": severity,
        "summary": summary,
        "conflicting_rules": conflicting_rules or [],
        "affected_entities": affected_entities or [],
        "mounted_context_uris": mounted_context_uris or [],
        "evaluated_constraints": evaluated_constraints or {},
        "blocking_question": blocking_question,
        "permitted_resolutions": permitted_resolutions,
        "mutations_executed": False,
    }
