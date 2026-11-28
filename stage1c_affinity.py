import json
import os
import re
import time

import google.generativeai as genai
from dotenv import load_dotenv

from lib.db import (
    get_professors_needing_affinity_check,
    init_db,
    log_api_call,
    update_affinity,
)
from lib.prompts import AFFINITY_PROMPT

load_dotenv()
genai.configure(api_key=os.getenv("GOOGLE_API_KEY"))
model = genai.GenerativeModel("gemini-2.5-flash-lite")

MODEL_NAME = "gemini-2.5-flash-lite"
BATCH_SIZE = 30
SLEEP_BETWEEN_BATCHES = 6
MAX_RETRY_WAIT = 90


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
        payload.append({
            "name": prof["name"],
            "university": prof["university"],
            "country": prof["country"],
        })
    return payload


def _clamp_score(value):
    try:
        score = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(0, min(100, score))


def _is_rate_limit_error(err):
    msg = str(err).lower()
    return (
        "429" in msg
        or "rate" in msg and "limit" in msg
        or "quota" in msg
        or "resource_exhausted" in msg
        or "resource exhausted" in msg
    )


def _parse_retry_seconds(err):
    msg = str(err)
    # Try to find patterns like "retry in 12 seconds", "retry_delay { seconds: 12 }",
    # "Please retry after 12s", or just an explicit "12s" hint.
    patterns = [
        r"retry[_ ]delay[^0-9]*?(\d+)",
        r"retry[^0-9]{0,20}(\d+)\s*(?:seconds?|s\b)",
        r"(\d+)\s*seconds?",
        r"(\d+)\s*s\b",
    ]
    for pat in patterns:
        m = re.search(pat, msg, re.IGNORECASE)
        if m:
            try:
                secs = int(m.group(1))
                if 0 < secs <= MAX_RETRY_WAIT:
                    return secs
                if secs > MAX_RETRY_WAIT:
                    return MAX_RETRY_WAIT
            except ValueError:
                continue
    return 30  # safe default if we can't parse


def _sleep_chunked(seconds, stop_check=None):
    remaining = int(seconds)
    while remaining > 0:
        if stop_check and stop_check():
            return
        time.sleep(1)
        remaining -= 1


def pending_count() -> int:
    return len(get_professors_needing_affinity_check())


def run(progress=None, stop_check=None) -> dict:
    progress = progress or _default_progress
    init_db()
    professors = get_professors_needing_affinity_check()

    total = len(professors)
    stats = {"checked": 0, "failed": 0, "total": total, "batches": 0}

    if not professors:
        progress("No professors need affinity check.", "info")
        return stats

    batches = [
        professors[i : i + BATCH_SIZE] for i in range(0, total, BATCH_SIZE)
    ]
    total_batches = len(batches)
    stats["batches"] = total_batches

    checked = 0
    failed = 0

    for batch_idx, batch in enumerate(batches, 1):
        if stop_check and stop_check():
            break

        progress(
            f"Affinity batch {batch_idx}/{total_batches} ({len(batch)} profs)",
            "info",
            {"current": batch_idx, "total": total_batches},
        )

        payload = _build_batch_payload(batch)
        prompt = f"{AFFINITY_PROMPT}\n\nINPUT:\n{json.dumps(payload, ensure_ascii=False)}"

        # Retry loop just for 429s — keeps the batch alive instead of marking failed.
        response = None
        while True:
            if stop_check and stop_check():
                break
            try:
                response = model.generate_content(prompt)
                log_api_call(MODEL_NAME, "affinity", count=1)
                break
            except Exception as e:
                if _is_rate_limit_error(e):
                    wait = _parse_retry_seconds(e)
                    progress(
                        f"  Rate limited; waiting {wait}s before retrying batch {batch_idx}",
                        "warn",
                    )
                    _sleep_chunked(wait, stop_check)
                    if stop_check and stop_check():
                        break
                    continue
                failed += len(batch)
                progress(f"  Gemini call failed: {e}", "warn")
                _sleep_chunked(SLEEP_BETWEEN_BATCHES, stop_check)
                response = None
                break

        if stop_check and stop_check():
            break

        if response is None:
            continue

        try:
            results = parse_response(response.text)
        except (json.JSONDecodeError, AttributeError) as e:
            failed += len(batch)
            progress(f"  Failed to parse response: {e}", "warn")
            _sleep_chunked(SLEEP_BETWEEN_BATCHES, stop_check)
            continue

        if not isinstance(results, list):
            failed += len(batch)
            progress(f"  Response was not a list, skipping batch", "warn")
            _sleep_chunked(SLEEP_BETWEEN_BATCHES, stop_check)
            continue

        # Gemini occasionally drops items — score what came back, leave the rest
        # for the next run (they stay NULL so pending_count picks them up again).
        n_processed = min(len(batch), len(results))
        n_dropped = len(batch) - n_processed
        if n_dropped > 0:
            progress(
                f"  Got {len(results)} results for batch of {len(batch)}; "
                f"the {n_dropped} unchecked prof(s) will retry next run",
                "warn",
            )

        batch_checked = 0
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
            update_affinity(prof["id"], score, reason)
            checked += 1
            batch_checked += 1

        progress(
            f"  Batch {batch_idx} checked {batch_checked} profs",
            "success",
        )

        if batch_idx < total_batches:
            _sleep_chunked(SLEEP_BETWEEN_BATCHES, stop_check)

    progress(f"Checked {checked} professors, {failed} failed", "success")

    return {"checked": checked, "failed": failed, "total": total, "batches": total_batches}


def main():
    run()


if __name__ == "__main__":
    main()
