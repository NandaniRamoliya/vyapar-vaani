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


def describe_balance(balance: float) -> dict[str, Any]:
    """Uniformly describe positive (due), zero (settled), or negative (advance/jama) balances."""
    bal = round(float(balance), 2)
    if bal > 0:
        return {
            "balance": bal,
            "balance_status": "due",
            "balance_inr": f"₹{format_inr(bal)}",
            "balance_label": f"₹{format_inr(bal)} due (baaki)",
            "advance_amount": 0.0,
        }
    if bal < 0:
        adv = abs(bal)
        return {
            "balance": bal,
            "balance_status": "advance",
            "balance_inr": f"₹{format_inr(adv)} advance",
            "balance_label": f"₹{format_inr(adv)} advance (jama)",
            "advance_amount": adv,
        }
    return {
        "balance": 0.0,
        "balance_status": "settled",
        "balance_inr": "₹0",
        "balance_label": "₹0 settled (khata saaf)",
        "advance_amount": 0.0,
    }


def explain_balance_transition(
    prev_balance: float,
    new_balance: float,
    entry_type: str,
    amount: float,
) -> dict[str, Any]:
    """Produce structured breakdown + plain explanation for any udhar/payment balance change."""
    prev_b = round(float(prev_balance), 2)
    new_b = round(float(new_balance), 2)
    amt = round(float(amount), 2)
    due_cleared = 0.0
    advance_credit = max(0.0, -new_b)

    if entry_type == "payment":
        if prev_b > 0 and new_b < 0:
            due_cleared = prev_b
            summary = (
                f"Previous due of ₹{format_inr(prev_b)} is completely finished/cleared, "
                f"and the remaining ₹{format_inr(-new_b)} is now advance (jama) with the shop."
            )
        elif prev_b > 0 and new_b == 0:
            due_cleared = prev_b
            summary = f"Full due of ₹{format_inr(prev_b)} is cleared (khata settled, ₹0)."
        elif prev_b > 0 and new_b > 0:
            due_cleared = amt
            summary = f"₹{format_inr(amt)} received; ₹{format_inr(new_b)} due still remains."
        else:
            summary = f"₹{format_inr(amt)} added as advance; total advance (jama) is ₹{format_inr(-new_b)}."
    else:  # credit (udhar)
        if prev_b < 0 and new_b <= 0:
            summary = f"Covered from existing advance; ₹{format_inr(-new_b)} advance (jama) still remains."
        elif prev_b < 0 and new_b > 0:
            summary = (
                f"Used ₹{format_inr(-prev_b)} existing advance (jama); "
                f"remaining ₹{format_inr(new_b)} is now due (baaki)."
            )
        else:
            summary = f"New balance due is ₹{format_inr(new_b)}."

    return {
        "due_cleared": due_cleared,
        "advance_credit": advance_credit,
        "transition_summary": summary,
        **describe_balance(new_b),
    }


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
                        "language": {
                            "type": "STRING",
                            "description": "Language the shopkeeper is speaking: 'hi-IN', 'gu-IN', or 'en-IN'.",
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
                description="List ONLY customers who currently owe udhar money (balance > 0), highest dues first. Use list_customers when asked for ALL customers.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "limit": {"type": "INTEGER", "description": "Max customers to return (default 10)."},
                    },
                },
            ),
            types.FunctionDeclaration(
                name="list_customers",
                description=(
                    "List ALL customers in the shop (including settled ₹0 and advance-jama customers), "
                    "or filter by 'all', 'due', 'settled', or 'advance'."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "filter": {
                            "type": "STRING",
                            "description": "One of 'all' (default), 'due', 'settled', 'advance'.",
                        },
                        "limit": {"type": "INTEGER", "description": "Max customers to return (default 50)."},
                    },
                },
            ),
            types.FunctionDeclaration(
                name="get_today_summary",
                description="Get today's business summary (hisaab): sales, orders, udhar given today, payments collected today, and total outstanding.",
                parameters={"type": "OBJECT", "properties": {}},
            ),
            types.FunctionDeclaration(
                name="send_reminder",
                description=(
                    "Prepare a polite 1-tap WhatsApp payment reminder card on screen for ONE customer. "
                    "Does NOT auto-send; the shopkeeper taps Send on screen."
                ),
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
                name="prepare_all_reminders",
                description=(
                    "Prepare 1-tap WhatsApp payment reminder cards on screen for ALL customers who owe money "
                    "(when user says 'remind everyone', 'sabko yaad dilao', 'badhane yaad apavo'). Does NOT auto-send."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "language": {"type": "STRING", "description": "Preferred message language: en-IN, hi-IN, or gu-IN."},
                    },
                },
            ),
            types.FunctionDeclaration(
                name="get_shop_settings",
                description=(
                    "Get the shop's current 'Getting paid' settings in VyaparVaani: UPI ID (used for customer 'Pay by UPI' links) "
                    "and customer voice-signature rule (always / above amount / never)."
                ),
                parameters={"type": "OBJECT", "properties": {}},
            ),
            types.FunctionDeclaration(
                name="update_shop_settings",
                description=(
                    "Save the shop's UPI ID (e.g. 'shopname@okaxis') and/or customer voice-proof settings "
                    "(signature_mode: 'always', 'above', or 'never'; signature_min: amount threshold in INR). "
                    "Convert spoken 'at' to '@' and 'dot' to '.' in UPI IDs."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "upi_id": {"type": "STRING", "description": "Shop UPI ID, e.g. 'nandani@okaxis'."},
                        "signature_mode": {"type": "STRING", "description": "When to ask customer voice proof: 'always', 'above', or 'never'."},
                        "signature_min": {"type": "NUMBER", "description": "Minimum udhar amount in INR when signature_mode is 'above'."},
                    },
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
    language: str = "en-IN"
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
                bal_info = describe_balance(bal["balance"])
                enriched.append({
                    "customer_id": m["id"],
                    "customer_name": m["name"],
                    "phone": m.get("phone") or "",
                    "balance": bal["balance"],
                    "balance_status": bal_info["balance_status"],
                    "balance_inr": bal_info["balance_inr"],
                    "balance_label": bal_info["balance_label"],
                    "advance_amount": bal_info["advance_amount"],
                    "last_payment_at": bal.get("last_payment_at"),
                    "score": m.get("score", 1.0),
                })

            if len(enriched) > 1 and enriched[0]["score"] < 1.0:
                return {
                    "found": False,
                    "ambiguous": True,
                    "candidates": enriched,
                    "message": (
                        "Multiple customers match. Ask the shopkeeper which one: "
                        + ", ".join(f"{c['customer_name']} ({c['balance_label']})" for c in enriched)
                    ),
                }

            best = enriched[0]
            best["recent_entries"] = khata.get_ledger(cur, best["customer_id"])[:3]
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

        # 2. Unusually large amount (strictly enforced on udhar/credit; payments only flagged at 4x threshold)
        large_limit = (
            float(settings.LARGE_UDHAR_THRESHOLD)
            if entry_type == "credit"
            else float(settings.LARGE_UDHAR_THRESHOLD) * 4.0
        )
        if amount >= large_limit:
            flags.append({
                "code": "unusually_large_amount",
                "reason": f"Amount ₹{format_inr(amount)} meets or exceeds the ₹{format_inr(large_limit)} safety threshold.",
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
            transition = explain_balance_transition(current_bal, new_bal, entry_type, final_amount)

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
                "transition": transition,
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
                "current_balance_label": describe_balance(current_bal)["balance_label"],
                "new_balance": new_bal,
                "new_balance_inr": transition["balance_inr"],
                "balance_status": transition["balance_status"],
                "balance_label": transition["balance_label"],
                "due_cleared": transition["due_cleared"],
                "advance_credit": transition["advance_credit"],
                "transition_summary": transition["transition_summary"],
                "is_new_customer": is_new,
                "flags": flags,
                "needs_owner_approval": needs_approval,
                "approval": approval_obj,
                "wants_voice_signature": wants_sig,
                "human_involved": needs_approval,
                "instruction": (
                    f"Read back clearly: {resolved_name}, ₹{format_inr(final_amount)}. {transition['transition_summary']} "
                    "Ask the shopkeeper to confirm. "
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

        language = str(args.get("language") or self.state.language or "en-IN")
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
        transition = pending.get("transition") or explain_balance_transition(
            pending.get("current_balance", 0.0),
            result_data.get("balance", 0.0),
            pending.get("entry_type", "credit"),
            pending.get("amount", 0.0),
        )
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
            "balance_status": transition["balance_status"],
            "balance_label": transition["balance_label"],
            "due_cleared": transition["due_cleared"],
            "advance_credit": transition["advance_credit"],
            "transition_summary": transition["transition_summary"],
            "spoken_response": spoken_response,
            "signature_request": sig_req,
            "instruction": (
                f"MIRROR THE SHOPKEEPER'S LANGUAGE (Hindi/Hinglish -> Hindi, Gujarati -> Gujarati, English -> English; NEVER switch to English if they spoke Hindi/Gujarati). "
                f"Confirm briefly: {transition['transition_summary']} "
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

    # ------------------------------------------------------------------ list_dues & list_customers
    def _tool_list_dues(self, args: dict[str, Any]) -> dict[str, Any]:
        limit = max(1, min(int(args.get("limit") or 10), 50))
        conn = get_db_connection()
        try:
            summary = khata.list_accounts(conn.cursor())
            due = [a for a in summary["accounts"] if a["balance"] > 0][:limit]
            return {
                "status": "ok",
                "human_involved": False,
                "total_customers": len(summary["accounts"]),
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

    def _tool_list_customers(self, args: dict[str, Any]) -> dict[str, Any]:
        filt = str(args.get("filter") or "all").strip().lower()
        limit = max(1, min(int(args.get("limit") or 50), 100))
        conn = get_db_connection()
        try:
            summary = khata.list_accounts(conn.cursor())
            accounts = summary["accounts"]
            due_count = sum(1 for a in accounts if a["balance"] > 0)
            settled_count = sum(1 for a in accounts if a["balance"] == 0)
            advance_count = sum(1 for a in accounts if a["balance"] < 0)
            total_advance = sum(-a["balance"] for a in accounts if a["balance"] < 0)

            if filt == "due":
                filtered = [a for a in accounts if a["balance"] > 0]
            elif filt == "settled":
                filtered = [a for a in accounts if a["balance"] == 0]
            elif filt == "advance":
                filtered = [a for a in accounts if a["balance"] < 0]
            else:
                filtered = accounts

            return {
                "status": "ok",
                "human_involved": False,
                "filter": filt,
                "total_customers": len(accounts),
                "customers_with_dues": due_count,
                "settled_customers": settled_count,
                "advance_customers": advance_count,
                "total_outstanding": summary["total_outstanding"],
                "total_outstanding_inr": f"₹{format_inr(summary['total_outstanding'])}",
                "total_advance": total_advance,
                "customers": [
                    {
                        "customer_id": a["customer_id"],
                        "customer_name": a["customer_name"],
                        "phone": a["phone"],
                        **describe_balance(a["balance"]),
                    }
                    for a in filtered[:limit]
                ],
            }
        finally:
            conn.close()

    def _tool_get_today_summary(self, _args: dict[str, Any]) -> dict[str, Any]:
        conn = get_db_connection()
        cur = conn.cursor()
        try:
            today = datetime.now().strftime("%Y-%m-%d")
            cur.execute(
                "SELECT COUNT(*), COALESCE(SUM(total_amount), 0) FROM orders WHERE created_at LIKE ? AND status != 'cancelled'",
                (f"{today}%",),
            )
            orders_today, sales_today = cur.fetchone()
            cur.execute(
                "SELECT COALESCE(SUM(CASE WHEN entry_type='credit' THEN amount END), 0), "
                "COALESCE(SUM(CASE WHEN entry_type='payment' THEN amount END), 0) "
                "FROM ledger_entries WHERE created_at LIKE ?",
                (f"{today}%",),
            )
            udhar_today, collected_today = cur.fetchone()
            summary = khata.list_accounts(cur)
            return {
                "status": "ok",
                "human_involved": False,
                "date": today,
                "orders_today": int(orders_today),
                "sales_today": float(sales_today),
                "udhar_given_today": float(udhar_today),
                "collected_today": float(collected_today),
                "total_outstanding": summary["total_outstanding"],
                "customers_with_dues": summary["customers_with_dues"],
                "total_customers": len(summary["accounts"]),
            }
        finally:
            conn.close()

    # ------------------------------------------------------------------ send_reminder & prepare_all_reminders
    def _build_whatsapp_reminder(
        self,
        customer_id: str,
        customer_name: str,
        phone: str,
        balance: float,
        lang: str,
    ) -> dict[str, Any]:
        digits = "".join(ch for ch in (phone or "") if ch.isdigit())
        if len(digits) == 10:
            digits = f"91{digits}"
        if digits == "919800000000":
            digits = ""

        token = platform.share_link_token(self.state.shop_id, customer_id) if self.state.shop_id else None
        amt_str = f"₹{format_inr(balance)}"
        first = customer_name.split()[0]
        if "gu" in lang:
            msg = f"નમસ્તે {first} જી 🙏\n{self.state.shop_name} તરફથી યાદ અપાવીએ છીએ: તમારા ખાતામાં {amt_str} બાકી છે."
        elif "hi" in lang:
            msg = f"नमस्ते {first} जी 🙏\n{self.state.shop_name} की ओर से याद दिला रहे हैं: आपके खाते में {amt_str} बाकी है।"
        else:
            msg = f"Namaste {first} ji 🙏\nGentle reminder from {self.state.shop_name}: your pending khata balance is {amt_str}."

        wa_url = f"https://wa.me/{digits}?text={quote(msg)}" if len(digits) >= 11 else f"https://wa.me/?text={quote(msg)}"
        return {
            "customer_id": customer_id,
            "customer_name": customer_name,
            "phone": phone or "",
            "balance": float(balance),
            "balance_inr": amt_str,
            "share_token": token,
            "whatsapp_url": wa_url,
            "message_preview": msg,
        }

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

            payload = self._build_whatsapp_reminder(cust["id"], cust["name"], cust.get("phone") or "", bal, lang)
            return {
                "status": "ready",
                "sent": False,
                "human_involved": True,  # WhatsApp send requires 1 tap from the shopkeeper
                "human_reason": "whatsapp_one_tap",
                **payload,
                "instruction": (
                    f"CRITICAL: Nothing has been sent yet! Do NOT say the reminder was sent. "
                    f"Say: 'I have prepared the WhatsApp reminder card for {cust['name']} ({payload['balance_inr']}) on your screen — please tap Send on WhatsApp to send it.'"
                ),
            }
        finally:
            conn.close()

    def _tool_prepare_all_reminders(self, args: dict[str, Any]) -> dict[str, Any]:
        lang = str(args.get("language") or "en-IN")
        conn = get_db_connection()
        try:
            summary = khata.list_accounts(conn.cursor())
            due = [a for a in summary["accounts"] if a["balance"] > 0]
            if not due:
                return {
                    "status": "nothing_due",
                    "sent": False,
                    "human_involved": False,
                    "count": 0,
                    "reminders": [],
                    "message": "No customers have a pending balance right now.",
                }
            reminders = [
                self._build_whatsapp_reminder(
                    a["customer_id"], a["customer_name"], a.get("phone") or "", a["balance"], lang
                )
                for a in due
            ]
            names = ", ".join(f"{r['customer_name']} ({r['balance_inr']})" for r in reminders[:5])
            total_inr = f"₹{format_inr(summary['total_outstanding'])}"
            return {
                "status": "ready_for_one_tap",
                "sent": False,
                "human_involved": True,
                "human_reason": "whatsapp_one_tap",
                "count": len(reminders),
                "total_outstanding": summary["total_outstanding"],
                "total_outstanding_inr": total_inr,
                "reminders": reminders,
                "instruction": (
                    f"CRITICAL: Nothing has been sent yet! WhatsApp does NOT auto-send. "
                    f"NEVER say 'reminders have been sent'. Instead say: "
                    f"'I have prepared {len(reminders)} WhatsApp reminder cards on your screen totaling {total_inr} ({names}). Please tap Send on each one to send via WhatsApp.'"
                ),
            }
        finally:
            conn.close()

    # ------------------------------------------------------------------ shop settings (UPI ID & voice proof)
    @staticmethod
    def _normalize_spoken_upi(raw: str) -> str:
        s = (raw or "").strip().lower()
        s = s.replace(" at the rate ", "@").replace(" at ", "@").replace(" dot ", ".")
        return "".join(s.split())

    def _tool_get_shop_settings(self, _args: dict[str, Any]) -> dict[str, Any]:
        conn = get_db_connection()
        try:
            prof = profile.get_profile(conn.cursor())
            has_upi = bool(prof.get("upi_id"))
            return {
                "status": "ok",
                "human_involved": False,
                "has_upi": has_upi,
                **prof,
                "instruction": (
                    "Tell the shopkeeper their current UPI ID and voice-proof rule. "
                    + (
                        "Ask if they want to change it."
                        if has_upi
                        else "No UPI ID is saved yet. Ask them to share their UPI ID (e.g. shopname@okaxis) so you can save it, or remind them they can also type it in Settings -> Getting paid."
                    )
                ),
            }
        finally:
            conn.close()

    def _tool_update_shop_settings(self, args: dict[str, Any]) -> dict[str, Any]:
        raw_upi = args.get("upi_id")
        upi = self._normalize_spoken_upi(str(raw_upi)) if raw_upi is not None else None
        sig_mode = args.get("signature_mode")
        sig_min = args.get("signature_min")
        if upi is None and sig_mode is None and sig_min is None:
            return {
                "status": "clarify",
                "human_involved": False,
                "message": "Ask what UPI ID or voice-proof setting the shopkeeper wants to save.",
            }

        conn = get_db_connection()
        try:
            saved = profile.save_profile(
                conn.cursor(),
                upi_id=upi if upi is not None else None,
                signature_mode=sig_mode if sig_mode else None,
                signature_min=float(sig_min) if sig_min is not None else None,
            )
            conn.commit()
            return {
                "status": "saved",
                "human_involved": False,
                "has_upi": bool(saved.get("upi_id")),
                **saved,
                "instruction": "Confirm the saved VyaparVaani Settings -> Getting paid details briefly in the shopkeeper's language.",
            }
        except ValueError as e:
            return {
                "status": "invalid",
                "human_involved": False,
                "error": str(e),
                "message": f"{e}. Ask the shopkeeper to say or type the exact UPI ID (example: shopname@okaxis), or open Settings -> Getting paid.",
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
