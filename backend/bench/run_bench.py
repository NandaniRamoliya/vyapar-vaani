"""
Language benchmark: 48 shop sentences in English, Hindi, Gujarati and Hinglish.

Each sentence is sent to the real voice endpoint on a fresh demo shop with no
conversation context, and the result is checked for intent, customer and amount.

    cd backend && python bench/run_bench.py
"""
import json
import os
import statistics
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
_DATA = tempfile.mkdtemp(prefix="vaani_bench_")
os.environ["DATA_DIR"] = _DATA
os.environ["DATABASE_PATH"] = os.path.join(_DATA, "none.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def main() -> None:
    cases = json.load(open(os.path.join(HERE, "sentences.json"), encoding="utf-8"))
    rows, times = [], []
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"login": "nandani", "password": "nandani@123"}).json()["data"]["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        for case in cases:
            t0 = time.perf_counter()
            d = c.post("/api/voice/process", json={"transcript": case["text"], "language": "en-IN", "context": {}}).json()["data"]
            times.append((time.perf_counter() - t0) * 1000)
            ex = d.get("extracted_data") or {}
            ok_intent = d.get("intent") == case["intent"]
            ok_name = "name" not in case or ex.get("customer_name") == case["name"]
            ok_amount = "amount" not in case or float(ex.get("amount") or 0) == float(case["amount"])
            rows.append({**case, "got_intent": d.get("intent"), "got_name": ex.get("customer_name"),
                         "got_amount": ex.get("amount"), "ok_intent": ok_intent, "ok_name": ok_name,
                         "ok_amount": ok_amount, "ok_all": ok_intent and ok_name and ok_amount})
            # leave the shop's books as they were
            if d.get("interaction_id") and d.get("confirmation_required"):
                c.post("/api/voice/confirm", json={"interaction_id": d["interaction_id"], "confirmed": False})

    def pct(rs, key):
        return round(100 * sum(r[key] for r in rs) / len(rs), 1)

    summary = {"sentences": len(rows), "median_ms": round(statistics.median(times), 1),
               "p95_ms": round(sorted(times)[int(0.95 * len(times)) - 1], 1), "by_language": {}}
    for lang in ("en", "hi", "gu", "mixed"):
        rs = [r for r in rows if r["lang"] == lang]
        summary["by_language"][lang] = {"n": len(rs), "all_fields": pct(rs, "ok_all"), "intent": pct(rs, "ok_intent")}
    for key in ("ok_all", "ok_intent", "ok_name", "ok_amount"):
        named = [r for r in rows if key != "ok_name" or "name" in r]
        named = [r for r in named if key != "ok_amount" or "amount" in r]
        summary[key.replace("ok_", "")] = pct(named, key)
    print(json.dumps(summary, indent=1))
    for r in rows:
        if not r["ok_all"]:
            print("MISS", r["lang"], r["text"], "->", r["got_intent"], r["got_name"], r["got_amount"])
    json.dump({"summary": summary, "rows": rows}, open(os.path.join(HERE, "results.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
