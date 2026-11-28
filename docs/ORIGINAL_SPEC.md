# Claude Code Prompt — RA Outreach Pipeline

Copy everything below the line into Claude Code. Open it in an empty folder named `ra-outreach/` first.

---

I want you to build a Python-based professor outreach automation pipeline. Build it in stages, run it as you go, and ask me to test each stage before moving on. Do not try to build everything in one shot.

## Project goal

A semi-automated tool that finds professors globally working on topics I care about, drafts personalized cold emails using the Google Gemini API, lets me review them in a local web UI, and sends them via the Gmail API with my resume attached. I push one button per email — Approve — and the AI handles everything else.

## Project structure to create

```
ra-outreach/
├── .env
├── config.yaml
├── resume.pdf                  # I'll add this manually
├── outreach.db                 # SQLite, created on first run
├── credentials.json            # I'll add this from Google Cloud Console
├── requirements.txt
├── stage1_discover.py
├── stage2_enrich.py
├── stage3_draft.py
├── stage4_review.py
├── stage5_send.py
├── lib/
│   ├── __init__.py
│   ├── db.py
│   ├── prompts.py
│   ├── scrapers.py
│   └── gmail_client.py
└── templates/
    └── review.html
```

## My profile (use everywhere relevant)

- Name: Abd
- Status: 3rd-year Computer Science student
- Background: full-stack SWE + DevOps experience
- Past internships: Ontario Ministry of Transportation (DataOps/DevOps team), AI/blockchain startup
- Goal: Summer 2026 research assistant position, paid or unpaid, in-person or remote
- Eager to learn and grow technical skills under researchers doing meaningful work

## Topics I want to target

Build the search query map for these five areas:

1. **AI / ML** — "machine learning", "deep learning", "NLP", "AI safety", "computer vision"
2. **Quantum** — "quantum computing", "quantum information", "quantum algorithms"
3. **Energy-efficient hardware/software** — "energy-efficient hardware", "low-power computing", "green computing", "sustainable computing"
4. **Tech in medicine** — "medical AI", "health informatics", "biomedical engineering", "clinical NLP"
5. **Tech for social impact** — "ICT4D", "AI for social good", "computing for social impact"

## Regions to target

Canada, USA, Singapore, Japan, UK, Germany, France, Netherlands, Switzerland. Filter Semantic Scholar results by author affiliation country.

## Stage-by-stage requirements

### Stage 1: Discovery (`stage1_discover.py`)

- Use the Semantic Scholar Graph API (free, no key required: `api.semanticscholar.org`)
- For each topic in `config.yaml`, search for recent papers (last 2 years), pull author info
- Filter authors by affiliation country
- Deduplicate against existing `professors` table in SQLite
- Insert new profs with: name, university, country, research_area, faculty_url (best guess), recent_papers (JSON list of 2-3 paper titles)
- Print a summary: "Added 23 new profs across 5 topics"
- Rate-limit API calls (Semantic Scholar allows 100/5min unauthenticated)

### Stage 2: Enrichment (`stage2_enrich.py`)

- For each prof in DB without an email, try to find their faculty page
- Strategy: Google search `"{prof_name}" "{university}" faculty` using a simple search wrapper, OR try direct URL patterns for major universities
- Scrape the faculty page with `requests` + `BeautifulSoup`. Fall back to `playwright` if the page is JS-heavy
- Extract: email address (regex for `[\w.-]+@[\w.-]+`), lab description (first paragraph or "Research Interests" section)
- Update the prof row. Mark as `enrichment_failed` if no email found after retries
- Be polite: 2-3 second delay between requests, real User-Agent header

### Stage 3: Draft emails (`stage3_draft.py`)

For every prof with status `enriched` and no draft yet, call the Google Gemini API to generate a personalized email.

Use the `google-generativeai` Python library. Authenticate using the `GOOGLE_API_KEY` from `.env`. Use model `gemini-1.5-pro`.

```python
import google.generativeai as genai
import os

genai.configure(api_key=os.getenv("GOOGLE_API_KEY"))
model = genai.GenerativeModel("gemini-1.5-pro")

response = model.generate_content(prompt)
raw = response.text.strip()
# Strip markdown fences if Gemini adds them
if raw.startswith("```"):
    raw = raw.split("```")[1]
    if raw.startswith("json"):
        raw = raw[4:]
