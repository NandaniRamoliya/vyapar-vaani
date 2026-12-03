"""
Gemini Live API endpoints:
- GET  /api/live/status                    (whether GEMINI_API_KEY is configured, model & audio rates)
- GET  /api/live/approvals                 (flagged entries awaiting owner approval)
- POST /api/live/approvals/{id}/resolve    (owner approves or rejects flagged entry)
- GET  /api/live/metrics                   (latency, automation rate, cost/txn, language coverage)
- WS   /ws/live                            (authenticated Browser <-> Gemini Live audio/tool proxy)
"""
from __future__ import annotations

import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from app.config import settings
from app.database import platform
from app.database.db import get_db_connection
from app.models.schemas import ApiResponse
from app.security import shop_user
from app.services.live_gemini import LiveRelaySession
from app.services.live_metrics import get_shop_live_metrics
from app.services.live_tools import resolve_pending_approval

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Gemini Live"])


class ApprovalResolveRequest(BaseModel):
    approved: bool
    language: str = "en-IN"


@router.get("/api/live/status", response_model=ApiResponse)
def live_status(_user: dict = Depends(shop_user)):
    """Public capability check for the logged-in shopkeeper (never exposes GEMINI_API_KEY)."""
    return ApiResponse(
        success=True,
        message="Live status",
        data={
            "configured": bool(settings.GEMINI_API_KEY),
            "model": settings.GEMINI_LIVE_MODEL,
            "audio_in_hz": 16000,
            "audio_out_hz": 24000,
            "large_udhar_threshold": settings.LARGE_UDHAR_THRESHOLD,
            "duplicate_window_seconds": settings.DUPLICATE_WINDOW_SECONDS,
        },
    )


@router.get("/api/live/approvals", response_model=ApiResponse)
def list_approvals(status: Optional[str] = None, _user: dict = Depends(shop_user)):
    conn = get_db_connection()
    try:
        if status:
            rows = conn.execute(
                "SELECT * FROM pending_approvals WHERE status = ? ORDER BY created_at DESC LIMIT 30",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM pending_approvals ORDER BY (status = 'pending') DESC, created_at DESC LIMIT 30"
            ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            try:
                d["details"] = json.loads(d.pop("details_json") or "{}")
            except json.JSONDecodeError:
                d["details"] = {}
            items.append(d)
    finally:
        conn.close()
    return ApiResponse(success=True, message="Approvals fetched", data=items)


@router.post("/api/live/approvals/{approval_id}/resolve", response_model=ApiResponse)
def resolve_approval(approval_id: str, req: ApprovalResolveRequest, _user: dict = Depends(shop_user)):
    try:
        res = resolve_pending_approval(approval_id, req.approved, req.language)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return ApiResponse(success=True, message="Approval updated", data=res)


@router.get("/api/live/metrics", response_model=ApiResponse)
def live_metrics(
    cost_per_txn_usd: Optional[float] = Query(None, ge=0.0, le=1.0),
    usd_to_inr: Optional[float] = Query(None, gt=0.0),
    manual_seconds_per_txn: float = Query(45.0, ge=5.0, le=600.0),
    _user: dict = Depends(shop_user),
):
    data = get_shop_live_metrics(
        cost_per_txn_usd=cost_per_txn_usd,
        usd_to_inr=usd_to_inr,
        manual_seconds_per_txn=manual_seconds_per_txn,
    )
    return ApiResponse(success=True, message="Live metrics fetched", data=data)


@router.websocket("/ws/live")
async def websocket_live(
    websocket: WebSocket,
    token: str = Query(""),
    lang: str = Query("en-IN"),
):
    # Support token via query param (browser WebSocket standard) or Authorization header
    auth_header = websocket.headers.get("authorization", "")
    bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
    effective_token = token.strip() or bearer

    user = platform.user_for_token(effective_token)
    await websocket.accept()

    if not user:
        await websocket.send_text(json.dumps({"type": "error", "code": "unauthorized", "message": "Please log in again"}))
        await websocket.close(code=4401)
        return

    if user["role"] != "shopkeeper" or not user.get("shop_id"):
        await websocket.send_text(json.dumps({"type": "error", "code": "forbidden", "message": "Only shop accounts can start Live voice"}))
        await websocket.close(code=4403)
        return

    if user.get("shop_status") != "active":
        await websocket.send_text(json.dumps({"type": "error", "code": "shop_suspended", "message": "This shop is paused"}))
        await websocket.close(code=4403)
        return

    if not settings.GEMINI_API_KEY:
        await websocket.send_text(
            json.dumps({
                "type": "error",
                "code": "missing_api_key",
                "message": "GEMINI_API_KEY is not configured on the server. Switch to Classic mode or set GEMINI_API_KEY.",
            })
        )
        await websocket.close(code=4503)
        return

    relay = LiveRelaySession(
        websocket=websocket,
        shop_id=user["shop_id"],
        shop_name=user.get("shop_name") or "VyaparVaani",
        preferred_language=lang or "en-IN",
    )
    try:
        await relay.run()
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.exception("Gemini Live relay error for shop %s", user["shop_id"])
        try:
            await websocket.send_text(json.dumps({"type": "error", "code": "live_error", "message": str(exc)}))
            await websocket.close(code=1011)
        except Exception:
            pass
