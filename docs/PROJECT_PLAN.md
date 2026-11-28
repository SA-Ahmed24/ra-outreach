# RA Outreach Automation — Project Plan

## What you're building

A semi-automated pipeline that finds professors worldwide working on topics you care about, drafts personalized cold emails using AI, lets you review them in a simple UI, and sends them via Gmail with your resume attached.

You only push one button per email: **Approve**.

---

## Tech stack

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.10+ | Best ecosystem for scraping + APIs |
| Prof discovery | Semantic Scholar API | Free, no key, covers global academia |
| Web scraping | `requests` + `BeautifulSoup4` (fallback: `playwright`) | Faculty page enrichment |
| AI email writing | Google Gemini API (`gemini-1.5-pro`) | Free via Google AI Pro student subscription |
| Review UI | Flask + plain HTML | Runs locally, takes 1 file |
| Sending | Gmail API via `google-auth` + `google-api-python-client` | OAuth, attaches resume, threads tracked |
| Storage | SQLite (single `outreach.db` file) | Zero setup, full audit trail |
| Config | `.env` file + `config.yaml` | Keep secrets out of code |

---

## Project structure

```
ra-outreach/
├── .env                       # GOOGLE_API_KEY, Gmail OAuth creds path
├── config.yaml                # topics, regions, your bio, send limits
├── resume.pdf                 # your resume — attached to every email
├── outreach.db                # SQLite — profs, drafts, sent log
├── credentials.json           # Gmail OAuth (from Google Cloud Console)
├── token.json                 # auto-generated after first OAuth
├── requirements.txt
│
├── stage1_discover.py         # find profs by topic + region
├── stage2_enrich.py           # scrape faculty pages for emails + recent work
├── stage3_draft.py            # Gemini API generates personalized emails
├── stage4_review.py           # Flask app — http://localhost:5000
├── stage5_send.py             # Gmail API send + log
│
├── lib/
│   ├── db.py                  # SQLite helpers
│   ├── prompts.py             # Gemini prompt templates
│   ├── scrapers.py            # university-specific scrapers
│   └── gmail_client.py        # OAuth + send + attach
│
└── templates/
    └── review.html            # the approval UI
```

---

## Database schema (SQLite)

```sql
CREATE TABLE professors (
  id INTEGER PRIMARY KEY,
  name TEXT, email TEXT, university TEXT, country TEXT,
  research_area TEXT,           -- AI / quantum / efficiency / med-tech / social-impact
  recent_papers TEXT,           -- JSON list
  faculty_url TEXT,
  discovered_at TIMESTAMP
);

CREATE TABLE emails (
  id INTEGER PRIMARY KEY,
  prof_id INTEGER REFERENCES professors(id),
  subject TEXT, body TEXT,
  status TEXT,                  -- draft / approved / sent / skipped / replied
  drafted_at TIMESTAMP,
  sent_at TIMESTAMP,
  gmail_thread_id TEXT
);
```

---

## Topic → search query map

| Your interest | Semantic Scholar query |
|---|---|
| AI | "machine learning", "deep learning", "AI safety", "NLP" |
| Quantum | "quantum computing", "quantum information", "quantum algorithms" |
| Energy efficiency | "energy-efficient hardware", "low-power computing", "green computing" |
| Tech in medicine | "medical AI", "health informatics", "biomedical engineering" |
| Tech for social good | "ICT4D", "computing for social good", "AI for social impact" |

## Region filter

Filter prof affiliation by country: Canada, USA, Singapore, Japan, UK, Germany, France, Netherlands, Switzerland.

---

## Your "About Me" snippet (used in every email)

> *I'm a third-year Computer Science student with full-stack SWE and DevOps experience, including internships at the Ontario Ministry of Transportation and an AI/blockchain startup. I'm eager to keep learning and grow my technical skills under researchers doing meaningful work.*

## Quantum-specific hook (only injected if prof's research area = quantum)

> *I'm especially drawn to quantum because I genuinely believe it's the next AI — the next foundational shift. Conversations with consultants from the Big 4 about emerging tech roadmaps have only sharpened that view, and I'd love to start building real exposure to the field now rather than later.*

---

## The Gemini prompt template (used in Stage 3)

```
You are writing a cold email from Abd, a third-year CS student, to Professor {name}
at {university}. The email requests a summer 2026 research assistant position.

ABOUT ABD (use naturally, do not list verbatim):
- 3rd-year Computer Science student
- Full-stack SWE + DevOps experience
- Past internships: Ontario Ministry of Transportation, AI/blockchain startup
- Eager to learn and grow technical skills

PROFESSOR'S RESEARCH:
- Area: {research_area}
- Recent papers: {recent_papers}
- Lab focus (from faculty page): {lab_blurb}

{quantum_hook_if_applicable}

REQUIREMENTS:
- 120-160 words total
- Subject line: specific, not generic ("Summer 2026 RA — interest in your work on X")
- Open with ONE specific thing from their recent work — not flattery, an actual observation
- One short paragraph on Abd's relevant background
- Closing ask: brief mention that resume is attached, and request to be considered
  for a summer RA role (paid or unpaid, in-person or remote — flexible)
- Tone: respectful, curious, NOT sycophantic. No "I am writing to express..."
- No em dashes, no buzzwords ("synergy", "passionate", "leverage")
- Sign off: "Best, Abd"

Output format (JSON):
{"subject": "...", "body": "..."}
```

---

## Sending strategy (don't get flagged as spam)

- **Max 15 emails/day** — Gmail flags new senders past ~20-25
- **Spread across the day** — random 5-15 min delays between sends
- **Plain text body** (no HTML, no tracking pixels — academics hate those)
- **Resume as PDF attachment** — `Abd_LastName_Resume.pdf`
- **Real Gmail account** — not a Google Workspace alias
- **Warm up the address** — send to friends/yourself for a week before bulk sending
- **Track replies** — Stage 5 polls for replies daily and updates DB status

---

## Workflow (your day-to-day)

1. **Once a week:** Run `python stage1_discover.py` — adds ~30-50 new profs to DB
2. **Same session:** Run `python stage2_enrich.py` — fills in emails + lab info
3. **Same session:** Run `python stage3_draft.py` — Gemini drafts emails for new profs
4. **Daily:** Open `http://localhost:5000` (run `python stage4_review.py`), approve 10-15
5. **Daily:** `python stage5_send.py` sends approved batch with resume attached
6. **Weekly:** Check `outreach.db` for replies, follow up where warranted

---

## What you'll need before starting

1. **Google AI API key** — aistudio.google.com → your student Google AI Pro key works here → copy the API key
2. **Gmail OAuth credentials** — Google Cloud Console → enable Gmail API → download `credentials.json`
3. **Your resume as `resume.pdf`** in the project root
4. **A throwaway-ish Gmail** for outreach (or your main one if comfortable)
5. **Claude Code installed** — `npm install -g @anthropic-ai/claude-code`

---

## Cost estimate

- Gemini API: free (covered by your Google AI Pro student subscription)
- Gmail API: free
- Semantic Scholar: free
- Total: $0

---

## Build estimate

- Stages 1-2 (discovery + enrichment): 1 Claude Code session, ~45 min
- Stage 3 (Claude drafting): 30 min
- Stage 4 (Flask review UI): 30 min
- Stage 5 (Gmail send): 45 min (OAuth setup is the slow part)
- Testing end-to-end: 30 min

**Total: one focused afternoon.**
