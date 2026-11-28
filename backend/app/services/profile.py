"""Per-shop settings, stored in the shop's own database."""
import re
from typing import Any

UPI_RE = re.compile(r"^[A-Za-z0-9.\-_]{2,256}@[A-Za-z][A-Za-z0-9]{1,63}$")
DEFAULTS: dict[str, Any] = {
    "upi_id": "",
    # When to ask the customer to confirm udhar in their own voice: always / above / never
    "signature_mode": "above",
    "signature_min": 1000,
}


def get_profile(cursor) -> dict[str, Any]:
    cursor.execute("SELECT key, value FROM shop_settings")
    stored = {r["key"]: r["value"] for r in cursor.fetchall()}
    out = dict(DEFAULTS)
    for k, v in stored.items():
        if k == "signature_min":
            try:
                out[k] = float(v)
            except (TypeError, ValueError):
                pass
        elif k in DEFAULTS:
            out[k] = v
    return out


def save_profile(cursor, upi_id=None, signature_mode=None, signature_min=None) -> dict[str, Any]:
    if upi_id is not None:
        upi_id = upi_id.strip()
        if upi_id and not UPI_RE.match(upi_id):
            raise ValueError("That doesn't look like a UPI ID (example: shopname@okaxis)")
        cursor.execute("INSERT OR REPLACE INTO shop_settings (key, value) VALUES ('upi_id', ?)", (upi_id,))
    if signature_mode is not None:
        if signature_mode not in ("always", "above", "never"):
            raise ValueError("signature_mode must be always, above or never")
        cursor.execute("INSERT OR REPLACE INTO shop_settings (key, value) VALUES ('signature_mode', ?)", (signature_mode,))
    if signature_min is not None:
        if float(signature_min) < 0:
            raise ValueError("Amount can't be negative")
        cursor.execute("INSERT OR REPLACE INTO shop_settings (key, value) VALUES ('signature_min', ?)", (str(float(signature_min)),))
    return get_profile(cursor)


def wants_signature(cursor, amount: float) -> bool:
    """Ask for proof only when the shopkeeper wants it (default: udhar of ₹1,000 or more)."""
    p = get_profile(cursor)
    if p["signature_mode"] == "never":
        return False
    if p["signature_mode"] == "above":
        return amount >= float(p["signature_min"])
    return True
