# 🎙️ VyaparVaani: Vaani collects your udhar

> **Build for Bharat · Livelihoods and small business**
>
> ### *Shopkeepers give udhar to keep customers. Getting it back is the hard part. Vaani does the asking.*

| | |
|---|---|
| 🌐 Live demo | https://vyapar-vaani-u86q.onrender.com (free server: the first load after a quiet spell can take about a minute) |
| 🚀 Run it | `docker compose up --build` → http://localhost:3000 |
| 🔑 Demo | Shop login (`/`): tap **Cloth shop** or **Kirana store**, or `nandani` / `nandani@123`, `patel` / `patel@123` · Admin login (`/#/admin`): `admin` / `admin@123` |
| 🎙️ Live mode | Set `GEMINI_API_KEY` in `.env` for native audio-to-audio via Gemini Live API (`gemini-3.8-live`). Without a key, Vaani runs in **Classic Fallback** mode. |
| 📚 Docs | [Project context](docs/PROJECT_CONTEXT.md) · [User guide](docs/USER_GUIDE.md) · [Developer guide](docs/DEVELOPER_GUIDE.md) · [Admin guide](docs/ADMIN_GUIDE.md) · [Deployment](docs/DEPLOYMENT.md) · [Architecture](docs/ARCHITECTURE.md) · [API](docs/API.md) · [Security](docs/SECURITY.md) · [Demo script](DEMO_SCRIPT.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) |
| 📊 Pitch deck | [pitch_deck.pdf](pitch_deck.pdf) |

---

## The problem: the money is in the market, not in the shop

Neighbourhood shops run on credit (*udhar*). It keeps customers loyal, but **collecting it is where shops lose money**:

