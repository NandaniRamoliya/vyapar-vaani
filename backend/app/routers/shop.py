"""The shop's own settings: UPI ID for pay links, and when to ask for a customer voice signature."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.database.db import get_db_connection
from app.models.schemas import ApiResponse
from app.security import shop_user
from app.services import profile

router = APIRouter(prefix="/api/shop", tags=["Shop settings"], dependencies=[Depends(shop_user)])


class ProfileUpdate(BaseModel):
    upi_id: Optional[str] = Field(None, max_length=300)
    signature_mode: Optional[Literal["always", "above", "never"]] = None
    signature_min: Optional[float] = Field(None, ge=0, le=10_000_000)


@router.get("/profile", response_model=ApiResponse)
def get_profile(user: dict = Depends(shop_user)):
    conn = get_db_connection()
    try:
        data = profile.get_profile(conn.cursor())
    finally:
        conn.close()
    return ApiResponse(success=True, message="Shop profile", data={**data, "shop_name": user.get("shop_name")})


@router.put("/profile", response_model=ApiResponse)
def update_profile(req: ProfileUpdate, user: dict = Depends(shop_user)):
    conn = get_db_connection()
    try:
        data = profile.save_profile(conn.cursor(), req.upi_id, req.signature_mode, req.signature_min)
        conn.commit()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return ApiResponse(success=True, message="Saved", data={**data, "shop_name": user.get("shop_name")})
