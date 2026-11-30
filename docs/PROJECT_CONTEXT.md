# Project context

The whole story of VyaparVaani in one place: what it is, why it is built this way, where it is submitted, and
what is left. Read this first if you are new to the project or picking it up later.

*Last updated: 30 Nov 2026 (Round 2 submission day).*

---

## 1. In one paragraph

**VyaparVaani ("Vaani collects your udhar")** is a voice munim for Indian shops. The shopkeeper speaks the khata in
English, Hindi, Gujarati or a mix (*"Rahul ko 5000 udhar likho"*). Vaani reads it back and saves it on "haan". Then
she does the asking: **Remind everyone** sends each customer who owes a polite WhatsApp message with the exact
amount and a private link to their own khata, where they can **pay by UPI**. For big udhar, the customer confirms
in their own voice, sealed with a hash chain, so *"maine kab liya?"* disputes end. It runs on the phone the shop
already has, with **no paid AI and no API keys**, and one Docker command starts it.

## 2. The problem we chose

Shops give udhar (credit) to keep customers. **Collecting it is where they lose money**:
- Kirana stores in Punjab: most run on credit, and recovering it is a key problem (IOSR-JBM).
- 550 retailers in Chennai: most suffered bad debts (IJAR 2017).
- Shop credit runs on trust and relationships (LBS working paper). Asking for money feels like risking the
  relationship (AMAR 2025, small grocery stores).

So money stays stuck for weeks, entries are forgotten, and when the shopkeeper finally asks, the customer disputes
it. Full sources are in the [README](../README.md).

**What we measure:** money collected, and days from udhar to payment.

## 3. Who it is for

- **Shop owner:** kirana, cloth, hardware or wholesale; often 40–55, fluent in Gujarati or Hindi, uses WhatsApp
  daily, avoids typing; 20–200 regular udhar customers.
- **The customer:** gets reminders and a khata link on WhatsApp, pays by UPI, confirms big udhar by voice. Needs no
  app and no login.
- **Platform admin:** creates shops and logins, resets passwords, pauses shops.
- **First market (plan):** Gujarat textile and kirana markets (Surat, Ahmedabad, Rajkot), then the Hindi belt.

## 4. How it evolved

| Stage | What changed | Why |
|---|---|---|
| 1. Voice khata | Udhar by voice, customer voice confirmation | The first idea: hands-free bookkeeping plus proof |
| 2. Human-like voice agent | Rebuilt on `main` as "Vaani": conversation memory, follow-ups, hands-free mic, en/hi/gu, voice signatures with a hash chain | To feel like talking to a person and stand out as voice-first |
| 3. Platform | Admin console, one database per shop, logins, mixed-language auto-switch, GitHub Pages deploy, full docs | To make it a real multi-shop product |
| 4. UI clean-up | Separate shop and admin logins, no language buttons or server box on login | Feedback: the login was confusing (UI-only round) |
| 5. "Vaani collects your udhar" | Money-first home, Remind everyone, customer khata link, Pay by UPI, optional proof above an amount | The real pain is collecting, not recording. The shopkeeper enters their own UPI ID |

A separate static prototype ("Vyapar Vani", multi-agent with GST bills) was briefly built on a `hackathon` branch
for BUILD 2036. The team decided to **submit this main-branch app to both hackathons**, and that branch was
deleted.

## 5. Key decisions

| Decision | Reason |
|---|---|
| Rule-based language engine, no LLM | No keys and ₹0 per message (a Round 2 rule: the app must start without secret keys). Predictable for money. About 6 ms per sentence. |
| Browser speech (Web Speech API) | Free, already on Android, supports hi-IN and gu-IN. Typing is the fallback. |
| Read back + "haan" before any money write | Speech recognition makes mistakes; the shopkeeper stays in control. |
| One SQLite file per shop | Strong, simple isolation; easy backup and deletion of one shop. |
| Voice proof optional, default only above ₹1,000 | Asking regular customers to "sign" every small udhar feels like distrust. |
| WhatsApp links (`wa.me`) and UPI deep links (`upi://pay`) | Free rails every shop and customer already uses; no gateway or paid API needed. |
| The shopkeeper enters their own UPI ID | Payments go straight to the shop; we never touch money. |
| Docker, one port | Judges and shops start everything with one command. |

## 6. Hackathons

### Build for Bharat, Round 2 (27–30 Nov 2026)

- **Deadline:** 30 Nov, 11:59 pm. One submission only. Links must stay public and working until **2 Dec**.
- **Required:** public GitHub repo with a Docker setup (one command), a YouTube demo of 3 minutes or less, and a
  pitch-deck PDF covering the problem, users, dependencies and launch plan. Live link optional (small bonus).
  The app must start without secret keys; `.env.example` is provided and no `.env` is needed.
- **Form answers:**

| Field | Answer |
|---|---|
| This build is | An extension of the Round 1 idea (voice khata) |
| Project name | VyaparVaani |
| Theme | Livelihoods and small business |
| State | The team's home state (the deck's first market is Gujarat) |
| GitHub | https://github.com/NandaniRamoliya/vyapar-vaani |
| Pitch deck | [`pitch_deck.pdf`](../pitch_deck.pdf) (6 pages; problem p2, solution p3, users p4, dependencies p5, launch p6) |
| Live link | https://vyapar-vaani-u86q.onrender.com |
| YouTube demo | Recorded; uploading as Unlisted. Paste the `youtu.be` link once it plays in incognito. Title, description, tags and thumbnail: [`submission/youtube/`](../submission/youtube/README.md) |