- In a study of kirana stores in Punjab, most stores ran on credit, and **recovering credit** was listed as a key problem ([IOSR-JBM](https://www.iosrjournals.org/iosr-jbm/papers/Vol10-issue1/A01010107.pdf?id=5085)).
- In a survey of 550 retailers in Chennai, **the majority suffered from bad debts** ([IJAR 2017](https://www.allresearchjournal.com/archives/2017/vol3issue12/PartC/3-12-25-706.pdf)).
- Shop credit in India runs on trust and personal relationships ([LBS working paper](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5392415)). Asking for money feels like risking the relationship. A study of small grocery stores found owners hold back from collecting out of reluctance, sympathy, and **fear of damaging the relationship** ([AMAR 2025](https://ojs.stieamkop.ac.id/index.php/amar/article/download/3424/2289)). That study is from Indonesia; the pattern matches what Indian shopkeepers describe.

So money stays stuck for weeks. Entries in a notebook get forgotten, and when the shopkeeper finally asks,
the customer says *"maine kab liya?"*.

## The solution: Vaani, a voice munim that collects for you

1. **Write it in 5 seconds, by voice.** *"Rahul ko 500 udhar likho"* works in English, हिन्दी, ગુજરાતી, or mixed. Hands stay free at the counter.
2. **Vaani does the asking.** **Remind everyone** lines up a polite WhatsApp reminder for every customer who owes, in your words, with the exact amount. Nobody has to make an awkward phone call.
3. **The customer can see and pay.** Every reminder carries a private link to the **customer's own khata**: every entry, the balance, and a **Pay by UPI** button that opens GPay, PhonePe or Paytm with the amount filled in.
4. **Proof when it matters.** For big udhar, the customer confirms in their own voice (*"haan, maine 5000 liye"*). The clip is sealed with a tamper-evident fingerprint and plays back if there's ever a dispute. It's optional, and only above an amount the shop chooses (default ₹1,000), so regular customers don't feel distrusted.
5. **Money first.** The home screen opens on *"To collect: ₹27,500 from 3 customers"*.

**What we measure:** money collected, and days from udhar to payment.

### What it understands

| Say | Vaani |
|---|---|
| "Rahul ko udhar likho" → "5000" → "haan" | Asks for what's missing, reads it back, saves it hands-free |
| "Rahul ko reminder bhejo" / "राहुल को रिमाइंडर भेजो" | A ready-to-send WhatsApp reminder with the khata and UPI link |
| "Sabko yaad dilao" / "બધાને યાદ અપાવો" | Opens **Remind everyone** |
| "Rahul deposited 2000" / "राहुल ने 3000 जमा किए" / "રાહુલે 3000 આપ્યા" | Payment received (also *add money*, *jama*, *ડિપોઝિટ*) |
| "Anjali ne pura hisaab clear kar diya" | Settles her full balance |
| "Who owes me money?" / "किसका कितना बाकी है?" | Everyone who owes, highest first |
| "कल सुबह 10 बजे राहुल से पैसे लेने हैं, याद दिलाना" | At 10 AM it rings, speaks and notifies you, with Call and WhatsApp buttons |
| "Rahul ka saboot sunao" | Plays Rahul's own voice confirmation |
| English said with Hindi selected (Chrome writes "आई वांट टू…") | Understood. Vaani replies in English and switches the app |

## Gemini Live (Native Audio)

VyaparVaani supports two voice engines selectable via the **Live / Fallback** toggle on the Vaani screen:

1. **Talk to Vaani (Live)** — real-time, bidirectional native audio-to-audio using the official `google-genai` SDK and Gemini Live API (`gemini-3.8-live` by default, configurable via `GEMINI_LIVE_MODEL`):
   - **Browser audio pipeline:** an `AudioWorklet` captures microphone audio at 16 kHz Int16 PCM and streams it over an authenticated WebSocket (`/ws/live`) to FastAPI, which proxies it to Gemini Live and streams 24 kHz PCM responses back. `GEMINI_API_KEY` stays strictly server-side.
   - **Natural turn-taking & barge-in:** interrupting Vaani mid-sentence immediately clears the playback queue and processes your correction.
   - **Transaction safety & spoken corrections:** Vaani stages mutations via `propose_udhar` / `propose_payment` / `settle_balance` (amending the pending entry on spoken corrections like *"500... nahi, 5000"*), reads back the balance, and only writes via `confirm_transaction` after confirmation. `undo_last` reverses recent uncommitted-signature entries.
   - **Exceptions & human-in-the-loop:** ambiguous names (e.g. two Rahuls), low-confidence noisy input, duplicate entries within a short window, and unusually large amounts (≥ ₹5,000 by default) are held for clarification or **Owner Approval** on screen, and large udhar triggers the tamper-evident **Customer Voice Proof** flow.
   - **Workflow visibility & metrics:** live transcript, tool call trace, human-intervention badges, per-turn latency (end of speech to first audio back), automation rate, language coverage, and configurable estimated cost per transaction (`/api/live/metrics` and `/#/admin`).
2. **Classic (Fallback)** — the original zero-key Web Speech API + rule-based engine remains available anytime with one tap (or automatically when `GEMINI_API_KEY` is unset).

See [DEMO_SCRIPT.md](DEMO_SCRIPT.md) and `backend/app/scripts/seed_demo_live.py` for the hackathon demo setup.

## For whom

Kirana, cloth, hardware and wholesale shops that give credit, and their customers. The platform is multi-shop:
an **admin console** creates shops and logins. **Each shop's data lives in its own database**, and shopkeepers
log in on their own screen.

## Run it

```bash
docker compose up --build        # → http://localhost:3000   (no .env, no API keys)
```

Development, phone (https) mode, and **GitHub Pages + Render**: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Tests

```bash
cd backend && python -m pytest -q     # 167 tests (157 core + 10 Gemini Live unit/WS tests)
```
The tests cover:
- Collection: UPI settings, optional proof, reminders, and the customer's read-only link
- Conversations in three languages, mixed-language detection, synonyms, reminders
- Voice-signature tamper checks
- Logins and shop isolation
- Gemini Live tool safety, fuzzy/ambiguous regional names, spoken corrections, duplicate & large-amount approvals, metrics, and mocked `/ws/live` relay

CI runs the tests, the web build and the Docker build on every push.

## Tech

React 19 + TypeScript + Tailwind (installable PWA) · AudioWorklet (16 kHz / 24 kHz PCM) + Web Speech API fallback · MediaRecorder · FastAPI · `google-genai` (Gemini Live API) · SQLite (one file per shop) ·
WhatsApp links (`wa.me`) · UPI deep links (`upi://pay`). **Classic fallback needs zero API keys; Live mode uses `GEMINI_API_KEY` server-side.** Details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Honest limitations

- **WhatsApp sends need one tap each.** Fully automatic sending needs the paid WhatsApp Business API.
- **Payments aren't detected automatically.** A UPI payment made through the link isn't seen by the app; the shopkeeper records it ("Rahul ne 500 diye"). Detecting it needs a payment-gateway account.
- **Reminders ring only while the app is open** (on screen or in the background).
- **Live mode needs internet, HTTPS (or localhost) for the mic, and a server-side `GEMINI_API_KEY`.** On poor networks or without a key, switch to **Fallback** mode (whose rule-based engine covers shop vocabulary rather than open chit-chat, and relies on browser Web Speech support).
- **Gemini Live API latency and transcription accuracy depend on network RTT and Google's Live preview/GA model availability**; cost-per-transaction figures in Metrics use token metadata when returned by the API and a configurable baseline assumption (`LIVE_COST_PER_TXN_USD`) otherwise.
- **Voice proof is evidence the shop can play back**, recorded with the customer's spoken consent. It is not a claim of legal enforceability.
