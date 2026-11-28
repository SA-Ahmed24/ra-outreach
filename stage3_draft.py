import json
import os
import re
import time

import google.generativeai as genai
from dotenv import load_dotenv

from lib.db import (
    add_email_draft,
    get_professors_needing_drafts,
    init_db,
    log_api_call,
)
from lib.prompts import EMAIL_PROMPT, QUANTUM_HOOK

load_dotenv()
genai.configure(api_key=os.getenv("GOOGLE_API_KEY"))
model = genai.GenerativeModel("gemini-2.5-flash-lite")


def _default_progress(text, level="info", data=None):
    print(text)


def parse_response(text):
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def pending_count() -> int:
    return len(get_professors_needing_drafts())


def run(progress=None, stop_check=None) -> dict:
    progress = progress or _default_progress
    init_db()
    professors = get_professors_needing_drafts()

    stats = {"drafted": 0, "failed": 0, "total": len(professors)}

    if not professors:
        progress("No professors need drafts.", "info")
        return stats

    total = len(professors)
    drafted = 0
    failed = 0

    for i, prof in enumerate(professors, 1):
        if stop_check and stop_check():
            break

        name = prof["name"]
        progress(
            f"Drafting for {name}",
            "info",
            {"current": i, "total": total},
        )

        quantum_hook = QUANTUM_HOOK if prof["research_area"] == "quantum" else ""
        prompt = EMAIL_PROMPT.format(
            name=prof["name"],
            university=prof["university"],
            research_area=prof["research_area"],
            recent_papers=prof["recent_papers"],
            lab_blurb=prof["lab_blurb"],
            quantum_hook=quantum_hook,
        )

        response = model.generate_content(prompt)

        try:
            data = parse_response(response.text)
            add_email_draft(prof["id"], data["subject"], data["body"])
            log_api_call("gemini-2.5-flash-lite", "draft")
            drafted += 1
            progress(f"  Drafted email for {name}", "success")
        except (json.JSONDecodeError, KeyError) as e:
            failed += 1
            progress(f"  Failed to parse: {e}", "warn")

        time.sleep(2)

    progress(f"Generated {drafted} drafts", "success")

    return {"drafted": drafted, "failed": failed, "total": total}


def main():
    run()


if __name__ == "__main__":
    main()
