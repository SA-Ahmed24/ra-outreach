# Build Progress Tracker

## Status: Stage 2 rewritten, all features verified

## Pipeline overview
```
Stage 1   Discover (OpenAlex, free)
Stage 1.5 Prioritize (Gemini scoring, 0-100)
Stage 1.6 Affinity Check (Muslim background heuristic)
Stage 2   Enrich (Gemini 2.5 Flash + Google Search grounding)  ← REWRITTEN
Stage 3   Draft (Gemini emails)
Stage 4   Review (Flask UI with sources sidebar)               ← UPGRADED
Stage 5   Send (Gmail SMTP, 15/day)
```

## Current DB state (snapshot before this turn's changes)
- 3,257 profs discovered
- 3,257 scored (all)
- 3,257 affinity-checked (all)
- 290 high-affinity profs (likely Muslim, score >= 50)
- 0 enrichment_failed (the 11 failures were reset to 'discovered')
- 3 enriched (just for testing — Abdullah Al Masum, Abdulhakeem Olorukooba, Ayesha Siddique)
- 0 emails drafted/sent

## Phase 5 — Stage 2 rewrite (DONE this turn)

### The bug
Old `stage2_enrich.py` scraped Google HTML for faculty pages → constantly returned
"No faculty page found" because Google blocks/throttles non-API HTML scraping.

### The fix
Replaced with **Gemini 2.5 Flash + Google Search grounding** (new `google-genai` SDK).
For each prof, Gemini does live Google searches and returns structured JSON with
email, faculty_url, lab_description, recent_focus, taking_students, source citations.

### Ordering changes
`get_professors_needing_enrichment()` and `get_professors_needing_drafts()` now order by:
1. `affinity_score >= 50` first (Muslim profs)
2. `affinity_score DESC` within group
3. `score DESC` as tiebreaker
4. `id ASC` stable

So all 290 likely-Muslim profs get enriched + drafted FIRST, best-fit to worst, then everyone else.

### Resumability
- Stage 2 query now picks up `status IN ('discovered', 'enrichment_failed')` so failures are auto-retried
- Plus on every run, calls `reset_failed_enrichments()` upfront which resets all `enrichment_failed → discovered`
- 429 rate-limit errors retry the SAME prof (don't lose data)
- Stop button responsive within ~1 second (chunked sleep + stop_check between profs)

### Source links + research notes
- New columns: `source_links` (JSON array of {title, uri}) and `research_notes` (JSON dict)
- Saved per prof during Stage 2
- Surface in review UI sidebar with clickable links

### Mobile access
- App now binds to `0.0.0.0` instead of `127.0.0.1`
- On startup, prints both `http://localhost:5001` and `http://<LAN-IP>:5001`
- Phone on same wifi can use the LAN IP

### Email validation
- Gemini sometimes hedges with "verified at westcliff.edu" instead of returning a clean email
- Now we regex-validate email format before saving — invalid → null

## Files changed this turn
- `lib/db.py` — added `source_links` + `research_notes` columns; new `reset_failed_enrichments()`; updated `update_professor_email()` signature; updated 3 join queries to include the new columns + scoring fields
- `stage2_enrich.py` — complete rewrite (Gemini grounding, 429 retry, chunked stop, email validation, Muslim-first via DB ordering)
- `templates/review_edit.html` — added sidebar sections: Match Signals, Research Notes, Sources
- `app.py` — registered `from_json` Jinja filter, bind to 0.0.0.0, print LAN IP
- `static/style.css` — styles for source-list, research-detail, match-signals, counter-pill
- `requirements.txt` — added `google-genai` (the new SDK; old `google-generativeai` kept for stage1b/1c/3)

## How to run (now)
```bash
cd ~/Desktop/ra-outreach
source venv/bin/activate
python app.py
```
Then on your phone (same wifi): http://10.10.12.93:5001  (or whatever IP it prints)

## Cost expectations for full Stage 2 run
- 3,257 profs × 1 grounded Gemini call each
- gemini-2.5-flash with Google Search grounding ≈ $0.04 per request
- Estimated total: ~$130 (well within your $300 budget)
- Walltime: ~24 sec/prof × 3,257 = ~21 hours
- Run it overnight; resume any time

## What to do next
1. `python app.py` and open the URL on your laptop or phone
2. Click **Run Stage 2** on the dashboard — it'll start enriching the top-affinity Muslim profs first
3. Watch the live log; stop and resume any time
4. Once you have ~50-100 enriched, click **Run Stage 3** to draft emails
5. Open Review — each card shows match badges, research notes, and clickable sources
6. Approve a batch, then **Run Stage 5** to send

## Resume instructions for Claude
If hit token limit, tell Claude: "Read BUILD_PROGRESS.md and continue."
