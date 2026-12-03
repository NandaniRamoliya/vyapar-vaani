# Hack2skill "Build with Google Gemini" — Submission Kit (PS 02)

**Team:** Nandani Ramoliya (Surat, Gujarat)  
**Problem Statement:** PS 02 — Voice-Driven Agentic Workflow Automation  
**Repo:** https://github.com/NandaniRamoliya/vyapar-vaani  

---

## 1. Idea Submission Copy-Paste (Closes 3 Dec 2026, 11:59 PM IST)

### Project Title
`VyaparVaani — Voice-Driven Agentic Udhar & Collection Munim (Gemini Live API)`

### Problem Statement
Neighbourhood kirana, textile, and wholesale shops in India run on informal credit (*udhar*). Asking for overdue money feels awkward and damages personal relationships, while busy hands at the counter lead to forgotten notebook entries and *"maine kab liya?"* disputes. Existing text-based khata apps fail older regional shopkeepers, and chained STT -> LLM -> TTS voice bots fail on code-switched Gujarati/Hindi/English speech, mid-sentence corrections, and noisy counter interruptions.

### Proposed Solution (How Gemini Live API Solves It)
VyaparVaani adds a bidirectional **native audio-to-audio** Gemini Live API layer (`google-genai`, `gemini-3.8-live`) over a multi-tenant FastAPI + SQLite-per-shop backend:
1. **Native Audio Streaming:** Browser `AudioWorklet` captures 16 kHz Int16 PCM over an authenticated WebSocket (`/ws/live`) and streams 24 kHz PCM audio back—supporting natural turn-taking, barge-in interruptions, and Gujarati-Hindi-English code-switching.
2. **10 Backend Tools & Transaction Safety:** `find_customer` (phonetic Indic matching), `propose_udhar`, `propose_payment`, `settle_balance`, `confirm_transaction`, `undo_last`, `list_dues`, `list_customers`, `get_today_summary`, and `send_reminder`. All writes follow **propose -> guardrail checks -> spoken read-back -> confirm -> write**, amending staged proposals on spoken corrections (*"500... nahi, 800"*).
3. **Exception & Human-in-the-Loop Handling:** Holds unclear low-confidence speech, disambiguates duplicate names (e.g., *Rahul Sharma* vs *Rahul Patel*), flags duplicate-window or large udhar (≥ ₹5,000) into `pending_approvals` for owner approval, and triggers SHA-256 hash-chained **Customer Voice Proof** for high-value credit.
4. **Collection & Telemetry:** Generates 1-tap WhatsApp reminders with private customer khata + `upi://pay` links, and logs per-turn latency, automation rate, language coverage, time saved, and configurable cost per transaction (`/api/live/metrics` & `/#/admin`). Keeps a zero-key Web Speech + rule-based **Classic Fallback** mode.

### Tech Stack
- **AI / Voice:** Google Gen AI SDK (`google-genai`), Gemini Live API (`gemini-3.8-live`, 16 kHz PCM in / 24 kHz PCM out), Web Audio `AudioWorklet` + Classic Web Speech Fallback
- **Backend:** Python 3.12, FastAPI, WebSockets, SQLite (one isolated database per shop)
- **Frontend:** React 19, TypeScript, Tailwind CSS (installable PWA)
- **Payments & Messaging:** `upi://pay` deep links, WhatsApp `wa.me` links, SHA-256 hash-chained voice signatures
- **Infra & Testing:** Docker, Cloud Run / Render, GitHub Actions CI, 169 automated `pytest` tests

---

## 2. YouTube Demo Video Metadata (For Prototype Phase — Due 6 Dec 2026)

### Title
`VyaparVaani x Gemini Live API | Multilingual Voice Munim for Indian Shops (PS 02)`

### Description
```text
VyaparVaani is a voice-driven agentic khata & udhar collection assistant for Indian shopkeepers, built with the Gemini Live API (native audio-to-audio) for Hack2skill's "Build with Google Gemini" (PS 02: Voice-Driven Agentic Workflow Automation).

What this demo shows:
- Native audio-to-audio streaming (16 kHz PCM AudioWorklet <-> FastAPI /ws/live <-> Gemini Live) in code-switched Gujarati-Hindi-English with counter background noise
- Spoken correction mid-flow ("500... nahi, 800") amending the staged entry without double-writing
- Real-time barge-in interruption ("Ruko, Anjali ka pura hisaab clear kar do")
- Exception handling: ambiguous customer names ("Rahul" -> Rahul Sharma vs Rahul Patel) & low-confidence hold
- Human-in-the-loop: large udhar (>= ₹5,000) held for Owner Approval + tamper-evident SHA-256 Customer Voice Proof
- Live Workflow Trace, per-turn response latency (ms), automation rate, time saved & cost/transaction metrics

GitHub: https://github.com/NandaniRamoliya/vyapar-vaani
Team: Nandani Ramoliya (Surat, India)

#BuildwithGemini #GeminiLiveAPI #GoogleCloud #Hack2skill #VoiceAI #AgenticAI #VyaparVaani #MSME #India
```

---

## 3. Social Media Post Draft (`#BuildwithGemini` — 10% Judging Weight)

```text
Building VyaparVaani for Hack2skill's #BuildwithGemini (PS 02: Voice-Driven Agentic Workflow Automation)! 🎙️🇮🇳

Indian shopkeepers run on trust & credit (udhar), but busy counters + regional code-switching (Gujarati-Hindi-English) break traditional text apps and slow STT->LLM->TTS pipelines.

So we wired native audio-to-audio using the Gemini Live API (google-genai) + FastAPI WebSockets + AudioWorklet:
✅ Real-time barge-in & spoken corrections ("500... nahi, 800")
✅ 10 backend ledger tools with propose -> spoken read-back -> confirm safety
✅ Exception & human-in-the-loop gates (ambiguous names, duplicate/large udhar owner approvals + SHA-256 voice proof)
✅ Live latency (ms), tool trace, automation rate & cost/txn telemetry

169 automated tests passing. Recording the noisy-counter demo next!
Repo: https://github.com/NandaniRamoliya/vyapar-vaani

#BuildwithGemini #GeminiLive #GoogleCloud #AgenticWorkflows #MSME #Surat
```
