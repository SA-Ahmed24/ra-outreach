# RA Outreach Pipeline — Setup Guide

A unified web app to discover professors, draft personalized cold emails with AI, review them in a clean UI, and send them via Gmail with your resume attached.

---

## TL;DR — How to run

```bash
cd ~/Desktop/ra-outreach
source venv/bin/activate
python app.py
```

Then open **http://localhost:5001** in your browser.

The dashboard will tell you what setup steps are remaining. Complete them in the **Settings** page, then run each stage with one click.

---

## First-time setup (5 minutes)

You need 4 things before the pipeline can run end-to-end. **No Google Cloud Console, no OAuth — just an App Password.**

> **Stage 1 (discovery) uses [OpenAlex](https://openalex.org), a free academic database. No API key required.**

### 1. Google AI API Key (for Stage 3 — drafting emails)

1. Go to [aistudio.google.com](https://aistudio.google.com/)
2. Sign in with your Google account (your student Google AI Pro key works)
3. Click **Get API key** → **Create API key**
4. Copy the key (starts with `AIza...`)
5. Open the app at http://localhost:5001, go to **Settings**, paste the key, click Save.

### 2. Gmail App Password (for Stage 5 — sending)

The pipeline sends via **Gmail SMTP** using an App Password. No OAuth, no `credentials.json`.

1. **Enable 2-Step Verification** on your Google account if you haven't already:
   - [myaccount.google.com/security](https://myaccount.google.com/security) → 2-Step Verification → Turn on
2. Go to [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
3. Under **App name**, type something like "RA Outreach" → click **Create**
4. Google shows you a **16-character password** (looks like `xxxx xxxx xxxx xxxx`). Copy it.
5. In the app at http://localhost:5001, go to **Settings**:
   - **Gmail Address**: your full Gmail (e.g. `you@gmail.com`)
   - **Gmail App Password**: paste the 16-char password (spaces are fine, they get stripped)
   - Click **Save**

### 3. Your Resume

Save your resume as **`resume.pdf`** in `~/Desktop/ra-outreach/`.

### 4. Sender (From:) Email

In the app's **Settings** page, the **Sender** field controls the **From:** header that recipients see.

- **Easy mode**: leave it blank (or set it to your Gmail address). Recipients see emails from your Gmail.
- **Pro mode**: use a non-Gmail address like a school email (e.g. `you@university.edu`). For this to work without Gmail rewriting the From header, you must:
  1. In Gmail, open Settings → Accounts and Import → **Send mail as** → **Add another email address**
  2. Verify that you own the address (Gmail sends a confirmation code)
  3. Then set that address as the Sender here

This is what lets your cold emails come from your `.edu` instead of your generic Gmail.

---

## Using the app

### Dashboard

The home page shows:
- **Setup status** banner (until all 4 items above are configured)
- **Stats row**: counts at each stage of the pipeline
- **5 pipeline cards**: one per stage, with a Run button

When you click **Run** on any stage:
- A live progress bar appears in that card
- Log messages stream in
- A persistent footer bar shows status across pages
- A **Stop** button replaces Run if you need to bail out

### Pipeline stages

| # | Stage | What it does | When to run |
|---|---|---|---|
| 1 | **Discover** | Searches Semantic Scholar for recent papers in your topic areas, filters by country, adds new professors to the DB | Once a week |
| 2 | **Enrich** | For each new prof, finds their faculty page and extracts email + lab info | After Stage 1 |
| 3 | **Draft** | Uses Gemini AI to write a personalized cold email per prof | After Stage 2 |
| 4 | **Review** | Opens the review UI — approve, skip, or edit each draft | Daily, 10–15 emails per session |
| 5 | **Send** | Sends approved emails via Gmail with your resume attached. Hard cap: 15/day with 5–15 minute random delays | Daily, after Stage 4 |

### Review UI

Click **Open Review** (or the Review nav link) to see all pending drafts. Each draft has:
- Full prof info (name, university, recent papers, faculty page link)
- Editable subject and body
- Three buttons: **Approve & Queue**, **Save Edits**, **Skip**

After approving, you're auto-routed to the next pending draft.

### Settings

The Settings page lets you:
- See setup status at a glance
- Update your Google AI API key
- Update your sender email
- See instructions for the manual file placements (`credentials.json`, `resume.pdf`)

---

## CLI mode (still works)

You can run any stage from the terminal too:

```bash
python stage1_discover.py
python stage2_enrich.py
python stage3_draft.py
python stage5_send.py
```

The web app is the primary interface, but CLI is handy for cron jobs.

---

## Configuration files

- **`config.yaml`** — topics, countries, send limits. Edit by hand if you want different topics.
- **`.env`** — `GOOGLE_API_KEY` (managed by Settings page).
- **`outreach.db`** — SQLite database. Auto-created. Survives restarts.

---

## Topics (default)

Edit `config.yaml` to customize:
- AI: machine learning, deep learning, NLP, AI safety
- Quantum: quantum computing, quantum information, quantum algorithms
- Energy efficiency: energy-efficient hardware, low-power computing, green computing
- Medical tech: medical AI, health informatics, biomedical engineering
- Social impact: AI for social good, ICT4D, computing for social impact

## Regions (default)

Canada, USA, Singapore, Japan, UK, Germany, France, Netherlands, Switzerland.

---

## Troubleshooting

**Browser shows "Access to localhost was denied" / HTTP 403**
This means something else (usually macOS AirPlay Receiver) is sitting on the port. The app uses port **5001** by default to avoid this. If you still see 403, run:
```bash
lsof -ti:5001
```
If anything is listed, kill it: `lsof -ti:5001 | xargs kill -9`. Then restart `python app.py`.

**To use a different port** (e.g., if 5001 is also taken):
```bash
PORT=8080 python app.py
```

**"Address already in use" when starting the app**
A previous instance is still running. Find and kill it:
```bash
lsof -ti:5001 | xargs kill -9
```

**Stage 3 fails with API error**
Make sure `GOOGLE_API_KEY` is set in Settings. The Gemini API has a free tier — your student Google AI Pro subscription is more than enough.

**Stage 5 fails with "Username and Password not accepted"**
- Confirm 2-Step Verification is enabled on your Google account
- Confirm you're using an **App Password**, not your regular Google password
- Generate a fresh one at [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) and re-enter in Settings
- The password is exactly 16 characters; spaces don't matter

**Recipients see emails from `<my Gmail>` instead of my school address**
Your school address isn't set up as a Send-As alias in Gmail yet. In Gmail: Settings → Accounts and Import → Send mail as → Add another email address → verify ownership. Once verified, the From: header will be respected.

**Werkzeug warns about development server**
That warning is fine — the app is meant for local use only. Don't expose it to the internet.

---

## Daily workflow

1. **Once a week** (Monday morning, ~5 min):
   - Click **Run Stage 1** — adds 30–50 new profs
   - Click **Run Stage 2** when 1 finishes — fills in emails
   - Click **Run Stage 3** when 2 finishes — drafts emails

2. **Daily** (10–15 min):
   - Open Review → approve 10–15 drafts
   - Click **Run Stage 5** → sends the queue with random 5–15 min delays

That's it. One button per email — Approve.
