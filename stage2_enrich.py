"""Stage 2 — Enrich each professor with Gemini 2.5 Flash + Google Search grounding.

For every prof needing enrichment (in Muslim-first, score-ordered priority),
ask Gemini to find their email, faculty page, lab description, and recent
research focus by doing live Google searches. Save the citations as source
links so we can show them in the review UI.

Resumable: rerunning continues from where it left off (any prof still in
'discovered' or 'enrichment_failed' status). Failed profs are retried.
"""

import json
import os
import re
import time

from dotenv import load_dotenv
from google import genai
from google.genai import types

from lib.db import (
    get_professors_needing_enrichment,
    init_db,
    log_api_call,
    mark_enrichment_failed,
    reset_failed_enrichments,
    update_professor_email,
)

load_dotenv()

MODEL_NAME = "gemini-2.5-flash"
SLEEP_BETWEEN_PROFS = 2  # Polite delay; well under any rate limit
MAX_RETRIES = 3
RETRY_BASE_WAIT = 30


def _default_progress(text, level="info", data=None):
    print(text)


def _sleep_with_stop_check(seconds, stop_check):
    """Sleep in 1-second chunks so stop_check fires within ~1 second."""
    end = time.time() + seconds
    while time.time() < end:
        if stop_check and stop_check():
            return True
        time.sleep(min(1.0, end - time.time()))
    return False


def _is_rate_limit(exc):
    msg = str(exc).lower()
    return "429" in msg or "quota" in msg or "resource_exhausted" in msg


def _extract_retry_delay(exc):
    msg = str(exc)
    m = re.search(r"retry_delay\s*\{[^}]*seconds:\s*(\d+)", msg)
    if m:
        return float(m.group(1))
    m = re.search(r"retry in (\d+(?:\.\d+)?)s", msg, re.IGNORECASE)
    if m:
        return float(m.group(1))
    return RETRY_BASE_WAIT


def _strip_fences(text):
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned


def _build_prompt(prof):
    """Build the research prompt for one professor."""
    papers = prof["recent_papers"] or "[]"
    try:
        papers_list = json.loads(papers)
    except (TypeError, json.JSONDecodeError):
        papers_list = []
    papers_hint = "; ".join(papers_list[:3]) if papers_list else "unknown"
    aff_hint = (
        f" The prof is from {prof['country']}." if prof["country"] else ""
    )
    return f"""Find detailed, accurate, up-to-date info on this professor by searching the web.

Professor: {prof['name']}
University: {prof['university']}
Research area context: {prof['research_area']}
Recent papers (for disambiguation): {papers_hint}{aff_hint}

Do thorough searches. Verify info from multiple sources where possible. Look at:
- Their official faculty/personal page at the university
- Their lab/group website if any
- Their Google Scholar / recent papers
- Any "joining the group" / "prospective students" page
- LinkedIn or personal site if public

Return ONLY a single JSON object, no markdown fences. Use null when you genuinely cannot find a value:
{{
  "email": "their primary work email, or null",
  "faculty_url": "their official faculty/personal page URL, or null",
  "lab_url": "their research group / lab page URL, or null",
  "lab_description": "1-2 concise sentences describing the lab's research focus",
  "recent_focus": "what they have been actively working on in 2024-2026, ~2 sentences",
  "is_taking_students": "yes / no / unknown — do they have any visible posting about openings, RA recruitment, prospective students?",
  "notable_signals": "anything notable for a prospective undergrad RA (e.g. 'has explicit RA application form', 'mentions valuing self-taught skills', 'recently funded large grant') or null",
  "confidence": "high / medium / low — how confident are you that this matches the right person"
}}"""


def _extract_sources(grounding_metadata):
    """Pull (title, uri) pairs from grounding_metadata.grounding_chunks."""
    if not grounding_metadata or not grounding_metadata.grounding_chunks:
        return []
    out = []
    for chunk in grounding_metadata.grounding_chunks:
        web = getattr(chunk, "web", None)
        if not web:
            continue
        out.append({"title": web.title or "", "uri": web.uri or ""})
    return out


def pending_count() -> int:
    return len(get_professors_needing_enrichment())


