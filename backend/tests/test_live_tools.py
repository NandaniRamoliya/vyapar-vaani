"""Tests for Gemini Live tools, guardrails, approvals, metrics, and mocked WebSocket relay."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database.db import get_db_connection, shop_context
from app.main import app
from app.services import khata
from app.services.live_metrics import record_live_turn
from app.services.live_tools import LiveSessionState, LiveToolExecutor
from tests.conftest import DEMO_SHOP, login, reset_demo_shop, shop_client


@pytest.fixture(autouse=True)
def fresh_shop():
    reset_demo_shop()
    yield


def test_live_status_never_leaks_api_key(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "super-secret-test-key")
    c = shop_client()
    r = c.get("/api/live/status")
    assert r.status_code == 200
    body = r.json()["data"]
    assert body["configured"] is True
    assert body["audio_in_hz"] == 16000
    assert body["audio_out_hz"] == 24000
    assert "super-secret-test-key" not in json.dumps(r.json())


def test_find_customer_fuzzy_regional_and_ambiguous():
    with shop_context(DEMO_SHOP):
        exec_ = LiveToolExecutor(LiveSessionState(shop_id=DEMO_SHOP, shop_name="Nandani Textiles"))

        # Regional Devanagari & Gujarati names resolve cleanly when unambiguous
        r_hi = exec_.execute("find_customer", {"query": "राहुल"})
        assert r_hi["found"] is True
        assert r_hi["customer_name"] == "Rahul Sharma"

        r_gu = exec_.execute("find_customer", {"query": "પ્રિયા"})
        assert r_gu["found"] is True
        assert r_gu["customer_name"] == "Priya Patel"

        # Add a second Rahul -> searching "Rahul" must report ambiguous instead of guessing
        conn = get_db_connection()
        conn.execute(
            "INSERT INTO customers (id, name, phone, business_notes, created_at) VALUES (?, ?, ?, ?, ?)",
            ("cust_rahul2", "Rahul Patel", "+91 98111 22233", "Duplicate first name", "2026-12-01 10:00:00"),
        )
        conn.commit()
        conn.close()

        amb = exec_.execute("find_customer", {"query": "Rahul"})
        assert amb["found"] is False
        assert amb["ambiguous"] is True
        names = {c["customer_name"] for c in amb["candidates"]}
        assert {"Rahul Sharma", "Rahul Patel"}.issubset(names)

        # Full name resolves unambiguously
        exact = exec_.execute("find_customer", {"query": "Rahul Patel"})
        assert exact["found"] is True
        assert exact["customer_name"] == "Rahul Patel"


def test_propose_readback_confirm_and_undo():
    with shop_context(DEMO_SHOP):
        exec_ = LiveToolExecutor(LiveSessionState(shop_id=DEMO_SHOP, shop_name="Nandani Textiles"))

        # Check Priya's starting balance (8500)
        before = exec_.execute("find_customer", {"query": "Priya"})["balance"]
        assert before == 8500.0

        # Propose 500 udhar: must NOT write to DB yet
        prop = exec_.execute("propose_udhar", {"customer_name": "Priya", "amount": 500})
        assert prop["status"] == "pending_confirmation"
        assert prop["new_balance"] == 9000.0

        conn = get_db_connection()
        assert khata.get_balance(conn.cursor(), "cust_2")["balance"] == 8500.0
        conn.close()

        # Confirm writes to DB
        conf = exec_.execute("confirm_transaction", {})
        assert conf["status"] == "executed"
        assert conf["executed_result"]["balance"] == 9000.0

        # Undo restores previous balance
        undone = exec_.execute("undo_last", {})
        assert undone["status"] == "undone"

        conn = get_db_connection()
        assert khata.get_balance(conn.cursor(), "cust_2")["balance"] == 8500.0
        conn.close()


def test_spoken_correction_amends_pending_tx():
    with shop_context(DEMO_SHOP):
        exec_ = LiveToolExecutor(LiveSessionState(shop_id=DEMO_SHOP, shop_name="Nandani Textiles"))

        p1 = exec_.execute("propose_udhar", {"customer_name": "Priya Patel", "amount": 500})
        assert p1["amended"] is False
        assert p1["amount"] == 500.0

        # User corrects: "nahi, 800"
        p2 = exec_.execute("propose_udhar", {"customer_name": "Priya Patel", "amount": 800})
        assert p2["amended"] is True
        assert p2["proposal_id"] == p1["proposal_id"]
        assert p2["amount"] == 800.0

        conf = exec_.execute("confirm_transaction", {})
        assert conf["status"] == "executed"
        assert conf["executed_result"]["amount"] == 800.0
        assert conf["executed_result"]["balance"] == 9300.0


def test_low_confidence_noise_holds_entry():
    with shop_context(DEMO_SHOP):
        exec_ = LiveToolExecutor(LiveSessionState(shop_id=DEMO_SHOP, shop_name="Nandani Textiles"))
        res = exec_.execute("propose_udhar", {"customer_name": "Priya", "amount": 500, "confidence": 0.35})
        assert res["status"] == "clarify"
        assert res["reason"] == "low_confidence"
        assert exec_.state.pending_tx is None


def test_duplicate_window_flagged_and_owner_approval_flow():
    c = shop_client()
    with shop_context(DEMO_SHOP):
        exec_ = LiveToolExecutor(LiveSessionState(shop_id=DEMO_SHOP, shop_name="Nandani Textiles"))

        # First ₹400 udhar succeeds normally
        exec_.execute("propose_udhar", {"customer_name": "Priya Patel", "amount": 400})
        exec_.execute("confirm_transaction", {})

        # Immediate duplicate ₹400 udhar -> flagged for owner approval
        dup = exec_.execute("propose_udhar", {"customer_name": "Priya Patel", "amount": 400})
        assert dup["status"] == "needs_owner_approval"
        assert dup["human_involved"] is True
        assert any(f["code"] == "duplicate_entry" for f in dup["flags"])
        approval_id = dup["approval"]["id"]

        # Confirming without explicit approval holds the transaction
        held = exec_.execute("confirm_transaction", {})
        assert held["status"] == "awaiting_owner_approval"

    # Owner approves via REST API
    r_list = c.get("/api/live/approvals?status=pending")
    assert r_list.status_code == 200
    assert any(a["id"] == approval_id for a in r_list.json()["data"])

    r_res = c.post(f"/api/live/approvals/{approval_id}/resolve", json={"approved": True})
    assert r_res.status_code == 200
    assert r_res.json()["data"]["status"] == "approved"
    assert r_res.json()["data"]["executed_result"]["balance"] == 9300.0


def test_large_udhar_flagged_and_triggers_voice_signature():
    with shop_context(DEMO_SHOP):
        exec_ = LiveToolExecutor(LiveSessionState(shop_id=DEMO_SHOP, shop_name="Nandani Textiles"))

        prop = exec_.execute("propose_udhar", {"customer_name": "Priya Patel", "amount": 6000})
        assert prop["status"] == "needs_owner_approval"
        assert any(f["code"] == "unusually_large_amount" for f in prop["flags"])
        assert prop["wants_voice_signature"] is True

        # Owner explicitly approves by voice -> executes & triggers customer voice signature
        conf = exec_.execute("confirm_transaction", {"approve_flagged": True})
        assert conf["status"] == "executed"
        assert conf["human_involved"] is True
        assert conf["signature_request"] is not None
        assert conf["signature_request"]["amount"] == 6000.0


def test_list_dues_send_reminder_and_settle_balance():
    with shop_context(DEMO_SHOP):
        exec_ = LiveToolExecutor(LiveSessionState(shop_id=DEMO_SHOP, shop_name="Nandani Textiles"))

        dues = exec_.execute("list_dues", {"limit": 5})
        assert dues["customers_with_dues"] == 3
        assert dues["total_outstanding"] == 27500.0

        rem = exec_.execute("send_reminder", {"customer_name": "Rahul Sharma", "language": "gu-IN"})
        assert rem["status"] == "ready"
        assert rem["sent"] is False
        assert "wa.me/" in rem["whatsapp_url"]
        assert rem["share_token"]

        batch = exec_.execute("prepare_all_reminders", {"language": "en-IN"})
        assert batch["status"] == "ready_for_one_tap"
        assert batch["sent"] is False
        assert batch["human_involved"] is True
        assert batch["count"] == 3
        assert len(batch["reminders"]) == 3

        settle = exec_.execute("settle_balance", {"customer_name": "Anjali Gupta"})
        assert settle["status"] == "pending_confirmation"
        assert settle["amount"] == 4000.0
        assert settle["new_balance"] == 0.0

        conf = exec_.execute("confirm_transaction", {})
        assert conf["executed_result"]["balance"] == 0.0


def test_live_metrics_and_admin_telemetry():
    c = shop_client()
    with shop_context(DEMO_SHOP):
        record_live_turn(
            session_id="s1",
            turn_id="t1",
            language="gu-IN",
            user_transcript="Priya ne 500 udhar",
            agent_transcript="Priya Patel 500 udhar saved",
            tool_calls=[{"name": "confirm_transaction", "status": "executed"}],
            outcome="completed",
            human_involved=False,
            latency_ms=380.0,
            duration_ms=4200.0,
        )
        record_live_turn(
            session_id="s1",
            turn_id="t2",
            language="hi-IN",
            user_transcript="Rahul ko 6000 udhar",
            agent_transcript="Flagged for owner approval",
            tool_calls=[{"name": "propose_udhar", "status": "needs_owner_approval"}],
            outcome="completed",
            human_involved=True,
            human_reason="owner_approved_flagged",
            latency_ms=520.0,
            duration_ms=7000.0,
        )

    r = c.get("/api/live/metrics?cost_per_txn_usd=0.01")
    assert r.status_code == 200
    m = r.json()["data"]
    assert m["total_turns"] == 2
    assert m["transactions_completed"] == 2
    assert m["automation_rate_pct"] == 50.0
    assert m["avg_latency_ms"] == 450.0
    assert m["estimated_cost_per_txn_usd"] == 0.01
    assert m["languages"]["gu-IN"] == 1

    # Admin sees aggregated metrics without customer names
    admin = TestClient(app)
    tok = login(admin, "admin", "admin@123")
    admin.headers["Authorization"] = f"Bearer {tok}"
    ov = admin.get("/api/admin/overview")
    assert ov.status_code == 200
    assert ov.json()["data"]["live_transactions"] == 2
    assert "Priya" not in json.dumps(ov.json())


def test_websocket_live_auth_and_mocked_relay(monkeypatch):
    client = TestClient(app)

    # 1. Missing token -> unauthorized
    with client.websocket_connect("/ws/live") as ws:
        err = json.loads(ws.receive_text())
        assert err["code"] == "unauthorized"

    # 2. Valid token + mocked Gemini Live session
    tok = login(client, "nandani", "nandani@123")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "mock-key")

    class FakeLiveSession:
        def __init__(self):
            self.sent_inputs = []
            self.tool_responses = []
            self._turn = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def send_realtime_input(self, **kwargs):
            self.sent_inputs.append(kwargs)

        async def send_tool_response(self, function_responses):
            self.tool_responses.extend(function_responses)

        async def receive(self):
            self._turn += 1
            if self._turn == 1:
                # 1) Tool call message
                yield SimpleNamespace(
                    usage_metadata=None,
                    tool_call=SimpleNamespace(
                        function_calls=[SimpleNamespace(id="call_1", name="list_dues", args={"limit": 3})]
                    ),
                    server_content=None,
                )
                # 2) Audio + transcriptions + turn_complete
                yield SimpleNamespace(
                    usage_metadata=SimpleNamespace(prompt_token_count=100, response_token_count=50),
                    tool_call=None,
                    server_content=SimpleNamespace(
                        interrupted=False,
                        input_transcription=SimpleNamespace(text="Kiska baaki hai?", finished=True, language_code="hi-IN"),
                        output_transcription=SimpleNamespace(text="Total 27,500 baaki hai.", finished=True),
                        model_turn=SimpleNamespace(
                            parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b"\x01\x02\x03\x04"), text=None)]
                        ),
                        turn_complete=True,
                    ),
                )
            else:
                # Yield interrupted signal then keep open briefly until WS closes
                yield SimpleNamespace(
                    usage_metadata=None,
                    tool_call=None,
                    server_content=SimpleNamespace(
                        interrupted=True,
                        input_transcription=None,
                        output_transcription=None,
                        model_turn=None,
                        turn_complete=False,
                    ),
                )

    class FakeClient:
        class aio:
            class live:
                @staticmethod
                def connect(model, config):
                    return FakeLiveSession()

    with patch("app.services.live_gemini.create_genai_client", return_value=FakeClient()):
        with client.websocket_connect(f"/ws/live?token={tok}&lang=hi-IN") as ws:
            ready = json.loads(ws.receive_text())
            assert ready["type"] == "session_ready"

            ws.send_bytes(b"\x00\x01" * 160)
            ws.send_text(json.dumps({"type": "speech_end"}))

            events = []
            got_audio = False
            for _ in range(12):
                msg = ws.receive()
                if msg.get("bytes"):
                    got_audio = True
                    assert msg["bytes"] == b"\x01\x02\x03\x04"
                elif msg.get("text"):
                    ev = json.loads(msg["text"])
                    events.append(ev)
                    if ev.get("type") == "interrupted":
                        break

            types_seen = [e["type"] for e in events]
            assert got_audio is True
            assert "tool_call" in types_seen
            assert "tool_result" in types_seen
            assert "latency" in types_seen
            assert "turn_complete" in types_seen
            assert "interrupted" in types_seen

    # Verify turn was persisted into shop_nandani's live_metrics AND voice_interactions (Conversation log)
    sc = shop_client()
    m = sc.get("/api/live/metrics").json()["data"]
    assert m["total_turns"] >= 1
    hist = sc.get("/api/voice/history").json()["data"]
    assert any(h["transcript"] == "Kiska baaki hai?" for h in hist)


def test_list_customers_all_and_today_summary():
    with shop_context(DEMO_SHOP):
        exec_ = LiveToolExecutor(LiveSessionState(shop_id=DEMO_SHOP, shop_name="Nandani Textiles"))

        # Demo shop has 4 customers: 3 with dues + Suresh Verma (settled ₹0)
        all_res = exec_.execute("list_customers", {"filter": "all"})
        assert all_res["status"] == "ok"
        assert all_res["total_customers"] == 4
        assert all_res["customers_with_dues"] == 3
        assert all_res["settled_customers"] == 1
        names = {c["customer_name"] for c in all_res["customers"]}
        assert "Suresh Verma" in names

        settled_only = exec_.execute("list_customers", {"filter": "settled"})
        assert [c["customer_name"] for c in settled_only["customers"]] == ["Suresh Verma"]

        today = exec_.execute("get_today_summary", {})
        assert today["status"] == "ok"
        assert today["total_customers"] == 4
        assert today["total_outstanding"] == 27500.0


def test_overpayment_clears_due_and_creates_advance_and_udhar_uses_advance():
    with shop_context(DEMO_SHOP):
        exec_ = LiveToolExecutor(LiveSessionState(shop_id=DEMO_SHOP, shop_name="Nandani Textiles"))

        # Anjali Gupta owes ₹4,000; she pays ₹10,000 (not blocked as large udhar)
        prop = exec_.execute("propose_payment", {"customer_name": "Anjali Gupta", "amount": 10000})
        assert prop["status"] == "pending_confirmation"
        assert prop["due_cleared"] == 4000.0
        assert prop["advance_credit"] == 6000.0
        assert prop["balance_status"] == "advance"
        assert "cleared" in prop["transition_summary"]
        assert "advance" in prop["transition_summary"]

        conf = exec_.execute("confirm_transaction", {})
        assert conf["status"] == "executed"
        assert conf["executed_result"]["balance"] == -6000.0
        assert conf["advance_credit"] == 6000.0

        # Next: Anjali takes ₹2,500 udhar -> covered from her ₹6,000 advance, ₹3,500 advance remains
        u_prop = exec_.execute("propose_udhar", {"customer_name": "Anjali Gupta", "amount": 2500})
        assert u_prop["balance_status"] == "advance"
        assert u_prop["advance_credit"] == 3500.0
        assert "existing advance" in u_prop["transition_summary"]


def test_shop_settings_upi_and_voice_proof_tools():
    with shop_context(DEMO_SHOP):
        exec_ = LiveToolExecutor(LiveSessionState(shop_id=DEMO_SHOP, shop_name="Nandani Textiles"))

        cur = exec_.execute("get_shop_settings", {})
        assert cur["status"] == "ok"
        assert cur["has_upi"] is False

        # Invalid UPI rejected cleanly
        bad = exec_.execute("update_shop_settings", {"upi_id": "not-a-upi"})
        assert bad["status"] == "invalid"

        # Spoken "nandani at okaxis" normalized and saved + signature threshold updated
        ok = exec_.execute(
            "update_shop_settings",
            {"upi_id": "nandani at okaxis", "signature_mode": "above", "signature_min": 2000},
        )
        assert ok["status"] == "saved"
        assert ok["upi_id"] == "nandani@okaxis"
        assert ok["signature_min"] == 2000.0

        after = exec_.execute("get_shop_settings", {})
        assert after["has_upi"] is True
        assert after["upi_id"] == "nandani@okaxis"

