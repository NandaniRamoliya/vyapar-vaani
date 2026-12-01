"""
Gemini Live tool declarations and stateful transaction-safe executor.

Reuses existing VyaparVaani services (`khata`, `indic`, `BusinessService`, `profile`,
`platform`) so Live mode and Classic fallback mode share the exact same business logic
and SQLite-per-shop isolation.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from typing import Any, Optional
from urllib.parse import quote

from google.genai import types

from app.config import settings
from app.database import platform
from app.database.db import get_db_connection
from app.services import khata, profile
from app.services.business_logic import BusinessService
from app.services.indic import has_indic, name_candidates, phonetic_key, to_display_name
from app.services.khata import format_inr


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def build_live_tools() -> types.Tool:
    """Official google.genai Tool declarations for Vaani Live."""
    return types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name="find_customer",
                description=(
                    "Search shop customers by name (supports English, Hindi, Gujarati, and phonetic spellings). "
                    "Returns exact match + balance, or a list of candidates if multiple names match."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "query": {
                            "type": "STRING",
                            "description": "Customer name or partial spoken name (e.g. 'Rahul', 'રાહુલ', 'Priya').",
                        }
                    },
                    "required": ["query"],
                },
            ),
            types.FunctionDeclaration(
                name="propose_udhar",
                description=(
                    "Stage a new udhar (credit given) entry for spoken read-back BEFORE saving. "
                    "Call this again if the user corrects the amount or customer. Never writes directly to ledger."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "customer_name": {"type": "STRING", "description": "Full or spoken customer name."},
                        "amount": {"type": "NUMBER", "description": "Udhar amount in INR (must be positive)."},
                        "note": {"type": "STRING", "description": "Optional item/reason note."},
                        "confidence": {
                            "type": "NUMBER",
                            "description": "Speech clarity confidence from 0.0 to 1.0 (use < 0.6 if noisy/unclear).",
                        },
                        "force_create_new": {
                            "type": "BOOLEAN",
                            "description": "True only if user confirmed adding a brand-new customer.",
                        },
                    },
                    "required": ["customer_name", "amount"],
                },
            ),
            types.FunctionDeclaration(
                name="propose_payment",
                description=(
                    "Stage a payment received (jama) entry for spoken read-back BEFORE saving. "
                    "Call again if the user corrects the amount."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "customer_name": {"type": "STRING", "description": "Existing customer name."},
                        "amount": {"type": "NUMBER", "description": "Payment amount received in INR."},
                        "note": {"type": "STRING", "description": "Optional payment mode or note (e.g. UPI, cash)."},
                        "confidence": {
                            "type": "NUMBER",
                            "description": "Speech clarity confidence from 0.0 to 1.0 (use < 0.6 if noisy/unclear).",
                        },
                    },
                    "required": ["customer_name", "amount"],
                },
            ),
            types.FunctionDeclaration(
                name="confirm_transaction",
                description=(
                    "Commit the currently staged pending udhar/payment/settle proposal after the user confirms "
                    "the read-back. Set approve_flagged=true only if the owner explicitly approves a flagged entry."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "proposal_id": {"type": "STRING", "description": "Optional proposal_id from propose_*."},
                        "approve_flagged": {
                            "type": "BOOLEAN",
                            "description": "Set true only when the shop owner explicitly confirms a flagged/large/duplicate entry.",
                        },
                    },
                },
            ),
            types.FunctionDeclaration(
                name="undo_last",
                description="Undo the most recent khata entry created in this session (if not voice-signed).",
                parameters={"type": "OBJECT", "properties": {}},
            ),
            types.FunctionDeclaration(
                name="list_dues",
                description="List customers who currently owe udhar money, highest dues first, plus total outstanding.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "limit": {"type": "INTEGER", "description": "Max customers to return (default 5)."},
                    },
                },
            ),
            types.FunctionDeclaration(
                name="send_reminder",
                description="Prepare a polite WhatsApp payment reminder link with exact balance and khata URL for a customer.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "customer_name": {"type": "STRING", "description": "Customer to remind."},
                        "language": {"type": "STRING", "description": "Preferred message language: en-IN, hi-IN, or gu-IN."},
                    },
                    "required": ["customer_name"],
                },
            ),
            types.FunctionDeclaration(
                name="settle_balance",
                description=(
                    "Stage a full balance settlement payment for a customer (e.g. 'pura hisaab clear kar diya') "
                    "for spoken read-back before calling confirm_transaction."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "customer_name": {"type": "STRING", "description": "Customer whose full balance is settled."},
                        "confidence": {"type": "NUMBER", "description": "Speech clarity confidence 0.0-1.0."},
                    },
                    "required": ["customer_name"],
                },
            ),
        ]
    )


@dataclass
class LiveSessionState:
    """Per-WebSocket-session memory for safe staged transactions and undo."""

    shop_id: Optional[str] = None
    shop_name: str = "VyaparVaani"
    pending_tx: Optional[dict[str, Any]] = None
    last_committed: Optional[dict[str, Any]] = None
    turn_tool_calls: list[dict[str, Any]] = field(default_factory=list)


def match_customers(cursor, query: str, threshold: float = 0.80) -> list[dict[str, Any]]:
    """
    Fuzzy match regional customer names (English, Devanagari, Gujarati) and return
    ALL plausible matches sorted by score so ambiguous names can be disambiguated.
    """
    q = (query or "").strip()
    if not q:
        return []

    cursor.execute("SELECT id, name, phone, business_notes FROM customers ORDER BY created_at ASC")
    rows = [dict(r) for r in cursor.fetchall()]
    if not rows:
        return []

    q_latin = to_display_name(q) if has_indic(q) else q
    q_lower = q_latin.lower().strip()
    q_tokens = [c for tok in q.split() for c in (name_candidates(tok) or [tok])]
    q_keys = [phonetic_key(t) for t in q_tokens if len(phonetic_key(t)) >= 2]
    q_full_key = phonetic_key(q)

    exact_full: list[dict[str, Any]] = []
    scored: list[tuple[float, dict[str, Any]]] = []

    for r in rows:
        name = r["name"]
        name_lower = name.lower().strip()
        parts = name.split()
        first_key = phonetic_key(parts[0]) if parts else ""
        full_key = phonetic_key(name)

        if name_lower == q.lower() or name_lower == q_lower or (q_full_key and q_full_key == full_key and len(q_tokens) >= 2):
            exact_full.append({**r, "score": 1.0})
            continue

        best_score = 0.0
        # Substring match when query has multiple words or is a clear prefix
        if q_lower in name_lower and len(q_lower) >= 3:
            best_score = max(best_score, 0.92 if " " not in q_lower else 0.98)

        for qk in q_keys:
            if not qk:
                continue
            for target in (first_key, full_key):
                if not target:
                    continue
                if qk == target:
                    best_score = max(best_score, 0.95)
                elif qk[0] == target[0]:
                    sim = SequenceMatcher(None, qk, target).ratio()
                    if sim >= threshold:
                        best_score = max(best_score, sim * 0.9)

        if best_score >= threshold:
            scored.append((best_score, {**r, "score": round(best_score, 3)}))

    if exact_full:
        return exact_full

    scored.sort(key=lambda item: (-item[0], item[1]["name"]))
    return [item[1] for item in scored]


class LiveToolExecutor:
    """Executes Gemini Live tool calls against the active shop's SQLite DB."""

    def __init__(self, state: LiveSessionState):
        self.state = state

    def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        fn = getattr(self, f"_tool_{name}", None)
        if not fn:
            return {"status": "error", "error": f"Unknown tool: {name}", "human_involved": False}
        return fn(args or {})

    # ------------------------------------------------------------------ find_customer
    def _tool_find_customer(self, args: dict[str, Any]) -> dict[str, Any]:
        query = (args.get("query") or "").strip()
        if not query:
            return {"found": False, "ambiguous": False, "candidates": [], "message": "Empty query"}

        conn = get_db_connection()
        cur = conn.cursor()
        try:
            matches = match_customers(cur, query)
            if not matches:
                return {"found": False, "ambiguous": False, "candidates": [], "query": query}

            enriched = []
            for m in matches[:5]:
                bal = khata.get_balance(cur, m["id"])
                enriched.append({
                    "customer_id": m["id"],
                    "customer_name": m["name"],
                    "phone": m.get("phone") or "",
                    "balance": bal["balance"],
                    "balance_inr": f"₹{format_inr(bal['balance'])}",
                    "score": m.get("score", 1.0),
                })

            if len(enriched) > 1 and enriched[0]["score"] < 1.0:
                return {
                    "found": False,
                    "ambiguous": True,
                    "candidates": enriched,
                    "message": (
                        "Multiple customers match. Ask the shopkeeper which one: "
                        + ", ".join(f"{c['customer_name']} (₹{format_inr(c['balance'])})" for c in enriched)
                    ),
                }

            best = enriched[0]
            return {"found": True, "ambiguous": False, **best, "candidates": enriched}
        finally:
            conn.close()

    # ------------------------------------------------------------------ propose helpers
    def _check_guardrails(
        self,
        cur,
        customer_id: Optional[str],
        entry_type: str,
        amount: float,
    ) -> list[dict[str, Any]]:
        flags: list[dict[str, Any]] = []

        # 1. Duplicate entry in a short window
        if customer_id:
            cutoff = (datetime.now() - timedelta(seconds=settings.DUPLICATE_WINDOW_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
            cur.execute(
                "SELECT id, amount, created_at FROM ledger_entries "
                "WHERE customer_id = ? AND entry_type = ? AND ABS(amount - ?) < 0.01 AND created_at >= ? "
                "ORDER BY created_at DESC LIMIT 1",
                (customer_id, entry_type, float(amount), cutoff),
            )
            dup = cur.fetchone()
            if dup:
                flags.append({
                    "code": "duplicate_entry",
                    "reason": f"Same {entry_type} of ₹{format_inr(amount)} was already recorded at {dup['created_at']}.",
                })

        # 2. Unusually large amount (absolute threshold or >3x customer's historical max)
        if amount >= float(settings.LARGE_UDHAR_THRESHOLD):
            flags.append({
                "code": "unusually_large_amount",
                "reason": f"Amount ₹{format_inr(amount)} meets or exceeds the ₹{format_inr(settings.LARGE_UDHAR_THRESHOLD)} safety threshold.",
            })
        elif customer_id and entry_type == "credit":
            cur.execute(
                "SELECT COUNT(*) AS cnt, MAX(amount) AS max_amt FROM ledger_entries WHERE customer_id = ? AND entry_type = 'credit'",
                (customer_id,),
            )
            stats = cur.fetchone()
            if stats and stats["cnt"] >= 2 and stats["max_amt"] and amount > max(float(stats["max_amt"]) * 3.0, 2000.0):
                flags.append({
                    "code": "unusually_large_amount",
                    "reason": f"₹{format_inr(amount)} is more than 3× this customer's usual max credit (₹{format_inr(stats['max_amt'])}).",
                })

        return flags

    def _upsert_pending_approval(
        self,
        cur,
        action_type: str,
        customer_id: Optional[str],
        customer_name: str,
        amount: float,
        note: str,
        flags: list[dict[str, Any]],
        existing_approval_id: Optional[str] = None,
    ) -> dict[str, Any]:
        reason = "; ".join(f["reason"] for f in flags)
        now = _now_str()
        details_json = json.dumps({"flags": flags, "note": note})
        if existing_approval_id:
            cur.execute(
                "UPDATE pending_approvals SET action_type = ?, customer_id = ?, customer_name = ?, amount = ?, note = ?, reason = ?, details_json = ?, status = 'pending' WHERE id = ?",
                (action_type, customer_id, customer_name, float(amount), note, reason, details_json, existing_approval_id),
            )
            approval_id = existing_approval_id
        else:
            approval_id = f"apr_{uuid.uuid4().hex[:10]}"
            cur.execute(
                "INSERT INTO pending_approvals (id, action_type, customer_id, customer_name, amount, note, reason, details_json, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                (approval_id, action_type, customer_id, customer_name, float(amount), note, reason, details_json, now),
            )
        return {
            "id": approval_id,
            "action_type": action_type,
            "customer_id": customer_id,
            "customer_name": customer_name,
            "amount": float(amount),
            "note": note,
            "reason": reason,
            "flags": flags,
            "status": "pending",
            "created_at": now,
        }

    def _stage_ledger_proposal(
        self,
        action_type: str,  # 'udhar' | 'payment' | 'settle'
        customer_name: str,
        amount: Optional[float],
        note: str,
        confidence: float,
        force_create_new: bool = False,
    ) -> dict[str, Any]:
        # 1. Noise / low-confidence / invalid amount guard
        if confidence is not None and float(confidence) < 0.6:
            return {
                "status": "clarify",
                "human_involved": False,
                "reason": "low_confidence",
                "message": "Audio was noisy or unclear. Do NOT guess. Ask the shopkeeper to repeat the amount and customer clearly.",
            }

        if action_type != "settle" and (amount is None or float(amount) <= 0):
            return {
                "status": "clarify",
                "human_involved": False,
                "reason": "invalid_amount",
                "message": "Amount is missing or invalid. Ask the shopkeeper for the exact amount.",
            }

        if not (customer_name or "").strip():
            return {
                "status": "clarify",
                "human_involved": False,
                "reason": "missing_customer",
                "message": "Customer name is missing. Ask which customer this is for.",
            }

        conn = get_db_connection()
        cur = conn.cursor()
        try:
            matches = [] if force_create_new else match_customers(cur, customer_name)

            # Ambiguous customer guard
            if len(matches) > 1 and matches[0]["score"] < 1.0:
                return {
                    "status": "ambiguous_customer",
                    "human_involved": False,
                    "candidates": [
                        {
                            "customer_id": m["id"],
                            "customer_name": m["name"],
                            "balance": khata.get_balance(cur, m["id"])["balance"],
                        }
                        for m in matches[:4]
                    ],
                    "message": (
                        "Multiple customers match that name. Ask the shopkeeper to specify the full name: "
                        + ", ".join(m["name"] for m in matches[:4])
                    ),
                }

            if matches:
                cust = matches[0]
                cust_id = cust["id"]
                resolved_name = cust["name"]
                phone = cust.get("phone") or ""
                current_bal = khata.get_balance(cur, cust_id)["balance"]
                is_new = False
            else:
                if action_type in ("payment", "settle"):
                    return {
                        "status": "customer_not_found",
                        "human_involved": False,
                        "customer_name": customer_name,
                        "message": f"No customer named '{customer_name}' found. Ask the shopkeeper to check the name before recording a payment.",
                    }
                cust_id = None
                resolved_name = (to_display_name(customer_name.strip()) if has_indic(customer_name) else customer_name.strip().title())
                phone = ""
                current_bal = 0.0
                is_new = True

            if action_type == "settle":
                if current_bal <= 0:
                    return {
                        "status": "nothing_due",
                        "human_involved": False,
                        "customer_id": cust_id,
                        "customer_name": resolved_name,
                        "balance": current_bal,
                        "message": f"{resolved_name}'s khata has no pending balance (balance is ₹{format_inr(current_bal)}).",
                    }
                final_amount = float(current_bal)
                entry_type = "payment"
                intent = "record_payment"
            elif action_type == "payment":
                final_amount = float(amount)
                entry_type = "payment"
                intent = "record_payment"
            else:
                final_amount = float(amount)
                entry_type = "credit"
                intent = "add_udhar"

            new_bal = current_bal + (final_amount if entry_type == "credit" else -final_amount)
            flags = self._check_guardrails(cur, cust_id, entry_type, final_amount)

            prev_pending = self.state.pending_tx
            amended = bool(prev_pending)
            existing_apr_id = prev_pending.get("approval_id") if prev_pending else None

            approval_obj = None
            needs_approval = len(flags) > 0
            if needs_approval:
                approval_obj = self._upsert_pending_approval(
                    cur, action_type, cust_id, resolved_name, final_amount, note, flags, existing_apr_id
                )
                conn.commit()
            elif existing_apr_id:
                # Correction changed amount below threshold; retire old pending approval
                cur.execute(
                    "UPDATE pending_approvals SET status = 'rejected', resolved_at = ? WHERE id = ? AND status = 'pending'",
                    (_now_str(), existing_apr_id),
                )
                conn.commit()

            proposal_id = (prev_pending.get("proposal_id") if prev_pending else None) or f"prop_{uuid.uuid4().hex[:8]}"
            wants_sig = (entry_type == "credit") and profile.wants_signature(cur, final_amount)

            self.state.pending_tx = {
                "proposal_id": proposal_id,
                "action_type": action_type,
                "intent": intent,
                "entry_type": entry_type,
                "customer_id": cust_id,
                "customer_name": resolved_name,
                "phone": phone,
                "amount": final_amount,
                "note": note,
                "current_balance": current_bal,
                "new_balance": new_bal,
                "is_new_customer": is_new,
                "settle": action_type == "settle",
                "flags": flags,
                "needs_owner_approval": needs_approval,
                "approval_id": approval_obj["id"] if approval_obj else None,
                "approval": approval_obj,
                "wants_voice_signature": wants_sig,
            }

            return {
                "status": "needs_owner_approval" if needs_approval else "pending_confirmation",
                "amended": amended,
                "proposal_id": proposal_id,
                "action_type": action_type,
                "customer_name": resolved_name,
                "amount": final_amount,
                "amount_inr": f"₹{format_inr(final_amount)}",
                "current_balance": current_bal,
                "new_balance": new_bal,
                "new_balance_inr": f"₹{format_inr(new_bal)}",
                "is_new_customer": is_new,
                "flags": flags,
                "needs_owner_approval": needs_approval,
                "approval": approval_obj,
                "wants_voice_signature": wants_sig,
                "human_involved": needs_approval,
                "instruction": (
                    "Read back the customer name, amount, and new balance clearly, and ask the shopkeeper to confirm. "
                    + (
                        "WARN the shopkeeper about the flag(s) and explain it needs owner approval on screen or explicit confirmation."
                        if needs_approval
                        else "Wait for confirmation before calling confirm_transaction."
                    )
                ),
            }
        finally:
            conn.close()

    def _tool_propose_udhar(self, args: dict[str, Any]) -> dict[str, Any]:
        return self._stage_ledger_proposal(
            action_type="udhar",
            customer_name=str(args.get("customer_name") or ""),
            amount=args.get("amount"),
            note=str(args.get("note") or ""),
            confidence=float(args.get("confidence", 1.0)),
            force_create_new=bool(args.get("force_create_new", False)),
        )

    def _tool_propose_payment(self, args: dict[str, Any]) -> dict[str, Any]:
        return self._stage_ledger_proposal(
            action_type="payment",
            customer_name=str(args.get("customer_name") or ""),
            amount=args.get("amount"),
            note=str(args.get("note") or ""),
            confidence=float(args.get("confidence", 1.0)),
        )

    def _tool_settle_balance(self, args: dict[str, Any]) -> dict[str, Any]:
        return self._stage_ledger_proposal(
            action_type="settle",
            customer_name=str(args.get("customer_name") or ""),
            amount=None,
            note="Full balance settlement",
            confidence=float(args.get("confidence", 1.0)),
        )

    # ------------------------------------------------------------------ confirm_transaction
    def _tool_confirm_transaction(self, args: dict[str, Any]) -> dict[str, Any]:
        pending = self.state.pending_tx
        if not pending:
            return {
                "status": "no_pending_transaction",
                "human_involved": False,
                "message": "There is no pending transaction to confirm. Ask what the shopkeeper wants to record.",
            }

        approve_flagged = bool(args.get("approve_flagged", False))
        if pending.get("needs_owner_approval") and not approve_flagged:
            return {
                "status": "awaiting_owner_approval",
                "human_involved": True,
                "approval_id": pending.get("approval_id"),
                "approval": pending.get("approval"),
                "flags": pending.get("flags", []),
                "message": (
                    "This entry is flagged and HELD for owner approval. "
                    "Tell the shopkeeper clearly that it is pending owner approval on screen (or ask them to explicitly approve it)."
                ),
            }

        language = str(args.get("language") or "en-IN")
        result_data, spoken_response = BusinessService.execute_confirmed_action(
            pending["intent"],
            {
                "customer_name": pending["customer_name"],
                "amount": pending["amount"],
                "note": pending.get("note") or "Live voice entry",
            },
            language,
        )

        # If this was a flagged entry that the owner explicitly approved by voice, mark approval resolved
        if pending.get("approval_id"):
            conn = get_db_connection()
            try:
                conn.execute(
                    "UPDATE pending_approvals SET status = 'approved', resolved_at = ? WHERE id = ?",
                    (_now_str(), pending["approval_id"]),
                )
                conn.commit()
            finally:
                conn.close()

        entry = result_data.get("entry") or {}
        self.state.last_committed = {
            "type": "ledger",
            "id": entry.get("id"),
            "customer_name": result_data.get("customer_name"),
            "amount": result_data.get("amount"),
            "entry_type": result_data.get("entry_type"),
        }
        was_flagged = bool(pending.get("needs_owner_approval"))
        self.state.pending_tx = None

        sig_req = result_data.get("signature_request")
        human_involved = was_flagged or bool(sig_req)
        return {
            "status": "executed",
            "human_involved": human_involved,
            "human_reason": (
                "owner_approved_flagged" if was_flagged else ("customer_voice_signature" if sig_req else None)
            ),
            "executed_result": result_data,
            "spoken_response": spoken_response,
            "signature_request": sig_req,
            "instruction": (
                "Confirm the saved entry briefly. "
                + (
                    f"Then ask the customer {sig_req['first_name']} to record their voice confirmation phrase: '{sig_req['phrase']}'."
                    if sig_req
                    else ""
                )
            ),
        }

    # ------------------------------------------------------------------ undo_last
    def _tool_undo_last(self, _args: dict[str, Any]) -> dict[str, Any]:
        # Cancel an unconfirmed pending proposal first if one is open
        if self.state.pending_tx:
            cancelled = self.state.pending_tx
            if cancelled.get("approval_id"):
                conn = get_db_connection()
                try:
                    conn.execute(
                        "UPDATE pending_approvals SET status = 'rejected', resolved_at = ? WHERE id = ? AND status = 'pending'",
                        (_now_str(), cancelled["approval_id"]),
                    )
                    conn.commit()
                finally:
                    conn.close()
            self.state.pending_tx = None
            return {
                "status": "cancelled_pending",
                "human_involved": False,
                "customer_name": cancelled["customer_name"],
                "amount": cancelled["amount"],
                "message": "Cancelled the pending unconfirmed entry. Nothing was saved.",
            }

        target = self.state.last_committed
        if not target:
            # Fallback: find most recent voice ledger entry from the last 10 minutes
            conn = get_db_connection()
            try:
                cutoff = (datetime.now() - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
                row = conn.execute(
                    "SELECT id, customer_name, amount, entry_type FROM ledger_entries "
                    "WHERE source = 'voice' AND created_at >= ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                    (cutoff,),
                ).fetchone()
                if row:
                    target = {"type": "ledger", "id": row["id"], "customer_name": row["customer_name"], "amount": row["amount"]}
            finally:
                conn.close()

        if not target or not target.get("id"):
            return {"status": "nothing_to_undo", "human_involved": False, "message": "Nothing recent to undo."}

        try:
            res, spoken = BusinessService.execute_confirmed_action(
                "undo_last",
                {"target_type": target["type"], "target_id": target["id"]},
                "en-IN",
            )
            self.state.last_committed = None
            return {
                "status": "undone",
                "human_involved": False,
                "undone": res,
                "customer_name": target.get("customer_name"),
                "amount": target.get("amount"),
                "spoken_response": spoken,
            }
        except ValueError as e:
            return {"status": "blocked", "human_involved": True, "error": str(e)}

    # ------------------------------------------------------------------ list_dues
    def _tool_list_dues(self, args: dict[str, Any]) -> dict[str, Any]:
        limit = max(1, min(int(args.get("limit") or 5), 10))
        conn = get_db_connection()
        try:
            summary = khata.list_accounts(conn.cursor())
            due = [a for a in summary["accounts"] if a["balance"] > 0][:limit]
            return {
                "status": "ok",
                "human_involved": False,
                "total_outstanding": summary["total_outstanding"],
                "total_outstanding_inr": f"₹{format_inr(summary['total_outstanding'])}",
                "customers_with_dues": summary["customers_with_dues"],
                "top_dues": [
                    {
                        "customer_id": a["customer_id"],
                        "customer_name": a["customer_name"],
                        "balance": a["balance"],
                        "balance_inr": f"₹{format_inr(a['balance'])}",
                        "days_since_payment": a["days_since_payment"],
                    }
                    for a in due
                ],
            }
        finally:
            conn.close()

    # ------------------------------------------------------------------ send_reminder
    def _tool_send_reminder(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("customer_name") or "").strip()
        lang = str(args.get("language") or "en-IN")
        if not query:
            return {"status": "clarify", "human_involved": False, "message": "Ask which customer should receive the reminder."}

        conn = get_db_connection()
        cur = conn.cursor()
        try:
            matches = match_customers(cur, query)
            if not matches:
                return {"status": "customer_not_found", "human_involved": False, "query": query}
            if len(matches) > 1 and matches[0]["score"] < 1.0:
                return {
                    "status": "ambiguous_customer",
                    "human_involved": False,
                    "candidates": [{"customer_id": m["id"], "customer_name": m["name"]} for m in matches[:4]],
                }
            cust = matches[0]
            bal = khata.get_balance(cur, cust["id"])["balance"]
            if bal <= 0:
                return {
                    "status": "nothing_due",
                    "human_involved": False,
                    "customer_name": cust["name"],
                    "balance": bal,
                }

            phone = cust.get("phone") or ""
            digits = "".join(ch for ch in phone if ch.isdigit())
            if len(digits) == 10:
                digits = f"91{digits}"
            if digits == "919800000000":
                digits = ""

            token = platform.share_link_token(self.state.shop_id, cust["id"]) if self.state.shop_id else None
            amt_str = f"₹{format_inr(bal)}"
            if "gu" in lang:
                msg = f"નમસ્તે {cust['name'].split()[0]} જી 🙏\n{self.state.shop_name} તરફથી યાદ અપાવીએ છીએ: તમારા ખાતામાં {amt_str} બાકી છે."
            elif "hi" in lang:
                msg = f"नमस्ते {cust['name'].split()[0]} जी 🙏\n{self.state.shop_name} की ओर से याद दिला रहे हैं: आपके खाते में {amt_str} बाकी है।"
            else:
                msg = f"Namaste {cust['name'].split()[0]} ji 🙏\nGentle reminder from {self.state.shop_name}: your pending khata balance is {amt_str}."

            wa_url = f"https://wa.me/{digits}?text={quote(msg)}" if len(digits) >= 11 else f"https://wa.me/?text={quote(msg)}"
            return {
                "status": "ready",
                "human_involved": True,  # WhatsApp send requires 1 tap from the shopkeeper
                "human_reason": "whatsapp_one_tap",
                "customer_id": cust["id"],
                "customer_name": cust["name"],
                "phone": phone,
                "balance": bal,
                "balance_inr": amt_str,
                "share_token": token,
                "whatsapp_url": wa_url,
                "message_preview": msg,
            }
        finally:
            conn.close()


def resolve_pending_approval(approval_id: str, approved: bool, language: str = "en-IN") -> dict[str, Any]:
    """Shop owner approves or rejects a flagged transaction from the UI."""
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        row = cur.execute("SELECT * FROM pending_approvals WHERE id = ?", (approval_id,)).fetchone()
        if not row:
            raise LookupError("Pending approval not found")
        if row["status"] != "pending":
            raise ValueError(f"Approval is already {row['status']}")

        now = _now_str()
        if not approved:
            cur.execute(
                "UPDATE pending_approvals SET status = 'rejected', resolved_at = ? WHERE id = ?",
                (now, approval_id),
            )
            conn.commit()
            return {"id": approval_id, "status": "rejected", "resolved_at": now}

        intent = "add_udhar" if row["action_type"] == "udhar" else "record_payment"
        executed, spoken = BusinessService.execute_confirmed_action(
            intent,
            {"customer_name": row["customer_name"], "amount": float(row["amount"]), "note": row["note"] or "Owner approved"},
            language,
        )
        cur.execute(
            "UPDATE pending_approvals SET status = 'approved', resolved_at = ? WHERE id = ?",
            (now, approval_id),
        )
        conn.commit()
        return {
            "id": approval_id,
            "status": "approved",
            "resolved_at": now,
            "executed_result": executed,
            "spoken_response": spoken,
        }
    finally:
        conn.close()