def run(progress=None, stop_check=None) -> dict:
    progress = progress or _default_progress
    init_db()

    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        progress("GOOGLE_API_KEY is missing in .env. Set it in Settings.", "error")
        return {"enriched": 0, "failed": 0, "total": 0}

    # Resurrect any previously-failed rows so they get retried.
    n_reset = reset_failed_enrichments()
    if n_reset > 0:
        progress(f"Reset {n_reset} previously-failed prof(s) to retry.", "info")

    professors = get_professors_needing_enrichment()
    total = len(professors)
    stats = {"enriched": 0, "failed": 0, "total": total}

    if not professors:
        progress("No professors need enrichment.", "info")
        return stats

    progress(
        f"Enriching {total} prof(s) with Gemini + Google Search "
        f"(Muslim-first ordering, then by score).",
        "info",
    )

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        tools=[types.Tool(google_search=types.GoogleSearch())],
        temperature=0.0,
    )

    enriched = 0
    failed = 0

    for i, prof in enumerate(professors, 1):
        if stop_check and stop_check():
            progress("Stopped by user.", "warn")
            break

        aff_label = (
            f"⭐ {prof['affinity_score']}"
            if prof["affinity_score"] is not None and prof["affinity_score"] >= 50
            else "·"
        )
        progress(
            f"[{i}/{total}] {aff_label} {prof['name']} ({prof['university']})",
            "info",
            {"current": i, "total": total},
        )

        prompt = _build_prompt(prof)

        # Call Gemini with rate-limit retry — never lose a prof to a transient 429.
        response = None
        attempts = 0
        gave_up_for_today = False
        while True:
            try:
                response = client.models.generate_content(
                    model=MODEL_NAME, contents=prompt, config=config,
                )
                log_api_call(MODEL_NAME, "enrich", count=1)
                break
            except Exception as e:
                if _is_rate_limit(e) and attempts < MAX_RETRIES:
                    attempts += 1
                    delay = min(_extract_retry_delay(e) + 1, 90)
                    if delay > 600:
                        progress(
                            f"  Daily quota likely hit ({delay:.0f}s wait suggested). "
                            "Stopping.",
                            "error",
                        )
                        gave_up_for_today = True
                        break
                    progress(
                        f"  Rate limited. Sleeping {delay:.0f}s "
                        f"(retry {attempts}/{MAX_RETRIES})",
                        "warn",
                    )
                    if _sleep_with_stop_check(delay, stop_check):
                        progress("Stopped by user during rate-limit wait.", "warn")
                        return {"enriched": enriched, "failed": failed, "total": total}
                    continue
                progress(f"  Gemini call failed: {e}", "error")
                break

        if gave_up_for_today:
            return {"enriched": enriched, "failed": failed, "total": total}

        if response is None:
            failed += 1
            mark_enrichment_failed(prof["id"])
            if _sleep_with_stop_check(SLEEP_BETWEEN_PROFS, stop_check):
                break
            continue

        # Parse JSON
        try:
            data = json.loads(_strip_fences(response.text or ""))
        except (json.JSONDecodeError, AttributeError) as e:
            progress(f"  Could not parse Gemini response: {e}", "warn")
            failed += 1
            mark_enrichment_failed(prof["id"])
            if _sleep_with_stop_check(SLEEP_BETWEEN_PROFS, stop_check):
                break
            continue

        if not isinstance(data, dict):
            progress(f"  Response was not an object", "warn")
            failed += 1
            mark_enrichment_failed(prof["id"])
            if _sleep_with_stop_check(SLEEP_BETWEEN_PROFS, stop_check):
                break
            continue

        # Pull source URLs from grounding metadata
        md = response.candidates[0].grounding_metadata if response.candidates else None
        source_links = _extract_sources(md)

        # Validate email format — Gemini sometimes hedges with prose like
        # "verified at westcliff.edu" instead of returning a real address.
        raw_email = (data.get("email") or "").strip()
        if raw_email and re.fullmatch(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", raw_email):
            email = raw_email
        else:
            email = None
        faculty_url = (data.get("faculty_url") or "").strip() or None
        lab_blurb = (data.get("lab_description") or "").strip() or None
        research_notes = {
            "lab_url": data.get("lab_url"),
            "recent_focus": data.get("recent_focus"),
            "is_taking_students": data.get("is_taking_students"),
            "notable_signals": data.get("notable_signals"),
            "confidence": data.get("confidence"),
        }

        # Even without an email we save what we have — the human can find one in
        # the source links during review. But mark it differently so the user
        # knows.
        update_professor_email(
            prof["id"],
            email=email,
            lab_blurb=lab_blurb,
            faculty_url=faculty_url,
            source_links=source_links,
            research_notes=research_notes,
        )

        if email:
            enriched += 1
            progress(
                f"  ✓ {email} · {len(source_links)} sources",
                "success",
            )
        else:
            # Marked as 'enriched' but no email; let the user see source_links
            enriched += 1
            progress(
                f"  ⚠ No email found, but saved {len(source_links)} sources for review",
                "warn",
            )

        if i < total:
            if _sleep_with_stop_check(SLEEP_BETWEEN_PROFS, stop_check):
                progress("Stopped by user.", "warn")
                break

    progress(
        f"Enriched {enriched}, failed {failed}. Re-run anytime to retry failures.",
        "success",
    )
    return {"enriched": enriched, "failed": failed, "total": total}


def main():
    run()


if __name__ == "__main__":
    main()