### BUILD 2036 (TiE Global Summit 2026 Indore, on Hack2skill)

- **Track:** The Rise of New India.
- **Deck:** [`submission/VyaparVaani_Build2036_Deck.pdf`](../submission/VyaparVaani_Build2036_Deck.pdf), 15 slides
  on the BUILD 2036 template; team leader Nandani Ramoliya; live demo link on slide 13 is the Render URL.
- **Still to add:** the demo video link on slide 13 (same video as Round 2).
- **If selected for the Top 10 (around 5 Dec):** visit 3–5 real shops, collect feedback and a letter of intent,
  use their real sentences as a new test set, practise a 3-minute pitch with a recorded backup.

**Same project, two events:** check both rulebooks allow it, and say honestly in each what was built before and
what was built during that event.

### Demo video (recorded 30 Nov; this was the plan)

1. Problem (20 s): udhar is easy to give and awkward to collect.
2. Log in on the Render link with **Kirana store**; the home screen shows "To collect ₹…".
3. Speak: *"Rahul ko 5000 udhar likho"* → read-back → *"haan"*. One sentence in Hindi or Gujarati.
4. **Remind everyone** → send one WhatsApp reminder → open the customer link → **Pay by UPI**.
5. Voice proof: record *"haan, maine 5000 liye"*, then *"Rahul ka saboot sunao"*.
6. Close: no API keys, one Docker command, a database per shop, three languages.

Open the Render link a minute before recording: the free server sleeps after 15 minutes without use.

## 7. Where things are

| What | Where |
|---|---|
| Code | https://github.com/NandaniRamoliya/vyapar-vaani, branch `main` (what judges test) |
| Working branch | `claude/dreamy-goldberg-4xcqlb`: these docs, the BUILD 2036 deck, the benchmark, README live link. To be merged into `main`, then deleted |
| Live app | https://vyapar-vaani-u86q.onrender.com (Render, free plan, Docker) |
| GitHub Pages | https://nandaniramoliya.github.io/vyapar-vaani/ works only after Settings → Pages → Source is **GitHub Actions** and the `API_BASE_URL` repository variable points to the Render URL |
| Demo logins | Shop `nandani` / `nandani@123` (cloth), `patel` / `patel@123` (kirana); admin `admin` / `admin@123` at `/#/admin`. On Render the admin password is whatever `ADMIN_PASSWORD` is set to there |
| YouTube kit | [`submission/youtube/`](../submission/youtube/README.md): title, description, tags, thumbnail |
| Guides | [User](USER_GUIDE.md) · [Admin](ADMIN_GUIDE.md) · [Developer](DEVELOPER_GUIDE.md) · [Architecture](ARCHITECTURE.md) · [API](API.md) · [Deployment](DEPLOYMENT.md) · [Security](SECURITY.md) |

## 8. Current state

**Works today:** voice khata in en/hi/gu and mixed; follow-ups and read-back; Remind everyone; customer khata link
with Pay by UPI; optional voice proof with tamper check; reminders that ring; orders and bills; undo; multi-shop
with admin; installable app; Docker; CI.

**Numbers:**
- 157 automated tests pass.
- Language benchmark, 48 new sentences, first run without tuning: 73% fully right, 97% names, 96% amounts.
- About 6 ms per sentence; web app about 134 KB gzipped; ₹0 per message.

**Honest limits:**
- WhatsApp sends need one tap each.
- UPI payments aren't detected automatically.
- Reminders ring only while the app is open.
- The language engine covers shop vocabulary, not open chat.
- Speech quality depends on the phone's browser.
- Voice proof is evidence the shop can play back, not a legal claim.
- The free Render plan sleeps and can lose data on restart.

## 9. To do

**Round 2 checklist status (30 Nov):**

| Item | Status |
|---|---|
| Public GitHub repo, Docker one-command start, no secret keys | ✅ Done (`main`) |
| Pitch deck PDF (`pitch_deck.pdf`) | ✅ Ready |
| Live link (Render) | ✅ Deployed; check on a phone before submitting |
| YouTube demo | ⏳ Uploading; link pending |
| Form submitted | ⬜ After the video link works |

**Before the Round 2 deadline (30 Nov, 11:59 pm):**
1. ~~Record the demo video~~ (done). ~~YouTube title, description, tags, thumbnail~~ (done, in `submission/youtube/`).
   Finish the upload: Video elements → Next, Checks → Next, Visibility → **Unlisted** → Save; keep the tab open
   until it completes, then test the link in an incognito window.
2. Open the Render link on a phone: the app loads, **Kirana store** logs in, the admin login works.
3. Submit the form with the answers above.

**Housekeeping:**
- Merge the working branch into `main`, then delete it, so the repo has one branch.
- Set GitHub Pages to GitHub Actions, or rely on the Render link only.
- Add the video link to the BUILD 2036 deck (slide 13), the README, `submission/youtube/README.md` and this file.

**Next for the product:**
- Fix the "remind" phrasings found by the benchmark.
- Scheduled reminders (WhatsApp Business API) and automatic payment matching (UPI alerts or a gateway).
- Server push for reminders; a button to reset a customer's link.
- On-device Indic speech or Bhashini; more languages (Marathi, Tamil); a pilot with 10 real shops.
