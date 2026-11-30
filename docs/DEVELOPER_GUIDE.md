# Developer guide

Everything a developer needs to run, change, test and ship VyaparVaani. For the design overview read
[ARCHITECTURE.md](ARCHITECTURE.md). For the endpoints, read [API.md](API.md). For hosting, read [DEPLOYMENT.md](DEPLOYMENT.md).

- [1. The 2-minute picture](#1-the-2-minute-picture)
- [2. Run it](#2-run-it)
- [3. Repository map](#3-repository-map)
- [4. How a voice command works](#4-how-a-voice-command-works)
- [5. Common changes, step by step](#5-common-changes-step-by-step)
- [6. Data and multi-shop isolation](#6-data-and-multi-shop-isolation)
- [7. Frontend notes](#7-frontend-notes)
- [8. Tests, benchmark and CI](#8-tests-benchmark-and-ci)
- [9. Configuration](#9-configuration)
- [10. Debugging](#10-debugging)
- [11. Rules we keep](#11-rules-we-keep)
- [12. Known gaps and good next tasks](#12-known-gaps-and-good-next-tasks)

---

## 1. The 2-minute picture

| Part | Tech | Where |
|---|---|---|
| Web app (installable PWA) | React 19, TypeScript, Tailwind v4, Vite | `frontend/` |
| Speech in and out | Browser Web Speech API (`en-IN`, `hi-IN`, `gu-IN`) | `frontend/src/hooks/useVoice.ts` |
| Customer voice proof | MediaRecorder + SHA-256 hash chain | `useRecorder.ts`, `backend/app/services/signatures.py` |
| API server | FastAPI, Python 3.12 | `backend/app/` |
| Language engine | Our own rule-based code (no LLM, no API keys) | `backend/app/services/` |
| Storage | SQLite: `platform.db` + one file per shop | `backend/app/database/` |
| Packaging | One Docker image serving app + API on port 3000 | `Dockerfile`, `docker-compose.yml` |

There are **no secrets and no paid services** in the default path. A fresh clone starts with one command.

## 2. Run it

### Docker (what judges and servers run)

```bash
docker compose up --build
```

Open http://localhost:3000. Logins: shop `nandani` / `nandani@123` or `patel` / `patel@123`; admin `admin` / `admin@123`
at http://localhost:3000/#/admin. Data lives in the `vaani-data` volume; `docker compose down -v` wipes it.

### Local development (hot reload)

```bash
# Terminal 1: API on :8000, data in backend/data/
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn app.main:app --port 8000 --reload
```

```bash
# Terminal 2: web app on :3000, proxies /api to :8000
cd frontend
npm install
npm run dev
```

On Windows, `run_app.bat` starts both.

### On a real phone

The microphone works only on **https** or localhost. Run `npm run phone` in `frontend/` (self-signed https on your
LAN address), open the `https://192.168.x.x:3000` address on the phone and accept the certificate once.
Windows: `start_phone.bat`.

### Starting from a clean demo

Stop the server and delete `backend/data/` (local) or run `docker compose down -v` (Docker). With `SEED_DEMO=true`,
the two demo shops are created again on the next start.

## 3. Repository map

```
backend/
  app/
    main.py                 FastAPI app, CORS, routers, serves frontend/dist in Docker
    config.py               settings from environment variables (all optional)
    security.py             bearer token → user → which shop database this request may open
    database/
      platform.py           shops, users, sessions, share links, password hashing, demo shops
      db.py                 per-shop schema, light migrations, demo data (textile, kirana)
    routers/                HTTP endpoints (auth, admin, voice, khata, signatures, reminders, ...)
    services/
      language.py           detect language, English written in Indic script → English, Devanagari ↔ Gujarati
      indic.py              digits and number words, transliteration, phonetic name matching
      nlp_parser.py         intents and entities, keyword lists at the top
      agent.py              dialogue: follow-ups, pending questions, one _on_<intent> handler per intent
      replies.py            everything Vaani says, en / hi / gu, several phrasings
      when.py               "in 10 minutes", "kal subah 10 baje", "કાલે સાંજે 5 વાગ્યે"
      business_logic.py     runs a confirmed action (writes to the database)
      khata.py              balances, ledger, customer matching
      signatures.py         voice-proof hashing and chain verification
      profile.py            shop settings: UPI ID, when to ask for voice proof
      reminders.py          due reminders for alerts
  tests/                    pytest; conftest.py makes a temp data folder and logs in as the demo shop
  bench/                    48-sentence language benchmark (run_bench.py)
frontend/src/
  App.tsx                   routes (/, #/admin, #/k/<token>), login gate, shop layout
  components/               screens: VoiceAgent, TodayTab, KhataTab, RemindersTab, SettingsTab, AdminApp, ...
  hooks/                    useVoice (speech), useRecorder (voice proof)
  services/                 auth.ts (session, apiFetch), api.ts, admin.ts, collect.ts (reminders, UPI links)
  utils/                    i18n.ts (all UI text), lang.ts, whatsapp.ts, speech.ts, sounds.ts
docs/                       guides (this file, user, admin, architecture, API, deployment, security, context)
submission/                 BUILD 2036 deck
pitch_deck.pdf              Round 2 (Build for Bharat) deck; pitch_deck.html is its source
```

## 4. How a voice command works

```
Phone: speech → text ──POST /api/voice/process {transcript, language, context, client_time}──▶ VoiceAgent.handle
                                                                                               │
  1. language.detect_language    which language was spoken (replies follow it)                │
  2. match_script + latinize     fix the script; English in Devanagari → English               │
  3. indic.normalize_numbers     "पांच हजार", "dedh lakh" → digits                              │
  4. NLPParser.parse             intent + entities (customer, amount, ...)                     │
  5. agent._on_<intent>          fill gaps from context, ask for anything missing,             │
                                 build the read-back and the card                              │
Phone ◀── {intent, extracted_data, confirmation_prompt, spoken_response, context, reply_language}
  "haan" / tap ──POST /api/voice/confirm {interaction_id, confirmed}──▶ business_logic.execute_confirmed_action
```

- **Conversation memory lives on the phone.** The server returns `context` (`last_customer`, `pending`,
  `last_action`, `last_entry`) and the app sends it back next time. The server stays stateless.
- **Nothing that changes money is written in `/process`.** It is written only in `/confirm`.
- For udhar, the confirm result can include a `signature_request`. The app then records the customer and uploads
  the clip to `POST /api/khata/entries/{id}/signature`.

## 5. Common changes, step by step

### Teach Vaani a new way of saying something

1. Write the sentence as a failing test first, for example in `backend/tests/test_conversation.py`.
2. Add the words to the right list at the top of `services/nlp_parser.py` (for example `KHATA_PAYMENT_WORDS`,
   `SEND_REMINDER_WORDS`, `COLLECT_ALL_WORDS`). Add the Roman, Devanagari and Gujarati forms.
3. If a Hindi or Gujarati recogniser writes an English word in its own script ("रिमाइंडर"), add it to `EN_IN_SCRIPT`
   in `services/language.py`.
4. Run `python -m pytest -q` and `python bench/run_bench.py`. Check that nothing else broke.

### Add a new intent

1. Detect it in `NLPParser._detect_intent` and extract its entities.
2. Add a handler `_on_<intent>(cls, cursor, result, text, language, ctx)` in `services/agent.py`. `handle()` finds it
   by name.
3. Add its replies to `services/replies.py` in **en, hi and gu**, and use them with `say("key", language, ...)`.
4. If it changes data, set `confirmation_required` and do the write in `business_logic.execute_confirmed_action`.
5. If the app should show a card, render it in `frontend/src/components/VoiceAgent.tsx`.
6. Add tests in all three languages.

### Add or change app text

All screen text is in `frontend/src/utils/i18n.ts` as `'key': { en, hi, gu }`. Use `useT(language)` in components.
The TypeScript build fails if a key is missing, so always add all three languages.

### Add a column or table

Edit the schema in `database/db.py`. Shops created before your change already have a database file, so add an
`ALTER TABLE ... ADD COLUMN` guarded by a check, like the `reminders.kind` and `reminders.due_at` migrations. Never
assume a column exists in an old shop's file.

### Add an endpoint for shop data

Create or extend a router with `dependencies=[Depends(shop_user)]`, and open the database only through
`get_db_connection()`. Register the router in `main.py`, and document it in [API.md](API.md).

### Add a language

1. Recognition and voice: add the BCP-47 code (for example `mr-IN`) to `LanguageCode`, `LANGS` and `LANG_ORDER` in
   `frontend/src/utils/lang.ts`.
2. UI text: add the language to every entry in `i18n.ts`.
3. Language engine: detection in `language.py`, script and number words in `indic.py`, keyword lists in
   `nlp_parser.py`, replies in `replies.py`.
4. Add the language's examples to the tests and to `bench/sentences.json`.

## 6. Data and multi-shop isolation

- `DATA_DIR/platform.db`: shops, users (PBKDF2-SHA256 passwords), sessions (only SHA-256 of tokens is stored),
  customer share links.
- `DATA_DIR/shops/<shop_id>.db`: that shop's customers, ledger, orders, reminders, voice interactions, voice
  signatures, settings and reminder log.
- `security.shop_user` is an **async** dependency. It resolves the token and puts the shop's database path in a
  `ContextVar`. `get_db_connection()` opens only that path and raises `NoShopSelected` if none is set, so a
  missing check fails closed.
- The admin sees counts per shop (through `shop_context`), never a shop's khata.
- `tests/test_platform.py` proves shops can't read each other's data.
- Backups: copy `DATA_DIR`. One shop = one file, so it can be restored or moved on its own.

## 7. Frontend notes

- **Routes:** `/` shop login and app, `#/admin` admin login and console, `#/k/<token>` the customer's read-only
  khata (no login, `GET /api/public/khata/{token}`).
- **Speech:** `useVoice.ts`. On phones recognition runs with `continuous=false` and restarts for hands-free mode;
  `onNoSpeech` ends the loop when the user is quiet.
- **Collecting:** `services/collect.ts` builds the WhatsApp text (`wa.me`), the customer link and the UPI link
  (`upi://pay?pa=&pn=&am=&cu=INR&tn=`).
- **API address:** same origin by default. Set `VITE_API_BASE` only when the web app and API are hosted apart
  (GitHub Pages + Render). `VITE_HIDE_DEMO=true` hides the demo buttons. `VITE_BASE` sets the Pages sub-path.
- **PWA:** `public/manifest.webmanifest`, icons, and `sw.js` (used for notifications only, no offline cache).

## 8. Tests, benchmark and CI

```bash
cd backend && python -m pytest -q          # 157 tests: language, conversations, collection, logins, isolation
cd backend && python bench/run_bench.py    # 48 new sentences in en / hi / gu / Hinglish
cd frontend && npm run build               # type-check + production build
cd frontend && npm run lint                # oxlint
docker compose build                       # the image judges run
```

- Benchmark first run, without tuning: 73% of sentences fully right, 97% of names, 96% of amounts, about 6 ms per
  sentence. Most misses are "remind" phrasings. Results are written to `bench/results.json`.
- CI (`.github/workflows/ci.yml`) runs pytest, the web build and the Docker build on every push.
  `pages.yml` publishes the web app to GitHub Pages when Pages is set to **GitHub Actions**.

## 9. Configuration

All optional; see `.env.example`.

| Variable | Default | Meaning |
|---|---|---|
| `DATA_DIR` | `data` (`/data` in Docker) | Where `platform.db` and `shops/` live |
| `ADMIN_LOGIN` / `ADMIN_PASSWORD` | `admin` / `admin@123` | First admin account, created on first start only |
| `SEED_DEMO` | `true` | Create the two demo shops |
| `SESSION_DAYS` | `30` | Login lifetime |
| `CORS_ORIGINS` | `*` | Sites allowed to call the API (your Pages URL) |
| `PORT` / `HOST` | `3000` / `0.0.0.0` | Docker server address |
| `VITE_API_BASE`, `VITE_BASE`, `VITE_HIDE_DEMO` | unset | Frontend build options (see section 7) |

Changing `ADMIN_PASSWORD` later has no effect on an existing `platform.db`; change it in the admin console.

## 10. Debugging

| Symptom | Look at |
|---|---|
| A sentence is misunderstood | Call `NLPParser.parse("...")` in a Python shell, then `VoiceAgent.handle` through a test like those in `test_conversation.py` |
| "No shop selected" error | The endpoint opened the database without `shop_user` in its dependencies |
| Mic does nothing on a phone | The page is not on https, or Chrome blocked the microphone |
| Pages site can't log in | `API_BASE_URL` repository variable not set, or `CORS_ORIGINS` on the server doesn't include the Pages URL |
| Hindi/Gujarati shows as boxes in a PDF | Use a font with Devanagari and Gujarati (Noto Sans) when generating documents |

## 11. Rules we keep

- **Money needs a "yes".** Every write that changes a balance goes through a spoken or tapped confirmation.
- **No keys by default.** No paid API, no secret, no account is needed to run the app.
- **Every shop query goes through `get_db_connection()`.**
- **Three languages always.** New replies and new UI text come in en, hi and gu.
- **Test with the real sentence.** A language fix comes with the sentence that failed.

## 12. Known gaps and good next tasks

- "Remind" phrasings in the benchmark (10 of 13 misses), and *"Who has not paid me yet?"*.
- UPI payments aren't detected automatically; the shopkeeper records them. A payment gateway or UPI alerts would fix it.
- WhatsApp sends need one tap each; scheduled sending needs the WhatsApp Business API.
- Reminders ring only while the app is open; push notifications from the server would fix it.
- Customer khata links can be reset through the API (`POST /api/khata/{customer_id}/link?reset=true`) but there is
  no button for it yet.
- Free Render hosting sleeps and its disk isn't permanent; real shops need a paid plan or a persistent disk.
- Speech quality depends on the phone's browser; on-device Indic models (AI4Bharat) or Bhashini are the next step.
