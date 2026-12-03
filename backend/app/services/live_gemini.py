"""
Gemini Live API bidirectional WebSocket relay for Vaani.

Bridges Browser AudioWorklet (16 kHz Int16 PCM) <-> Gemini Live API (native audio
24 kHz Int16 PCM + tool calling + barge-in + transcription) while keeping
GEMINI_API_KEY strictly on the server and enforcing SQLite-per-shop isolation.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Callable, Optional

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from app.config import settings
from app.database.db import shop_context
from app.services.live_metrics import record_live_turn
from app.services.live_tools import (
    LiveSessionState,
    LiveToolExecutor,
    build_live_tools,
    resolve_pending_approval,
)

logger = logging.getLogger(__name__)


def build_system_instruction(shop_name: str, preferred_language: str = "en-IN") -> str:
    lang_hint = {
        "gu-IN": "Gujarati (ગુજરાતી) or Gujarati-Hindi-English",
        "hi-IN": "Hindi (हिन्दी) or Hinglish",
        "en-IN": "Indian English or Hinglish",
    }.get(preferred_language, "Hindi, Gujarati, or English")

    return (
        f"You are Vaani, a polite, trustworthy, quick-witted munim (digital ledger assistant) for '{shop_name}', "
        "an Indian neighbourhood shop.\n"
        "LANGUAGES & CODE-SWITCHING:\n"
        f"- Understand ONLY English, Hindi, Gujarati, and natural Hinglish/Gujarati-Hindi-English code-switching (default hint: {lang_hint}). Never assume Spanish or unrelated languages.\n"
        "- MIRROR LANGUAGE STRICTLY: Always reply in the SAME language the shopkeeper spoke in this turn or conversation (e.g. if they spoke Hindi/Hinglish like 'Rahul ke kitne paise...' or 'जी हाँ', you MUST reply in Hindi/Hinglish — NEVER switch to English just because a tool result contains English text).\n"
        "- Keep spoken responses crisp and natural (1-2 short sentences), easy to hear at a busy shop counter.\n\n"
        "TOOL & TRANSACTION SAFETY RULES (STRICT):\n"
        "1. NEVER guess or invent customer names, balances, or amounts. Always call the provided tools.\n"
        "   - Use `list_customers` (not `list_dues`) whenever asked for all customers or the whole customer list.\n"
        "   - Use `list_dues` when asked who owes money / pending dues.\n"
        "   - Use `get_today_summary` when asked for today's sales / hisaab / collection summary.\n"
        "   - Use `send_reminder` for one customer, or `prepare_all_reminders` when asked to remind everyone / 'sabko yaad dilao'.\n"
        "   - Use `get_shop_settings` and `update_shop_settings` when asked about or asked to set up the shop's UPI ID (for Pay-by-UPI links) or customer voice-proof threshold (e.g. 'set up UPI', 'meri UPI ID set karo'). If they haven't given the UPI ID yet, ask for it (e.g. shopname@okaxis) or let them know they can also enter it in Settings -> Getting paid.\n"
        "2. Before saving any udhar, payment, or balance settlement, ALWAYS call `propose_udhar`, `propose_payment`, "
        "or `settle_balance` FIRST.\n"
        "3. Spoken read-back: After `propose_*`, read back the customer's full name, amount in rupees, and the exact "
        "balance transition (`transition_summary` — e.g., if payment exceeds due, clearly state that the previous ₹X due "
        "is cleared/finished and ₹Y remains as advance/jama; if udhar uses existing advance, state how much advance was used "
        "and what remains), then ask the shopkeeper to confirm (e.g., 'Likh doon?' / 'Shall I save it?').\n"
        "4. Only call `confirm_transaction` AFTER the user clearly confirms.\n"
        "5. Spoken corrections: If the user corrects themselves (e.g. 'Rahul ko 500... nahi, 5000'), immediately call "
        "`propose_udhar` or `propose_payment` again with the corrected value to amend the pending entry, and read back the updated figure.\n"
        "6. Undo: If the user says undo / galti ho gayi / bhool thai / cancel that, call `undo_last`.\n"
        "7. Exceptions & Human-in-the-loop:\n"
        "   - If background noise makes the amount or name unclear, pass `confidence=0.4` or ask a short clarifying question; NEVER guess an amount.\n"
        "   - If `find_customer` or `propose_*` reports `ambiguous_customer`, list the matching names and ask which customer they mean.\n"
        "   - If `propose_*` or `confirm_transaction` returns `needs_owner_approval` / `awaiting_owner_approval` (e.g. duplicate entry or unusually large amount), "
        "calmly explain why it is held and tell the shopkeeper it needs owner approval on screen (or explicit verbal approval).\n"
        "   - If `confirm_transaction` returns a `signature_request`, politely ask the customer at the counter to speak the confirmation phrase for voice proof.\n"
        "8. Interruptions: If the shopkeeper interrupts you mid-sentence, stop immediately and handle their new instruction.\n"
        "9. HONEST WHATSAPP REMINDERS: You CANNOT send WhatsApp messages automatically! NEVER claim a reminder 'has been sent' or 'was sent'. "
        "Always clearly say you have PREPARED the WhatsApp reminder card(s) on screen and ask the shopkeeper to tap Send on WhatsApp."
    )


def build_live_config(shop_name: str, preferred_language: str = "en-IN") -> types.LiveConnectConfig:
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=build_system_instruction(shop_name, preferred_language),
        tools=[build_live_tools()],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=settings.GEMINI_LIVE_VOICE or "Aoede"
                )
            )
        ),
    )


def create_genai_client() -> genai.Client:
    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not configured")
    return genai.Client(
        api_key=settings.GEMINI_API_KEY,
        http_options={"api_version": settings.GEMINI_LIVE_API_VERSION or "v1beta"},
    )


def _infer_turn_outcome(tool_calls: list[dict[str, Any]]) -> tuple[str, bool, Optional[str]]:
    """Derive turn outcome & human involvement summary from executed tool calls."""
    if not tool_calls:
        return "info", False, None

    human_involved = any(bool(tc.get("human_involved")) for tc in tool_calls)
    reasons = [tc.get("human_reason") for tc in tool_calls if tc.get("human_reason")]
    human_reason = reasons[-1] if reasons else None

    last_status = tool_calls[-1].get("status", "")
    last_name = tool_calls[-1].get("name", "")
    if last_name == "confirm_transaction" and last_status == "executed":
        return "completed", human_involved, human_reason
    if last_status in ("needs_owner_approval", "awaiting_owner_approval"):
        return "pending_approval", True, human_reason or "owner_approval_required"
    if last_name == "undo_last" and last_status in ("undone", "cancelled_pending"):
        return "undone", human_involved, human_reason
    if last_status in ("clarify", "ambiguous_customer", "customer_not_found"):
        return "clarification", human_involved, human_reason
    if last_status == "error":
        return "error", human_involved, human_reason
    return "info", human_involved, human_reason


class LiveRelaySession:
    """Manages one bidirectional Browser <-> Gemini Live session."""

    def __init__(
        self,
        websocket: WebSocket,
        shop_id: str,
        shop_name: str,
        preferred_language: str = "en-IN",
        client_factory: Optional[Callable[[], genai.Client]] = None,
    ):
        self.ws = websocket
        self.shop_id = shop_id
        self.shop_name = shop_name
        self.preferred_language = preferred_language
        self.client_factory = client_factory

        self.session_id = f"lsess_{uuid.uuid4().hex[:10]}"
        self.state = LiveSessionState(shop_id=shop_id, shop_name=shop_name)
        self.executor = LiveToolExecutor(self.state)

        self._ws_lock = asyncio.Lock()
        self._stop = asyncio.Event()

        # Per-turn telemetry buffers
        self._turn_id = f"turn_{uuid.uuid4().hex[:8]}"
        self._turn_start_ts: Optional[float] = None
        self._speech_end_ts: Optional[float] = None
        self._first_audio_sent = False
        self._turn_latency_ms: Optional[float] = None
        self._user_transcript_parts: list[str] = []
        self._agent_transcript_parts: list[str] = []
        self._turn_tools: list[dict[str, Any]] = []
        self._detected_language: str = preferred_language
        self._input_tokens: int = 0
        self._output_tokens: int = 0

    async def send_json(self, payload: dict[str, Any]) -> None:
        if self._stop.is_set():
            return
        async with self._ws_lock:
            await self.ws.send_text(json.dumps(payload))

    async def send_audio(self, pcm_bytes: bytes) -> None:
        if self._stop.is_set() or not pcm_bytes:
            return
        async with self._ws_lock:
            await self.ws.send_bytes(pcm_bytes)

    def _reset_turn(self) -> None:
        self._turn_id = f"turn_{uuid.uuid4().hex[:8]}"
        self._turn_start_ts = None
        self._speech_end_ts = None
        self._first_audio_sent = False
        self._turn_latency_ms = None
        self._user_transcript_parts = []
        self._agent_transcript_parts = []
        self._turn_tools = []
        self._input_tokens = 0
        self._output_tokens = 0

    def _run_tool_sync(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        with shop_context(self.shop_id):
            return self.executor.execute(name, args)

    def _resolve_approval_sync(self, approval_id: str, approved: bool) -> dict[str, Any]:
        with shop_context(self.shop_id):
            return resolve_pending_approval(approval_id, approved, self._detected_language)

    def _persist_turn_sync(
        self,
        user_text: str,
        agent_text: str,
        tools: list[dict[str, Any]],
        outcome: str,
        human_involved: bool,
        human_reason: Optional[str],
        latency_ms: Optional[float],
        duration_ms: Optional[float],
        in_tok: int,
        out_tok: int,
    ) -> None:
        with shop_context(self.shop_id):
            record_live_turn(
                session_id=self.session_id,
                turn_id=self._turn_id,
                language=self._detected_language,
                user_transcript=user_text,
                agent_transcript=agent_text,
                tool_calls=tools,
                outcome=outcome,
                human_involved=human_involved,
                human_reason=human_reason,
                latency_ms=latency_ms,
                duration_ms=duration_ms,
                input_tokens=in_tok,
                output_tokens=out_tok,
            )

    async def run(self) -> None:
        client = self.client_factory() if self.client_factory else create_genai_client()
        config = build_live_config(self.shop_name, self.preferred_language)

        async with client.aio.live.connect(model=settings.GEMINI_LIVE_MODEL, config=config) as live_session:
            await self.send_json({
                "type": "session_ready",
                "session_id": self.session_id,
                "model": settings.GEMINI_LIVE_MODEL,
                "shop_name": self.shop_name,
                "audio_in_hz": 16000,
                "audio_out_hz": 24000,
            })

            upstream = asyncio.create_task(self._upstream_loop(live_session))
            downstream = asyncio.create_task(self._downstream_loop(live_session))
            done, pending = await asyncio.wait(
                [upstream, downstream],
                return_when=asyncio.FIRST_COMPLETED,
            )
            self._stop.set()
            for task in pending:
                task.cancel()
            for task in done:
                exc = task.exception()
                if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                    raise exc

    async def _upstream_loop(self, live_session: Any) -> None:
        """Browser WebSocket -> Gemini Live session."""
        try:
            while not self._stop.is_set():
                msg = await self.ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    self._stop.set()
                    break

                raw_bytes = msg.get("bytes")
                if raw_bytes:
                    now = time.perf_counter()
                    if self._turn_start_ts is None:
                        self._turn_start_ts = now
                    self._speech_end_ts = now
                    await live_session.send_realtime_input(
                        audio=types.Blob(data=raw_bytes, mime_type="audio/pcm;rate=16000")
                    )
                    continue

                raw_text = msg.get("text")
                if not raw_text:
                    continue
                try:
                    data = json.loads(raw_text)
                except json.JSONDecodeError:
                    continue

                mtype = data.get("type")
                if mtype == "ping":
                    await self.send_json({"type": "pong"})
                elif mtype in ("speech_end", "audio_end"):
                    self._speech_end_ts = time.perf_counter()
                    if mtype == "audio_end":
                        await live_session.send_realtime_input(audio_stream_end=True)
                elif mtype == "text":
                    text = str(data.get("text") or "").strip()
                    if text:
                        now = time.perf_counter()
                        self._turn_start_ts = self._turn_start_ts or now
                        self._speech_end_ts = now
                        self._user_transcript_parts.append(text)
                        await self.send_json({"type": "input_transcript", "text": text, "finished": True})
                        await live_session.send_realtime_input(text=text)
                elif mtype == "approve_pending":
                    approval_id = str(data.get("approval_id") or "")
                    approved = bool(data.get("approved", False))
                    if approval_id:
                        try:
                            res = await asyncio.to_thread(self._resolve_approval_sync, approval_id, approved)
                            if self.state.pending_tx and self.state.pending_tx.get("approval_id") == approval_id:
                                self.state.pending_tx = None
                            await self.send_json({"type": "approval_resolved", "result": res})
                            if res.get("executed_result", {}).get("signature_request"):
                                await self.send_json({
                                    "type": "signature_request",
                                    "request": res["executed_result"]["signature_request"],
                                })
                            note = (
                                f"[System note: The shop owner {'APPROVED' if approved else 'REJECTED'} the flagged entry ({approval_id}) on screen.]"
                            )
                            await live_session.send_realtime_input(text=note)
                        except Exception as e:
                            await self.send_json({"type": "error", "message": str(e)})
        except WebSocketDisconnect:
            self._stop.set()

    async def _downstream_loop(self, live_session: Any) -> None:
        """Gemini Live session -> Browser WebSocket (loops across turns)."""
        while not self._stop.is_set():
            async for response in live_session.receive():
                if self._stop.is_set():
                    break

                if response.usage_metadata:
                    um = response.usage_metadata
                    self._input_tokens = max(self._input_tokens, int(getattr(um, "prompt_token_count", 0) or 0))
                    self._output_tokens = max(self._output_tokens, int(getattr(um, "response_token_count", 0) or 0))

                # Handle tool calls
                if response.tool_call and response.tool_call.function_calls:
                    function_responses = []
                    for fc in response.tool_call.function_calls:
                        fc_id = fc.id or f"tc_{uuid.uuid4().hex[:8]}"
                        args = dict(fc.args or {})
                        await self.send_json({
                            "type": "tool_call",
                            "id": fc_id,
                            "name": fc.name,
                            "args": args,
                            "status": "running",
                        })
                        try:
                            res = await asyncio.to_thread(self._run_tool_sync, fc.name, args)
                        except Exception as exc:
                            logger.exception("Live tool %s failed", fc.name)
                            res = {"status": "error", "error": str(exc), "human_involved": False}

                        status = str(res.get("status") or "done")
                        human_involved = bool(res.get("human_involved", False))
                        tc_record = {
                            "id": fc_id,
                            "name": fc.name,
                            "args": args,
                            "status": status,
                            "human_involved": human_involved,
                            "human_reason": res.get("human_reason"),
                            "result": res,
                        }
                        self._turn_tools.append(tc_record)

                        await self.send_json({
                            "type": "tool_result",
                            "id": fc_id,
                            "name": fc.name,
                            "status": status,
                            "human_involved": human_involved,
                            "result": res,
                        })

                        if res.get("approval") and res.get("needs_owner_approval"):
                            await self.send_json({"type": "pending_approval", "approval": res["approval"]})
                        if res.get("signature_request"):
                            await self.send_json({"type": "signature_request", "request": res["signature_request"]})
                        if fc.name == "send_reminder" and res.get("whatsapp_url"):
                            await self.send_json({
                                "type": "whatsapp_action",
                                "customer_id": res.get("customer_id"),
                                "customer_name": res.get("customer_name"),
                                "phone": res.get("phone"),
                                "balance": res.get("balance"),
                                "url": res.get("whatsapp_url"),
                                "message_preview": res.get("message_preview"),
                            })
                        if fc.name == "prepare_all_reminders" and res.get("reminders"):
                            await self.send_json({
                                "type": "whatsapp_batch",
                                "count": res.get("count"),
                                "total_outstanding": res.get("total_outstanding"),
                                "reminders": res.get("reminders"),
                            })
                        if fc.name in ("get_shop_settings", "update_shop_settings") and res.get("status") in ("ok", "saved", "invalid"):
                            await self.send_json({
                                "type": "shop_settings_action",
                                "status": res.get("status"),
                                "upi_id": res.get("upi_id") or "",
                                "has_upi": bool(res.get("has_upi")),
                                "signature_mode": res.get("signature_mode") or "above",
                                "signature_min": res.get("signature_min") if res.get("signature_min") is not None else 1000,
                            })

                        function_responses.append(
                            types.FunctionResponse(
                                id=fc.id,
                                name=fc.name,
                                response={"result": res},
                            )
                        )

                    await live_session.send_tool_response(function_responses=function_responses)
                    continue

                sc = response.server_content
                if not sc:
                    continue

                # Barge-in / Interruption
                if sc.interrupted:
                    self._first_audio_sent = False
                    await self.send_json({"type": "interrupted"})

                # User input audio transcription
                if sc.input_transcription and sc.input_transcription.text:
                    txt = sc.input_transcription.text
                    self._user_transcript_parts.append(txt)
                    lang_code = getattr(sc.input_transcription, "language_code", None)
                    if lang_code and any(lang_code.startswith(p) for p in ("en", "hi", "gu")):
                        self._detected_language = lang_code
                    elif any("\u0900" <= ch <= "\u097f" for ch in txt):
                        self._detected_language = "hi-IN"
                    elif any("\u0a80" <= ch <= "\u0aff" for ch in txt):
                        self._detected_language = "gu-IN"
                    self.state.language = self._detected_language
                    await self.send_json({
                        "type": "input_transcript",
                        "text": txt,
                        "finished": bool(getattr(sc.input_transcription, "finished", False)),
                        "language": self._detected_language,
                    })

                # Model output audio transcription
                if sc.output_transcription and sc.output_transcription.text:
                    txt = sc.output_transcription.text
                    self._agent_transcript_parts.append(txt)
                    await self.send_json({
                        "type": "output_transcript",
                        "text": txt,
                        "finished": bool(getattr(sc.output_transcription, "finished", False)),
                    })

                # Model audio/text parts
                if sc.model_turn and sc.model_turn.parts:
                    for part in sc.model_turn.parts:
                        if part.inline_data and part.inline_data.data:
                            if not self._first_audio_sent:
                                self._first_audio_sent = True
                                ref_ts = self._speech_end_ts or self._turn_start_ts
                                if ref_ts is not None:
                                    self._turn_latency_ms = round(max(1.0, (time.perf_counter() - ref_ts) * 1000.0), 1)
                                    await self.send_json({"type": "latency", "latency_ms": self._turn_latency_ms})
                            await self.send_audio(bytes(part.inline_data.data))
                        elif part.text and not sc.output_transcription:
                            self._agent_transcript_parts.append(part.text)
                            await self.send_json({"type": "output_transcript", "text": part.text, "finished": False})

                if sc.turn_complete:
                    user_text = "".join(self._user_transcript_parts).strip()
                    agent_text = "".join(self._agent_transcript_parts).strip()
                    outcome, human_involved, human_reason = _infer_turn_outcome(self._turn_tools)
                    duration_ms = (
                        round((time.perf_counter() - self._turn_start_ts) * 1000.0, 1)
                        if self._turn_start_ts is not None
                        else None
                    )
                    if user_text or agent_text or self._turn_tools:
                        try:
                            await asyncio.to_thread(
                                self._persist_turn_sync,
                                user_text,
                                agent_text,
                                self._turn_tools,
                                outcome,
                                human_involved,
                                human_reason,
                                self._turn_latency_ms,
                                duration_ms,
                                self._input_tokens,
                                self._output_tokens,
                            )
                        except Exception:
                            logger.exception("Failed to log live_metrics turn")

                    await self.send_json({
                        "type": "turn_complete",
                        "turn_id": self._turn_id,
                        "outcome": outcome,
                        "human_involved": human_involved,
                        "human_reason": human_reason,
                        "latency_ms": self._turn_latency_ms,
                        "duration_ms": duration_ms,
                        "language": self._detected_language,
                    })
                    self._reset_turn()
