<div align="center">

# 📬 RA Outreach

**An AI pipeline that finds professors worldwide, researches their labs, drafts personalized cold emails with Gemini, and sends them with a human approving every email.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?logo=flask&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini_2.5-Flash_+_Search_Grounding-8E75B2?logo=googlegemini&logoColor=white)
![OpenAlex](https://img.shields.io/badge/OpenAlex-API-E85D2A)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)
![Gmail](https://img.shields.io/badge/Gmail-SMTP-EA4335?logo=gmail&logoColor=white)

<img src="docs/images/review-edit.png" alt="Reviewing an AI-drafted email next to the research Gemini gathered" width="860">

<sub>Reviewing an AI-drafted email next to the research Gemini gathered (demo data)</sub>

</div>

---

## Why

Landing a research-assistant position as an undergrad is a numbers game: you have to find relevant professors, actually read their work, and write each one a specific, non-generic email. Doing that for hundreds of labs by hand takes weeks.

RA Outreach automates the **tedious 95%** (discovery, research, first drafts, scheduling) and keeps a human in the loop for the part that matters: **nothing is sent until you click Approve.**

## The pipeline

```mermaid
flowchart LR
    A["1 · Discover<br/>OpenAlex API<br/>(topics × countries)"] --> B["1.5 · Prioritize<br/>Gemini scores fit 0–100"]
    B --> C["1.6 · Affinity<br/>ordering signal"]
    C --> D["2 · Enrich<br/>Gemini 2.5 Flash +<br/>Google Search grounding<br/>→ email, lab, recent focus"]
    D --> E["3 · Draft<br/>Gemini writes a<br/>personalized email"]
    E --> F{"4 · Review<br/>Flask UI<br/>edit · approve · skip"}
    F -->|approved| G["5 · Send<br/>Gmail SMTP + résumé<br/>daily cap + random delays"]
```

| Stage | What it does |
|---|---|
| **1 · Discover** | Queries the free [OpenAlex](https://openalex.org) scholarly graph for active researchers matching configurable topics (AI, quantum, efficient hardware, med-tech, social impact…) across target countries, de-duplicating by name + institution. |
| **1.5 · Prioritize** | Batches professors to Gemini, which scores research fit 0–100 with a written rationale. Handles rate limits with parsed retry-after back-off. |
| **1.6 · Affinity** | Optional soft ordering signal for shared cultural background; it only affects queue order and never excludes anyone. |
| **2 · Enrich** | Gemini 2.5 Flash with **Google Search grounding** finds the professor's email, lab page, recent focus, and whether they're taking students, and keeps the source links for verification. |
| **3 · Draft** | Generates a concise, specific email grounded in the professor's recent papers and the student's background. |
| **4 · Review** | A clean Flask UI: research notes and sources on the left, an editable draft on the right. Approve, edit, or skip. |
| **5 · Send** | Sends approved emails via Gmail SMTP (App Password) with the résumé attached, under a daily cap with randomized 5–15 min gaps. |

## Screenshots

<table>
  <tr>
    <td><img src="docs/images/dashboard.png" alt="Dashboard"><p align="center"><b>Dashboard</b>: run each stage with one click, live counts & API usage</p></td>
    <td><img src="docs/images/insights.png" alt="Insights"><p align="center"><b>Insights</b>: score distribution, filterable top-professor table</p></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="docs/images/review-queue.png" alt="Review queue" width="60%"><p align="center"><b>Review queue</b>: drafts waiting for approval</p></td>
  </tr>
</table>

<sub>All screenshots use fictional demo data.</sub>

## Engineering highlights

- **Background job runner:** each stage runs in a worker thread with live progress streamed to the UI (`/api/status`), plus a cooperative **stop** button.
- **Quota-aware AI calls:** every Gemini call is logged; the dashboard tracks daily usage per model, and stages back off on 429s using the server's retry hint.
- **Grounded, verifiable output:** Stage 2 stores the search sources behind each fact so the reviewer can check them before sending.
- **Safe sending:** daily send limit, randomized delays, per-email status tracking (draft → approved → sent) and error logging.
- **Config over code:** topics, countries and send limits live in `config.yaml`; secrets live in `.env` and can be set from the Settings page.

## Run it locally

```bash
git clone https://github.com/SA-Ahmed24/ra-outreach.git
cd ra-outreach
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # GOOGLE_API_KEY, GMAIL_ADDRESS, GMAIL_APP_PASSWORD
# edit config.yaml: your name, sender email, résumé filename, topics & countries
python app.py                     # → http://localhost:5001
```

The dashboard shows any setup steps that are still missing. Full walkthrough: **[docs/SETUP.md](docs/SETUP.md)**.

<details>
<summary><b>Project structure</b></summary>

```
ra-outreach/
├── app.py                 # Flask UI + background stage runner + JSON API
├── stage1_discover.py     # OpenAlex discovery
├── stage1b_score.py       # Gemini fit scoring
├── stage1c_affinity.py    # Optional ordering signal
├── stage2_enrich.py       # Gemini + Google Search grounding
├── stage3_draft.py        # Email drafting
├── stage5_send.py         # Gmail SMTP sender
├── lib/                   # db (SQLite), prompts, scrapers, gmail client
├── templates/ · static/   # UI
├── config.yaml            # Topics, countries, limits, sender info
└── docs/                  # Setup guide, project plan, build log, original spec
```

</details>

## Author

**Syed Abdullah Ahmed** · [GitHub @SA-Ahmed24](https://github.com/SA-Ahmed24)
