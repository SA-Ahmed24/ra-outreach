"""Stage 1 — Discover professors via OpenAlex.

OpenAlex is a free, open academic database with 240M+ works. No API key
required, generous rate limits (10 RPS), and rich institution + country data.

We previously used Semantic Scholar but their public tier is now effectively
unusable — every request returns 429.
"""

import os
import time

import requests
import yaml
from dotenv import load_dotenv

from lib.db import add_professor, init_db, professor_exists

load_dotenv()

API_URL = "https://api.openalex.org/works"
PER_PAGE = 50
REQUEST_DELAY = 0.2  # Stays well under 10 RPS even with no key.
MAX_RETRIES = 4

# Map config country names → ISO 3166-1 alpha-2 codes used by OpenAlex.
COUNTRY_CODES = {
    "Canada": "CA",
    "USA": "US",
    "United States": "US",
    "United States of America": "US",
    "Singapore": "SG",
    "Japan": "JP",
    "UK": "GB",
    "United Kingdom": "GB",
    "Britain": "GB",
    "Great Britain": "GB",
    "Germany": "DE",
    "France": "FR",
    "Netherlands": "NL",
    "Switzerland": "CH",
}


def _default_progress(text, level="info", data=None):
    print(text)


def load_config():
    with open("config.yaml") as f:
        return yaml.safe_load(f)


def _user_agent():
    """OpenAlex's 'polite pool' gives priority when an email is in User-Agent."""
    email = os.getenv("GMAIL_ADDRESS", "").strip() or "anonymous@example.com"
    return f"RA-Outreach/1.0 (mailto:{email})"


def _build_country_lookup(config_countries):
    """Returns (filter_codes_list, code_to_display_name)."""
    codes = []
    code_to_name = {}
    for c in config_countries:
        code = COUNTRY_CODES.get(c)
        if code and code not in codes:
            codes.append(code)
            # First config name wins as the canonical display name for this code.
            if code not in code_to_name:
                code_to_name[code] = c
    return codes, code_to_name


def search_openalex(query, country_codes, progress=None):
    """Search OpenAlex for recent papers matching `query` from any of the given
    country codes. Returns the list of work dicts."""
    progress = progress or _default_progress

    # Filter: papers from 2024+ with at least one author at an institution in our countries.
    country_filter = "|".join(country_codes)
    params = {
        "search": query,
        "filter": (
            "from_publication_date:2024-01-01,"
            f"authorships.institutions.country_code:{country_filter}"
        ),
        "per-page": PER_PAGE,
        "select": "title,authorships,publication_year",
    }
    headers = {"User-Agent": _user_agent()}

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.get(API_URL, params=params, headers=headers, timeout=30)
            if resp.status_code == 200:
                return resp.json().get("results", []) or []
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", "5") or "5")
                progress(
                    f"  Rate limited, waiting {retry_after}s (attempt {attempt}/{MAX_RETRIES})",
                    "warn",
                )
                time.sleep(retry_after)
                continue
            progress(f"  OpenAlex returned {resp.status_code}: {resp.text[:200]}", "error")
            return []
        except requests.RequestException as e:
            progress(f"  Request failed: {e} (attempt {attempt}/{MAX_RETRIES})", "warn")
            time.sleep(2 ** attempt)

    progress(f"  Giving up on '{query}' after {MAX_RETRIES} attempts.", "error")
    return []


def extract_authors(paper, target_codes, code_to_name):
    """Yields (author_id, name, university, country_code) for each author whose
    primary institution matches our target country list."""
    for authorship in paper.get("authorships", []):
        author = authorship.get("author") or {}
        author_id = author.get("id")
        name = author.get("display_name")
        if not author_id or not name:
            continue

        # An author may have multiple institutions across different countries.
        # Prefer the first one that matches our target countries.
        for inst in authorship.get("institutions", []) or []:
            cc = inst.get("country_code")
            if cc in target_codes:
                yield (
                    author_id,
                    name,
                    inst.get("display_name") or "Unknown",
                    code_to_name.get(cc, cc),
                )
                break


def pending_count() -> int:
    return -1


def run(progress=None, stop_check=None) -> dict:
    progress = progress or _default_progress
    config = load_config()
    topics = config["topics"]
    config_countries = config["countries"]

    country_codes, code_to_name = _build_country_lookup(config_countries)
    if not country_codes:
        progress(
            "No supported countries in config.yaml. Add countries from this list: "
            f"{', '.join(sorted(set(COUNTRY_CODES.keys())))}",
            "error",
        )
        return {"added": 0, "topics_with_additions": 0, "queries_run": 0, "papers_seen": 0}

    init_db()
    progress(
        f"Searching OpenAlex across {len(country_codes)} countries: "
        f"{', '.join(country_codes)}",
        "info",
    )

    # Collect (author_id, topic) → {name, university, country, papers[]}
    candidates = {}

    total_added = 0
    topics_with_additions = set()
    queries_run = 0
    papers_seen = 0
    consecutive_errors = 0

    total_queries = sum(len(qs) for qs in topics.values())
    q_idx = 0

    for topic_key, queries in topics.items():
        if stop_check and stop_check():
            break

        progress(f"[{topic_key}] Searching {len(queries)} queries...", "info")

        for query in queries:
            if stop_check and stop_check():
                break

            q_idx += 1
            progress(f"Searching {topic_key}: {query}", "info")

            papers = search_openalex(query, country_codes, progress=progress)
            queries_run += 1
            papers_seen += len(papers)

            progress(
                f"Found {len(papers)} papers",
                "info",
                {"current": q_idx, "total": total_queries},
            )

            if not papers:
                consecutive_errors += 1
                if consecutive_errors >= 4:
                    progress(
                        "4 queries in a row returned no results. Aborting early.",
                        "error",
                    )
                    break
            else:
                consecutive_errors = 0

            for paper in papers:
                title = paper.get("title", "") or ""
                for author_id, name, university, country in extract_authors(
                    paper, country_codes, code_to_name
                ):
                    key = (author_id, topic_key)
                    if key not in candidates:
                        candidates[key] = {
                            "name": name,
                            "university": university,
                            "country": country,
                            "topic": topic_key,
                            "papers": [],
                        }
                    if title and title not in candidates[key]["papers"] and len(candidates[key]["papers"]) < 3:
                        candidates[key]["papers"].append(title)

            time.sleep(REQUEST_DELAY)

        if consecutive_errors >= 4:
            break

    progress(
        f"Found {len(candidates)} unique author-topic pairs. Inserting new ones...",
        "info",
    )

    for key, info in candidates.items():
        if stop_check and stop_check():
            break

        if professor_exists(info["name"], info["university"]):
            continue

        add_professor(
            name=info["name"],
            university=info["university"],
            country=info["country"],
            research_area=info["topic"],
            recent_papers=info["papers"],
        )
        total_added += 1
        topics_with_additions.add(info["topic"])

    progress(
        f"Added {total_added} new professors across {len(topics_with_additions)} topics",
        "success",
    )

    return {
        "added": total_added,
        "topics_with_additions": len(topics_with_additions),
        "queries_run": queries_run,
        "papers_seen": papers_seen,
    }


def main():
    run()


if __name__ == "__main__":
    main()