data = json.loads(raw.strip())
```

Use this exact prompt template in `lib/prompts.py`:

```python
EMAIL_PROMPT = """You are writing a cold email from Abd, a third-year CS student, to Professor {name} at {university}. The email requests a summer 2026 research assistant position.

ABOUT ABD (weave in naturally, do not list as bullet points):
- Third-year Computer Science student
- Full-stack SWE and DevOps experience
- Past internships: Ontario Ministry of Transportation (DataOps/DevOps), AI/blockchain startup
- Eager to keep learning and grow his technical skills

PROFESSOR'S RESEARCH:
- Area: {research_area}
- Recent papers: {recent_papers}
- Lab description: {lab_blurb}

{quantum_hook}

REQUIREMENTS:
- 120-160 words total in the body
- Subject: specific and concrete (not "Research opportunity inquiry"). Reference their work.
- Open with ONE specific observation about their recent work — a real reaction, not flattery
- One short paragraph on Abd's relevant background
- Closing: brief mention that his resume is attached, request consideration for a summer 2026 RA role, mention flexibility (paid/unpaid, in-person/remote)
- Tone: respectful, curious, direct. NOT sycophantic.
- Banned phrases: "I am writing to express", "passionate about", "leverage", "synergy", "I hope this email finds you well"
- No em dashes
- Sign off: "Best,\nAbd"

Return ONLY valid JSON, no markdown fences:
{{"subject": "...", "body": "..."}}"""
```

The quantum hook should ONLY be injected when `research_area == "quantum"`:

```python
QUANTUM_HOOK = """SPECIAL CONTEXT (this prof works on quantum):
Abd genuinely believes quantum is the next foundational shift, comparable to where AI was a decade ago. He has spoken with consultants from the Big 4 about emerging tech roadmaps, and that has reinforced his view. Weave this in naturally — once, briefly — to show authentic motivation, not as a pitch."""
```

For all other areas, set `quantum_hook = ""`.

Parse the JSON response, store subject + body in `emails` table with status `draft`.

### Stage 4: Review UI (`stage4_review.py`)

Single Flask app, runs on `http://localhost:5000`.

- Home page: list of pending drafts with prof name, university, research area
- Click a prof → review page showing:
  - Prof info card (name, uni, country, recent papers, faculty URL link)
  - Editable subject line
  - Editable email body (textarea, monospace, 600px tall)
  - Three buttons: **Approve & Queue**, **Skip**, **Save Edits (still pending)**
- After Approve, redirect to next pending draft automatically
- Show progress: "12 of 47 reviewed today"
- Plain HTML, minimal CSS, no JS frameworks

### Stage 5: Send (`stage5_send.py`)

- Authenticate with Gmail API using OAuth (`credentials.json` → `token.json` flow). Use scope `https://www.googleapis.com/auth/gmail.send`.
- Pull all emails with status `approved`
- For each: build a MIME message with `resume.pdf` attached, send via Gmail API, store the returned `thread_id`
- **Rate limit: max 15 sends per run, random 5-15 minute delays between sends** — this is critical, do not skip
- Update status to `sent`, log `sent_at` timestamp
- On any send failure, log the error to a `send_errors.log` file and move on to the next email

## Configuration files

### `config.yaml`

```yaml
topics:
  AI: ["machine learning", "deep learning", "NLP", "AI safety"]
  quantum: ["quantum computing", "quantum information", "quantum algorithms"]
  efficiency: ["energy-efficient hardware", "low-power computing", "green computing"]
  med_tech: ["medical AI", "health informatics", "biomedical engineering"]
  social_impact: ["AI for social good", "ICT4D", "computing for social impact"]

countries:
  - Canada
  - USA
  - Singapore
  - Japan
  - UK
  - Germany
  - France
  - Netherlands
  - Switzerland

send_limits:
  max_per_day: 15
  min_delay_seconds: 300
  max_delay_seconds: 900

resume_path: resume.pdf
my_name: Abd
sender_email: ""    # I'll fill this in
```

### `.env`

```
GOOGLE_API_KEY=
```

### `requirements.txt`

```
google-generativeai
requests
beautifulsoup4
playwright
flask
google-auth
google-auth-oauthlib
google-api-python-client
python-dotenv
pyyaml
```

## How I want you to work

1. Build Stage 1 first. Show me the code. Wait for me to run it and confirm it found professors.
2. Then Stage 2. Run it on a few profs and show me what got scraped. Don't proceed until enrichment works.
3. Then Stage 3. Generate ONE draft email so I can sanity-check the tone and format before generating dozens.
4. Then Stage 4. Spin up the Flask app, walk me through the UI.
5. Then Stage 5. Walk me through the Gmail OAuth setup carefully — that's the trickiest part.
6. After every stage, give me one or two example commands to run, and tell me what to expect.

Start now with Stage 1. Create the project structure, write `lib/db.py` and `stage1_discover.py`, and tell me how to run it.
