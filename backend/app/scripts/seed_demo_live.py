"""
Seed demo data for the Gemini Live hackathon walkthrough.

Ensures the demo shop (`shop_nandani`, login `nandani` / `nandani@123`) has:
- Rahul Sharma (₹15,000 due) AND Rahul Patel (₹2,200 due) -> triggers ambiguous-name clarification!
- Priya Patel (₹8,500 due), Anjali Gupta (₹4,000 due), Suresh Verma (₹0 settled)
- Rameshbhai Shah (₹1,500 due)

Usage:
    cd backend
    .\\venv\\Scripts\\python.exe -m app.scripts.seed_demo_live
"""
from __future__ import annotations

from datetime import datetime

from app.database.db import get_db_connection, shop_context
from app.database.platform import init_platform
from app.services import khata


def seed_live_demo(shop_id: str = "shop_nandani") -> dict:
    init_platform()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    added = []
    with shop_context(shop_id):
        conn = get_db_connection()
        cur = conn.cursor()
        try:
            extras = [
                ("cust_demo_rahul_p", "Rahul Patel", "+91 98250 11223", "Hardware buyer, Ring Road Surat", 2200.0, "PVC pipes lot"),
                ("cust_demo_ramesh", "Rameshbhai Shah", "+91 98791 44556", "Regular textile trader, Varachha", 1500.0, "Dupatta bundle"),
            ]
            for cid, name, phone, notes, init_udhar, item in extras:
                exists = cur.execute("SELECT id FROM customers WHERE LOWER(name) = LOWER(?)", (name,)).fetchone()
                if not exists:
                    cur.execute(
                        "INSERT INTO customers (id, name, phone, business_notes, created_at) VALUES (?, ?, ?, ?, ?)",
                        (cid, name, phone, notes, now),
                    )
                    if init_udhar > 0:
                        khata.add_entry(cur, cid, name, "credit", init_udhar, note=item, source="manual")
                    added.append(name)
            conn.commit()
            summary = khata.list_accounts(cur)
        finally:
            conn.close()
    return {"shop_id": shop_id, "added": added, "customers": len(summary["accounts"]), "outstanding": summary["total_outstanding"]}


if __name__ == "__main__":
    res = seed_live_demo()
    print("Seeded Gemini Live demo shop:", res)
