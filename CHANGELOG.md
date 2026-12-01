# Changelog

## 2.2.0 (Gemini Live Native Audio + Agentic Workflow)
- **Gemini Live API integration (`google-genai`):** server-side WebSocket relay (`WS /ws/live`) proxying 16 kHz PCM browser audio to Gemini Live (`gemini-3.8-live`) and streaming 24 kHz native audio responses back, with `GEMINI_API_KEY` kept strictly on the server.
- **AudioWorklet + Barge-in:** `public/pcm-processor.js` and `hooks/useGeminiLive.ts` capture 16 kHz Int16 PCM on desktop & mobile Chrome (HTTPS), play 24 kHz PCM gaplessly, and immediately clear playback on user interruption.
- **8 Tool Declarations (`live_tools.py`):** `find_customer`, `propose_udhar`, `propose_payment`, `confirm_transaction`, `undo_last`, `list_dues`, `send_reminder`, `settle_balance` reusing `khata`, `indic`, `BusinessService`, and `profile`.
- **Transaction Safety & Human-in-the-Loop:** propose -> spoken read-back -> confirm flow with spoken correction amendment, undo, ambiguous-name disambiguation, noise/low-confidence hold, duplicate-window & large-udhar `pending_approvals`, and automatic customer voice-signature trigger.
- **Workflow Visibility & Metrics:** `WorkflowPanel.tsx`, `/api/live/metrics`, and `/#/admin` telemetry showing live transcript, tool call trace, human-needed flags, per-turn latency (ms), automation rate, time saved, and configurable cost/transaction.
- **Mode Toggle & Demo Kit:** Live vs Classic Fallback toggle in `VoiceAgent.tsx`, `seed_demo_live.py`, `DEMO_SCRIPT.md`, and 10 new mocked Live pytest tests.

## 2.1.0 (Vaani collects your udhar)
- Reframed around the real problem: collecting udhar. The home screen opens on "To collect ₹X from N customers".
- **Remind everyone:** polite WhatsApp reminders in the shop's language with the amount and the customer's khata link; "last reminded" tracking.
- **Customer's own khata page** (`#/k/<token>`, no login): entries, balance, **Pay by UPI** button (UPI deep link), voice-confirmed entries marked.
- **Shop settings:** UPI ID; voice proof Always / Only above ₹X (default ₹1,000) / Never; gentler wording when asking customers.
- Voice: "Rahul ko reminder bhejo", "sabko yaad dilao"; "yaad dilana" fix; cleaner reminder titles.
- **Separate logins:** shop login at `/`, admin console login at `/#/admin`; login follows the phone's language.

## 2.0.0 (multi-shop platform)
- **Accounts:** logins for shopkeepers and a platform admin; PBKDF2-hashed passwords, token sessions, lockout after wrong passwords.
- **Data isolation:** one SQLite database per shop; the shop is chosen only from the login.
- **Admin console:** add shops (one-time password, WhatsApp hand-over), reset passwords, pause and resume, per-shop and total counts.
- **Mixed languages:** English said with Hindi or Gujarati selected (written in Indic script) is understood; Vaani replies in the language spoken and switches the app; Gujarati heard as Devanagari and Hindi heard as Gujarati script are fixed.
- **Deployment:** GitHub Pages workflow (static app) + Render blueprint (API), configurable server address, CI for tests, build and Docker.
- **Docs:** user, admin, deployment, architecture, API, security.

## 1.3.0
- Hands-free conversation mode, chat history across reloads.
- Synonyms (deposit / add money / jama), settling the full balance, "Priya ke liye bhi", "aur 500".
- Reminders that ring, speak, vibrate and notify, with Call / WhatsApp / Done / Snooze; natural times in three languages.
- Whole app translated; plain "Today" screen.

## 1.2.0
- Customer voice signatures with SHA-256 hash chain and tamper check.
- Conversational agent: follow-up questions, memory, undo, daily hisaab; Indic numbers and names.
- Phone-first UI, PWA, https phone mode; one-command Docker.

## 1.1.0
- Khata / udhar ledger, hands-free yes/no confirmation.
