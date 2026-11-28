"""
What a customer sees from the link in their reminder: their own khata with this shop,
read-only, plus a UPI pay button. No login; the unguessable link is the key.
"""
from fastapi import APIRouter, HTTPException

from app.database import platform
from app.database.db import get_db_connection, shop_context
from app.models.schemas import ApiResponse
from app.services import khata, profile

router = APIRouter(prefix="/api/public", tags=["Customer khata link"])


@router.get("/khata/{token}", response_model=ApiResponse)
def customer_statement(token: str):
    link = platform.resolve_share_link(token)
    if not link:
        raise HTTPException(status_code=404, detail="This link is not valid any more. Please ask the shop for a new one.")
    with shop_context(link["shop_id"]):
        conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT id, name FROM customers WHERE id = ?", (link["customer_id"],))
        cust = cur.fetchone()
        if not cur or not cust:
            raise HTTPException(status_code=404, detail="This link is not valid any more.")
        bal = khata.get_balance(cur, cust["id"])
        entries = khata.get_ledger(cur, cust["id"])[:60]
        cur.execute("SELECT entry_id FROM voice_signatures WHERE customer_id = ?", (cust["id"],))
        signed = {r["entry_id"] for r in cur.fetchall()}
        upi = profile.get_profile(cur)["upi_id"]
    finally:
        conn.close()
    return ApiResponse(success=True, message="Khata", data={
        "shop": {"name": link["shop_name"], "city": link["shop_city"], "phone": link["shop_phone"] or "", "upi_id": upi},
        "customer": {"name": cust["name"]},
        "balance": bal["balance"],
        "total_credit": bal["total_credit"],
        "total_paid": bal["total_paid"],
        "entries": [
            {"date": e["created_at"], "type": e["entry_type"], "amount": e["amount"], "note": e["note"] or "",
             "balance": e["running_balance"], "voice_signed": e["id"] in signed}
            for e in entries
        ],
    })
