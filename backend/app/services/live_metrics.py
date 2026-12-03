"""
Per-shop telemetry & ROI metrics for Gemini Live voice sessions.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Optional

from app.config import settings
from app.database.db import get_db_connection


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def estimate_turn_cost_usd(
    input_tokens: int = 0,
    output_tokens: int = 0,
    has_transaction: bool = False,
    cost_per_txn_usd: Optional[float] = None,
) -> float:
    """
    Estimate USD cost for a turn. Uses token counts when provided by Gemini Live
    usage_metadata, otherwise uses the configurable per-transaction assumption.
    """
    if input_tokens > 0 or output_tokens > 0:
        # Approximate native audio / live pricing assumption (configurable baseline)
        return round((input_tokens * 0.000003) + (output_tokens * 0.000012), 6)
    base = settings.LIVE_COST_PER_TXN_USD if cost_per_txn_usd is None else cost_per_txn_usd
    return round(base if has_transaction else base * 0.25, 6)


def _infer_voice_intent(tool_calls: list[dict[str, Any]]) -> str:
    """Map Gemini Live tool calls to standard VyaparVaani intent labels for Conversation Log."""
    names = [tc.get("name") for tc in (tool_calls or []) if tc.get("name")]
    if not names:
        return "live_voice"
    last = names[-1]
    if last == "confirm_transaction":
        res = (tool_calls[-1].get("result") or {}).get("executed_result") or {}
        if res.get("entry_type") == "payment":
            return "record_payment"
        return "add_udhar"
    mapping = {
        "propose_udhar": "add_udhar",
        "propose_payment": "record_payment",
        "settle_balance": "record_payment",
        "find_customer": "check_balance",
        "list_dues": "list_dues",
        "list_customers": "list_dues",
        "get_today_summary": "show_business_summary",
        "send_reminder": "send_reminder",
        "prepare_all_reminders": "collect_all",
        "undo_last": "undo_last",
        "get_shop_settings": "shop_settings",
        "update_shop_settings": "shop_settings",
    }
    return mapping.get(last, "live_voice")


def record_live_turn(
    session_id: str,
    turn_id: str,
    language: str,
    user_transcript: str,
    agent_transcript: str,
    tool_calls: list[dict[str, Any]],
    outcome: str,
    human_involved: bool = False,
    human_reason: Optional[str] = None,
    latency_ms: Optional[float] = None,
    duration_ms: Optional[float] = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> str:
    row_id = f"lmet_{uuid.uuid4().hex[:10]}"
    has_tx = outcome in ("completed", "executed", "pending_approval", "undone")
    cost_usd = estimate_turn_cost_usd(input_tokens, output_tokens, has_transaction=has_tx)
    now = _now_str()

    conn = get_db_connection()
    try:
        conn.execute(
            "INSERT INTO live_metrics "
            "(id, session_id, turn_id, language, user_transcript, agent_transcript, tool_calls_json, "
            "outcome, human_involved, human_reason, latency_ms, duration_ms, input_tokens, output_tokens, estimated_cost_usd, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                row_id,
                session_id,
                turn_id,
                language or "auto",
                (user_transcript or "")[:500],
                (agent_transcript or "")[:500],
                json.dumps(tool_calls or []),
                outcome,
                1 if human_involved else 0,
                human_reason,
                round(float(latency_ms), 1) if latency_ms is not None else None,
                round(float(duration_ms), 1) if duration_ms is not None else None,
                int(input_tokens or 0),
                int(output_tokens or 0),
                cost_usd,
                now,
            ),
        )

        # Also log into voice_interactions so Conversation Log and Dashboard reflect Live turns
        if (user_transcript or "").strip() or (agent_transcript or "").strip():
            intent = _infer_voice_intent(tool_calls)
            exec_status = (
                "executed"
                if outcome in ("completed", "executed", "undone")
                else ("pending_confirmation" if outcome == "pending_approval" else "info")
            )
            extracted = {
                "source": "gemini_live",
                "latency_ms": round(float(latency_ms), 1) if latency_ms is not None else None,
                "tools": [tc.get("name") for tc in (tool_calls or []) if tc.get("name")],
            }
            conn.execute(
                "INSERT INTO voice_interactions "
                "(id, transcript, detected_intent, language, extracted_data, confirmation_required, confirmation_prompt, spoken_response, execution_status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"vliv_{uuid.uuid4().hex[:10]}",
                    (user_transcript or "(Live audio)")[:500],
                    intent,
                    language or "en-IN",
                    json.dumps(extracted),
                    0,
                    "",
                    (agent_transcript or "")[:500],
                    exec_status,
                    now,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return row_id


def get_shop_live_metrics(
    cost_per_txn_usd: Optional[float] = None,
    usd_to_inr: Optional[float] = None,
    manual_seconds_per_txn: float = 45.0,
) -> dict[str, Any]:
    """Compute latency, automation rate, language coverage, and cost/time-saved metrics for the active shop."""
    unit_cost_usd = float(settings.LIVE_COST_PER_TXN_USD if cost_per_txn_usd is None else cost_per_txn_usd)
    fx = float(settings.USD_TO_INR if usd_to_inr is None else usd_to_inr)

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        rows = cur.execute("SELECT * FROM live_metrics ORDER BY created_at DESC, rowid DESC").fetchall()
        pending_count = cur.execute("SELECT COUNT(*) FROM pending_approvals WHERE status = 'pending'").fetchone()[0]
    finally:
        conn.close()

    total_turns = len(rows)
    latencies = sorted([float(r["latency_ms"]) for r in rows if r["latency_ms"] is not None])
    durations = [float(r["duration_ms"]) for r in rows if r["duration_ms"] is not None]

    tx_outcomes = {"completed", "executed", "pending_approval", "undone"}
    tx_rows = [r for r in rows if r["outcome"] in tx_outcomes]
    completed_rows = [r for r in rows if r["outcome"] in ("completed", "executed", "undone")]
    auto_rows = [r for r in completed_rows if not r["human_involved"]]
    human_rows = [r for r in rows if r["human_involved"]]

    avg_latency = round(sum(latencies) / len(latencies), 1) if latencies else None
    p95_latency = round(latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))], 1) if latencies else None

    if completed_rows:
        automation_rate = round((len(auto_rows) / len(completed_rows)) * 100.0, 1)
    else:
        automation_rate = 100.0 if total_turns == 0 else 0.0

    languages: dict[str, int] = {}
    for r in rows:
        lang = r["language"] or "auto"
        languages[lang] = languages.get(lang, 0) + 1

    # Cost calculation: use logged token cost when present, scaled by configurable assumption if requested
    if cost_per_txn_usd is not None:
        total_cost_usd = round(len(tx_rows) * unit_cost_usd + (total_turns - len(tx_rows)) * (unit_cost_usd * 0.25), 4)
        est_cost_per_txn_usd = round(unit_cost_usd, 4)
    else:
        total_cost_usd = round(sum(float(r["estimated_cost_usd"] or 0.0) for r in rows), 4)
        est_cost_per_txn_usd = round((total_cost_usd / len(tx_rows)) if tx_rows else unit_cost_usd, 4)

    avg_duration_sec = round((sum(durations) / len(durations)) / 1000.0, 1) if durations else 6.0
    saved_per_txn_sec = max(0.0, manual_seconds_per_txn - avg_duration_sec)
    total_saved_sec = round(len(completed_rows) * saved_per_txn_sec, 1)

    recent_turns = []
    for r in rows[:12]:
        recent_turns.append({
            "id": r["id"],
            "session_id": r["session_id"],
            "turn_id": r["turn_id"],
            "language": r["language"],
            "user_transcript": r["user_transcript"],
            "agent_transcript": r["agent_transcript"],
            "tool_calls": json.loads(r["tool_calls_json"] or "[]"),
            "outcome": r["outcome"],
            "human_involved": bool(r["human_involved"]),
            "human_reason": r["human_reason"],
            "latency_ms": r["latency_ms"],
            "duration_ms": r["duration_ms"],
            "estimated_cost_usd": r["estimated_cost_usd"],
            "created_at": r["created_at"],
        })

    return {
        "total_turns": total_turns,
        "transactions_completed": len(completed_rows),
        "transactions_total": len(tx_rows),
        "pending_approvals": pending_count,
        "human_interventions": len(human_rows),
        "automation_rate_pct": automation_rate,
        "avg_latency_ms": avg_latency,
        "p95_latency_ms": p95_latency,
        "languages": languages,
        "estimated_cost_per_txn_usd": est_cost_per_txn_usd,
        "estimated_cost_per_txn_inr": round(est_cost_per_txn_usd * fx, 3),
        "total_estimated_cost_usd": total_cost_usd,
        "total_estimated_cost_inr": round(total_cost_usd * fx, 2),
        "avg_duration_sec": avg_duration_sec,
        "time_saved_sec_total": total_saved_sec,
        "time_saved_minutes": round(total_saved_sec / 60.0, 1),
        "assumptions": {
            "cost_per_txn_usd": unit_cost_usd,
            "usd_to_inr": fx,
            "manual_seconds_per_txn": manual_seconds_per_txn,
        },
        "recent_turns": recent_turns,
    }
