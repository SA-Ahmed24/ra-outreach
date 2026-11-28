import json
import os
import re
import time

import google.generativeai as genai
from dotenv import load_dotenv

from lib.db import (
    get_professors_needing_scoring,
    init_db,
    log_api_call,
    update_score,
)
from lib.prompts import SCORE_PROMPT

load_dotenv()
genai.configure(api_key=os.getenv("GOOGLE_API_KEY"))
model = genai.GenerativeModel("gemini-2.5-flash-lite")

MODEL_NAME = "gemini-2.5-flash-lite"
BATCH_SIZE = 20         # Smaller = lower per-call token usage, fewer 429s
SLEEP_BETWEEN_BATCHES = 6  # 10 RPM, comfortable margin under 15 RPM limit
MAX_429_RETRIES = 3     # Retry the same batch this many times on rate limit
MAX_RETRY_WAIT = 90     # Cap each retry wait at this many seconds


def _sleep_with_stop_check(seconds, stop_check):
    """Sleep in 1-second chunks so stop_check can interrupt quickly."""
    end = time.time() + seconds
    while time.time() < end:
        if stop_check and stop_check():
            return True
        time.sleep(min(1.0, end - time.time()))
    return False


def _extract_retry_delay(exc):
    """Parse retry delay (in seconds) from a Gemini 429 error string."""
    msg = str(exc)
    m = re.search(r"retry_delay\s*\{[^}]*seconds:\s*(\d+)", msg)
    if m:
        return float(m.group(1))
    m = re.search(r"Please retry in (\d+(?:\.\d+)?)s", msg)
    if m:
        return float(m.group(1))
    return 30.0


def _is_rate_limit(exc):
    msg = str(exc).lower()
    return "429" in msg or "quota" in msg or "rate" in msg


def _default_progress(text, level="info", data=None):
    print(text)


def parse_response(text):
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def _build_batch_payload(profs):
    payload = []
    for prof in profs:
        papers = prof["recent_papers"]
        try:
            papers = json.loads(papers) if papers else []
        except (TypeError, json.JSONDecodeError):
            papers = [papers] if papers else []
        payload.append({
            "name": prof["name"],
            "university": prof["university"],
            "country": prof["country"],
            "research_area": prof["research_area"],
            "recent_papers": papers,
        })
    return payload


def _clamp_score(value):
    try:
        score = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(0, min(100, score))


def pending_count() -> int:
    return len(get_professors_needing_scoring())


def run(progress=None, stop_check=None) -> dict:
    progress = progress or _default_progress
    init_db()
    professors = get_professors_needing_scoring()

    total = len(professors)
    stats = {"scored": 0, "failed": 0, "total": total, "batches": 0}

    if not professors:
        progress("No professors need scoring.", "info")
        return stats

    batches = [
        professors[i : i + BATCH_SIZE] for i in range(0, total, BATCH_SIZE)
    ]
    total_batches = len(batches)
    stats["batches"] = total_batches

    scored = 0
    failed = 0

    for batch_idx, batch in enumerate(batches, 1):
        if stop_check and stop_check():
            progress("Stopped by user.", "warn")
            break

        progress(
            f"Scoring batch {batch_idx}/{total_batches} ({len(batch)} profs)",
            "info",
            {"current": batch_idx, "total": total_batches},
        )

        payload = _build_batch_payload(batch)
        prompt = f"{SCORE_PROMPT}\n\nINPUT:\n{json.dumps(payload, ensure_ascii=False)}"

        # Call Gemini with rate-limit retry (don't lose the batch on 429)
        response = None
        rate_limit_attempts = 0
        gave_up_for_today = False
        while True:
            try:
                response = model.generate_content(prompt)
                log_api_call(MODEL_NAME, "score", count=1)
                break
            except Exception as e:
                if _is_rate_limit(e) and rate_limit_attempts < MAX_429_RETRIES:
                    rate_limit_attempts += 1
                    delay = _extract_retry_delay(e)
                    if delay > 600:
                        progress(
                            f"  Daily quota likely hit (Gemini wants {delay:.0f}s wait). "
                            "Stopping; resume tomorrow.",
                            "error",
                        )
                        gave_up_for_today = True
                        break
                    capped = min(delay + 1, MAX_RETRY_WAIT)
                    progress(
                        f"  Rate limited. Waiting {capped:.0f}s before retry "
                        f"({rate_limit_attempts}/{MAX_429_RETRIES})",
                        "warn",
                    )
                    if _sleep_with_stop_check(capped, stop_check):
                        progress("Stopped by user during rate-limit wait.", "warn")
                        return {
                            "scored": scored, "failed": failed,
                            "total": total, "batches": total_batches,
                        }
                    continue
                # Not a rate limit, or out of retries
                failed += len(batch)
                progress(f"  Gemini call failed: {e}", "warn")
                break

        if gave_up_for_today:
            return {
                "scored": scored, "failed": failed,
                "total": total, "batches": total_batches,
            }
        if response is None:
            # Was rate-limited beyond retries OR non-recoverable error; skip this batch
            if _sleep_with_stop_check(SLEEP_BETWEEN_BATCHES, stop_check):
                progress("Stopped by user.", "warn")
                break
            continue

        try:
            results = parse_response(response.text)
        except (json.JSONDecodeError, AttributeError) as e:
            failed += len(batch)
            progress(f"  Failed to parse response: {e}", "warn")
            if _sleep_with_stop_check(SLEEP_BETWEEN_BATCHES, stop_check):
                progress("Stopped by user.", "warn")
                break
            continue

        if not isinstance(results, list):
            failed += len(batch)
            progress(f"  Response was not a list, skipping batch", "warn")
            if _sleep_with_stop_check(SLEEP_BETWEEN_BATCHES, stop_check):
                progress("Stopped by user.", "warn")
                break
            continue

        # Gemini occasionally drops items — score what came back, leave the rest
        # for the next run (they stay NULL so pending_count picks them up again).
        n_processed = min(len(batch), len(results))
        n_dropped = len(batch) - n_processed
        if n_dropped > 0:
            progress(
                f"  Got {len(results)} results for batch of {len(batch)}; "
                f"the {n_dropped} unscored prof(s) will retry next run",
                "warn",
            )

        batch_scored = 0
        for prof, result in zip(batch[:n_processed], results[:n_processed]):
            score = _clamp_score(result.get("score") if isinstance(result, dict) else None)
            reason = (
                result.get("reason", "")
                if isinstance(result, dict)
                else ""
            )
            if score is None:
                failed += 1
                continue
            update_score(prof["id"], score, reason)
            scored += 1
            batch_scored += 1

        progress(
            f"  Batch {batch_idx} scored {batch_scored} profs",
            "success",
        )

        if batch_idx < total_batches:
            if _sleep_with_stop_check(SLEEP_BETWEEN_BATCHES, stop_check):
                progress("Stopped by user.", "warn")
                break

    progress(f"Scored {scored} professors, {failed} failed", "success")

    return {"scored": scored, "failed": failed, "total": total, "batches": total_batches}


def main():
    run()


if __name__ == "__main__":
    main()
