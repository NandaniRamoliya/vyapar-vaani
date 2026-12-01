# VyaparVaani — Gemini Live Hackathon Demo Script (PS 02)

Target length: **2.5 – 3 minutes**. Shows real native audio-to-audio turn-taking, code-switching (Gujarati-Hindi-English), background noise, interruption, spoken correction, exception handling, human-in-the-loop approval + customer voice signature, live workflow/latency panel, and measurable metrics.

## Setup Before Recording

1. Set `GEMINI_API_KEY` in `backend/.env` (never commit `.env`).
2. Seed the ambiguous-name & demo customers:
   ```bash
   cd backend
   .\venv\Scripts\python.exe -m app.scripts.seed_demo_live
   ```
3. Start backend + frontend (or `npm run phone` for mobile Chrome HTTPS):
   - Backend: `cd backend && .\venv\Scripts\uvicorn.exe app.main:app --reload --port 8000`
   - Frontend: `cd frontend && npm run dev` (or `npm run phone` on Android Chrome)
4. Log in to **Nandani Textiles** (`nandani` / `nandani@123`). Ensure **Live** mode is active on the Vaani tab and open the **Trace** panel.
5. Play light ambient shop/market noise on a secondary speaker (~45–55 dB) to demonstrate noisy counter conditions.

## Shot-by-Shot Script

| Step | What you say / do | What to point out on screen |
|---|---|---|
| **1. Intro & Live Mode** (0:00–0:20) | Tap **Talk to Vaani (Live)**. Show the `Live` toggle (plus `Fallback` zero-key mode). | AudioWorklet streaming 16 kHz PCM over `/ws/live` to Gemini Live (`gemini-3.8-live`) — native audio-to-audio, no STT->LLM->TTS chain. |
| **2. Multilingual Code-Switched Entry + Spoken Correction** (0:20–0:55) | Say in Gujarati-Hindi-English: *"Priya ben ko 500 udhar likho... oh sorry, nahi, 800 udhar likho!"* | Watch `propose_udhar` get called, amended to ₹800 (only one pending entry), and Vaani read back: *"Priya Patel, ₹800 udhar, total becomes ₹9,300. Likh doon?"* Say *"Haan, likh do"*. |
| **3. Interruption (Barge-in)** (0:55–1:15) | Ask *"Who owes me money?"* (`list_dues`). While Vaani starts reading the list, interrupt mid-sentence: *"Ruko, Anjali ka pura hisaab clear kar do."* | Playback stops immediately (`interrupted` event), Vaani switches to `settle_balance` for Anjali Gupta (₹4,000), reads back, and you confirm *"Yes, save it"*. |
| **4. Exception: Ambiguous Customer Name** (1:15–1:40) | Say: *"Rahul ko 300 udhar likho."* | Because both **Rahul Sharma** and **Rahul Patel** exist, `find_customer` / `propose_udhar` refuses to guess (`ambiguous_customer`) and asks which Rahul. Reply *"Rahul Patel"*, then confirm. |
| **5. Human-in-the-Loop: Flagged Large Udhar + Voice Proof** (1:40–2:20) | Say: *"Rahul Sharma ko 6000 udhar likho."* | `propose_udhar` flags `unusually_large_amount` (≥ ₹5,000) and creates a **Needs Owner Approval** card. Tap **Approve & Save** on screen (or approve verbally). Confirming triggers the **Customer Voice Proof** recorder for Rahul to confirm in his own voice, sealed with SHA-256 hash chaining. |
| **6. Metrics & ROI** (2:20–2:50) | Switch the Workflow Panel tab to **Metrics** (and optionally show `/#/admin` telemetry). | Point out live per-turn **Latency (ms)**, **Transactions Completed**, **Automation Rate (%)**, **Language Coverage**, **Time Saved**, and configurable **Estimated Cost / Txn**. |
