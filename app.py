import json
import os
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timezone

import yaml
from dotenv import load_dotenv
from flask import (
    Flask, flash, jsonify, redirect, render_template,
    request, session, url_for
)

from lib.db import (
    init_db, get_stats, get_pending_drafts, get_draft_by_id,
    approve_email, skip_email, update_draft, get_connection,
)

# Stage modules (imported lazily inside JobRunner._run_stage to avoid blocking startup)


PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------
# Helpers: config + .env management
# ---------------------------------------------------------------------------

def load_config():
    path = os.path.join(PROJECT_ROOT, "config.yaml")
    with open(path) as f:
        return yaml.safe_load(f) or {}


def update_env_var(key: str, value: str):
    """Update or append a key=value line in .env file."""
    path = os.path.join(PROJECT_ROOT, ".env")
    lines = []
    if os.path.exists(path):
        with open(path) as f:
            lines = f.readlines()
    found = False
    for i, line in enumerate(lines):
        if line.strip().startswith(f"{key}="):
            lines[i] = f"{key}={value}\n"
            found = True
            break
    if not found:
        if lines and not lines[-1].endswith("\n"):
            lines.append("\n")
        lines.append(f"{key}={value}\n")
    with open(path, "w") as f:
        f.writelines(lines)


def update_config_field(key: str, value):
    """Update a top-level field in config.yaml."""
    path = os.path.join(PROJECT_ROOT, "config.yaml")
    with open(path) as f:
        cfg = yaml.safe_load(f) or {}
    cfg[key] = value
    with open(path, "w") as f:
        yaml.safe_dump(cfg, f, default_flow_style=False, sort_keys=False)


# ---------------------------------------------------------------------------
# Setup checks
# ---------------------------------------------------------------------------

def get_setup_checks():
    """Returns list of dicts: {key, name, status: ok|missing|warn, detail}"""
    checks = []

    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    checks.append({
        "key": "google_api_key",
        "name": "Google AI API Key",
        "status": "ok" if api_key else "missing",
        "detail": (
            "Configured."
            if api_key
            else "Required for Stage 3 (Gemini email drafting). Get from aistudio.google.com."
        ),
    })

    gmail_addr = os.getenv("GMAIL_ADDRESS", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    gmail_ok = bool(gmail_addr and gmail_pass)
    checks.append({
        "key": "gmail_smtp",
        "name": "Gmail SMTP credentials",
        "status": "ok" if gmail_ok else "missing",
        "detail": (
            f"Configured for {gmail_addr}."
            if gmail_ok
            else "Required for Stage 5. Add your Gmail address and App Password in Settings."
        ),
    })


    cfg = load_config()
    resume_path = os.path.join(PROJECT_ROOT, cfg.get("resume_path", "resume.pdf"))
    resume_ok = os.path.exists(resume_path)
    checks.append({
        "key": "resume_pdf",
        "name": "Resume PDF",
        "status": "ok" if resume_ok else "missing",
        "detail": (
            f"Found {os.path.basename(resume_path)}."
            if resume_ok
            else f"Place your resume at {os.path.basename(resume_path)} in project root."
        ),
    })

    sender = cfg.get("sender_email", "").strip()
    checks.append({
        "key": "sender_email",
        "name": "Sender Email",
        "status": "ok" if sender else "missing",
        "detail": (
            f"Configured: {sender}"
            if sender
            else "Set in Settings (your Gmail address)."
        ),
    })

    return checks


# ---------------------------------------------------------------------------
# Stats summary
# ---------------------------------------------------------------------------

def get_stats_summary():
    """Combined stats for dashboard."""
    db_stats = get_stats()
    profs = db_stats.get("professors", {})
    emails = db_stats.get("emails", {})

    # Lazy imports to avoid blocking on stage script syntax errors at startup
    try:
        from stage1b_score import pending_count as score_pending
        from stage1c_affinity import pending_count as affinity_pending
        from stage2_enrich import pending_count as enrich_pending
        from stage3_draft import pending_count as draft_pending
        from stage5_send import pending_count as send_pending, sent_today
    except Exception:
        score_pending = lambda: 0
        affinity_pending = lambda: 0
        enrich_pending = lambda: 0
        draft_pending = lambda: 0
        send_pending = lambda: 0
        sent_today = lambda: 0

    return {
        "professors_total": db_stats.get("total_professors", 0),
        "professors_enriched": profs.get("enriched", 0),
        "drafts": emails.get("draft", 0),
        "approved": emails.get("approved", 0),
        "sent_total": emails.get("sent", 0),
        "sent_today": sent_today() if callable(sent_today) else 0,
        "discover_pending": -1,
        "score_pending": score_pending() if callable(score_pending) else 0,
        "affinity_pending": affinity_pending() if callable(affinity_pending) else 0,
        "enrich_pending": enrich_pending() if callable(enrich_pending) else 0,
        "draft_pending": draft_pending() if callable(draft_pending) else 0,
        "send_pending": send_pending() if callable(send_pending) else 0,
    }


def get_usage_summary():
    """Returns Gemini API usage today for the dashboard widget."""
    try:
        from lib.db import get_api_usage_today
        usage = get_api_usage_today()
    except Exception:
        usage = {"total": 0, "by_source": {}}
    return {
        "model": "gemini-2.5-flash-lite",
        "daily_limit": 1000,  # gemini-2.5-flash-lite free tier daily request limit
        "used_today": usage.get("total", 0),
        "by_source": usage.get("by_source", {}),
    }


# ---------------------------------------------------------------------------
# JobRunner: run pipeline stages in a background thread
# ---------------------------------------------------------------------------

class JobRunner:
    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._stop_event = threading.Event()
        self._messages = deque(maxlen=200)
        self._state = {
            "running": False,
            "stage": None,
            "started_at": None,
            "finished_at": None,
            "progress": {"current": 0, "total": 0, "percent": 0.0},
            "stats": {},
            "error": None,
        }

    def start(self, stage_name: str) -> tuple[bool, str]:
        """Start a stage. Returns (started, message)."""
        if stage_name not in {"discover", "score", "affinity", "enrich", "draft", "send"}:
            return False, f"Unknown stage: {stage_name}"

        with self._lock:
            if self._state["running"]:
                return False, "Another stage is running"

            self._messages.clear()
            self._state.update({
                "running": True,
                "stage": stage_name,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "finished_at": None,
                "progress": {"current": 0, "total": 0, "percent": 0.0},
                "stats": {},
                "error": None,
            })

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_stage, args=(stage_name,), daemon=True
        )
        self._thread.start()
        return True, "Started"

    def request_stop(self):
        self._stop_event.set()

    def _stop_check(self) -> bool:
        return self._stop_event.is_set()

    def _progress(self, text: str, level: str = "info", data: dict | None = None):
        with self._lock:
            self._messages.append({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "level": level,
                "text": text,
            })
            if data and "current" in data and "total" in data:
                total = data["total"] or 1
                current = data["current"]
                self._state["progress"] = {
                    "current": current,
                    "total": total,
                    "percent": round(current / total * 100, 1),
                }

    def _run_stage(self, stage_name: str):
        try:
            if stage_name == "discover":
                from stage1_discover import run as fn
            elif stage_name == "score":
                from stage1b_score import run as fn
            elif stage_name == "affinity":
                from stage1c_affinity import run as fn
            elif stage_name == "enrich":
                from stage2_enrich import run as fn
            elif stage_name == "draft":
                from stage3_draft import run as fn
            elif stage_name == "send":
                from stage5_send import run as fn
            else:
                raise ValueError(f"Unknown stage: {stage_name}")

            stats = fn(progress=self._progress, stop_check=self._stop_check)
            with self._lock:
                self._state["stats"] = stats or {}
        except Exception as e:
            with self._lock:
                self._state["error"] = str(e)
            self._progress(f"Error: {e}", "error")
        finally:
            with self._lock:
                self._state["running"] = False
                self._state["finished_at"] = datetime.now(timezone.utc).isoformat()
            self._stop_event.clear()

    def status(self) -> dict:
        with self._lock:
            elapsed = 0
            if self._state["started_at"]:
                started = datetime.fromisoformat(self._state["started_at"])
                end = (
                    datetime.fromisoformat(self._state["finished_at"])
                    if self._state["finished_at"]
                    else datetime.now(timezone.utc)
                )
                elapsed = int((end - started).total_seconds())
            return {
                "running": self._state["running"],
                "stage": self._state["stage"],
                "started_at": self._state["started_at"],
                "finished_at": self._state["finished_at"],
                "elapsed_seconds": elapsed,
                "progress": dict(self._state["progress"]),
                "messages": list(self._messages),
                "stats": dict(self._state["stats"]),
                "error": self._state["error"],
            }


job_runner = JobRunner()


# ---------------------------------------------------------------------------
# Flask app + secret key
# ---------------------------------------------------------------------------

load_dotenv()
app = Flask(__name__)


@app.template_filter("from_json")
def _from_json_filter(value):
    """Parse a JSON string in a template; returns [] / {} / None on failure."""
    if not value:
        return None
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return None


secret_key_path = os.path.join(PROJECT_ROOT, ".flask_secret")
if os.path.exists(secret_key_path):
    with open(secret_key_path) as f:
        app.secret_key = f.read().strip()
else:
    app.secret_key = secrets.token_hex(32)
    with open(secret_key_path, "w") as f:
        f.write(app.secret_key)


# ---------------------------------------------------------------------------
# Routes: pages
# ---------------------------------------------------------------------------

@app.route("/")
def dashboard():
    init_db()
    return render_template(
        "dashboard.html",
        setup_checks=get_setup_checks(),
        stats=get_stats_summary(),
        usage=get_usage_summary(),
        job=job_runner.status(),
    )


@app.route("/review")
def review_list():
    init_db()
    drafts = get_pending_drafts()
    return render_template(
        "review_list.html",
        drafts=drafts,
        stats=get_stats_summary(),
    )


@app.route("/review/<int:email_id>")
def review_edit(email_id):
    draft = get_draft_by_id(email_id)
    if not draft:
        flash("Draft not found.", "warn")
        return redirect(url_for("review_list"))
    papers = []
    try:
        papers = json.loads(draft["recent_papers"]) if draft["recent_papers"] else []
    except (json.JSONDecodeError, TypeError):
        pass
    return render_template("review_edit.html", draft=draft, papers=papers)


@app.route("/approve/<int:email_id>", methods=["POST"])
def approve(email_id):
    approve_email(email_id)
    flash("Approved.", "success")
    pending = get_pending_drafts()
    if pending:
        return redirect(url_for("review_edit", email_id=pending[0]["id"]))
    return redirect(url_for("review_list"))


@app.route("/skip/<int:email_id>", methods=["POST"])
def skip(email_id):
    skip_email(email_id)
    flash("Skipped.", "info")
    pending = get_pending_drafts()
    if pending:
        return redirect(url_for("review_edit", email_id=pending[0]["id"]))
    return redirect(url_for("review_list"))


@app.route("/save/<int:email_id>", methods=["POST"])
def save(email_id):
    subject = request.form.get("subject", "").strip()
    body = request.form.get("body", "").strip()
    update_draft(email_id, subject, body)
    flash("Saved.", "success")
    return redirect(url_for("review_edit", email_id=email_id))


@app.route("/insights")
def insights():
    """Stage 1.5 results: score distribution, top profs, filters."""
    init_db()

    # Filters from query string
    q = request.args.get("q", "").strip()
    topic_filter = request.args.get("topic", "").strip()
    country_filter = request.args.get("country", "").strip()
    try:
        min_score = int(request.args.get("min_score", "0"))
    except ValueError:
        min_score = 0
    try:
        limit = int(request.args.get("limit", "50"))
    except ValueError:
        limit = 50
    limit = max(1, min(limit, 500))
    sort = request.args.get("sort", "score_desc")

    sort_clauses = {
        "score_desc": "score DESC, name ASC",
        "score_asc": "score ASC, name ASC",
        "name_asc": "name ASC",
    }
    order_by = sort_clauses.get(sort, sort_clauses["score_desc"])

    where = ["score IS NOT NULL"]
    params = []
    if min_score > 0:
        where.append("score >= ?")
        params.append(min_score)
    if topic_filter:
        where.append("research_area = ?")
        params.append(topic_filter)
    if country_filter:
        where.append("country = ?")
        params.append(country_filter)
    if q:
        where.append("(LOWER(name) LIKE ? OR LOWER(university) LIKE ?)")
        like = f"%{q.lower()}%"
        params.extend([like, like])

    where_sql = " AND ".join(where)
    conn = get_connection()
    try:
        # Top profs
        top_profs = conn.execute(
            f"SELECT id, name, university, country, research_area, score, "
            f"score_reasoning, affinity_score, recent_papers "
            f"FROM professors WHERE {where_sql} ORDER BY {order_by} LIMIT ?",
            params + [limit],
        ).fetchall()

        # Aggregate stats (independent of filters — show overall picture)
        total_scored = conn.execute(
            "SELECT COUNT(*) FROM professors WHERE score IS NOT NULL"
        ).fetchone()[0]
        total_unscored = conn.execute(
            "SELECT COUNT(*) FROM professors WHERE score IS NULL"
        ).fetchone()[0]

        if total_scored > 0:
            stats_row = conn.execute(
                "SELECT MIN(score) as mn, MAX(score) as mx, AVG(score) as av "
                "FROM professors WHERE score IS NOT NULL"
            ).fetchone()
            min_score_v = stats_row["mn"]
            max_score_v = stats_row["mx"]
            avg_score_v = stats_row["av"]
            # Median: pick middle row
            median_row = conn.execute(
                "SELECT score FROM professors WHERE score IS NOT NULL "
                "ORDER BY score LIMIT 1 OFFSET ?",
                (total_scored // 2,),
            ).fetchone()
            median_score_v = median_row["score"] if median_row else None
        else:
            min_score_v = max_score_v = avg_score_v = median_score_v = None

        # Distribution: 10 buckets
        buckets = []
        if total_scored > 0:
            for low in range(0, 100, 10):
                high = low + 9 if low < 90 else 100
                upper_excl = low + 10 if low < 90 else 101  # include 100 in last bucket
                count = conn.execute(
                    "SELECT COUNT(*) FROM professors "
                    "WHERE score >= ? AND score < ?",
                    (low, upper_excl),
                ).fetchone()[0]
                buckets.append({"bucket": f"{low}-{high}", "count": count})

        # By topic
        by_topic = [
            {"topic": r["research_area"], "count": r["c"], "avg_score": r["av"] or 0}
            for r in conn.execute(
                "SELECT research_area, COUNT(*) as c, AVG(score) as av "
                "FROM professors WHERE score IS NOT NULL "
                "GROUP BY research_area ORDER BY av DESC"
            ).fetchall()
        ]

        # By country
        by_country = [
            {"country": r["country"], "count": r["c"], "avg_score": r["av"] or 0}
            for r in conn.execute(
                "SELECT country, COUNT(*) as c, AVG(score) as av "
                "FROM professors WHERE score IS NOT NULL AND country IS NOT NULL "
                "GROUP BY country ORDER BY av DESC"
            ).fetchall()
        ]

        # Distinct topics + countries for filter dropdowns
        topics = [r[0] for r in conn.execute(
            "SELECT DISTINCT research_area FROM professors "
            "WHERE research_area IS NOT NULL ORDER BY research_area"
        ).fetchall()]
        countries = [r[0] for r in conn.execute(
            "SELECT DISTINCT country FROM professors "
            "WHERE country IS NOT NULL ORDER BY country"
        ).fetchall()]
    finally:
        conn.close()

    return render_template(
        "insights.html",
        stats={
            "total_scored": total_scored,
            "total_unscored": total_unscored,
            "max_score": max_score_v,
            "min_score": min_score_v,
            "avg_score": avg_score_v,
            "median_score": median_score_v,
            "by_topic": by_topic,
            "by_country": by_country,
            "distribution": buckets,
            "max_possible": 100,
        },
        top_profs=top_profs,
        current_filter={
            "q": q, "topic": topic_filter, "country": country_filter,
            "min_score": min_score, "limit": limit, "sort": sort,
        },
        topics=topics,
        countries=countries,
    )


@app.route("/settings", methods=["GET"])
def settings():
    cfg = load_config()
    return render_template(
        "settings.html",
        checks=get_setup_checks(),
        config={
            "google_api_key_set": bool(os.getenv("GOOGLE_API_KEY", "").strip()),
            "gmail_address": os.getenv("GMAIL_ADDRESS", ""),
            "gmail_app_password_set": bool(os.getenv("GMAIL_APP_PASSWORD", "").strip()),
            "sender_email": cfg.get("sender_email", ""),
            "resume_path": cfg.get("resume_path", "resume.pdf"),
        },
    )


@app.route("/settings", methods=["POST"])
def save_settings():
    api_key = request.form.get("google_api_key", "").strip()
    gmail_address = request.form.get("gmail_address", "").strip()
    gmail_app_password = request.form.get("gmail_app_password", "").strip()
    sender_email = request.form.get("sender_email", "").strip()

    if api_key:
        update_env_var("GOOGLE_API_KEY", api_key)
        os.environ["GOOGLE_API_KEY"] = api_key
    if gmail_address:
        update_env_var("GMAIL_ADDRESS", gmail_address)
        os.environ["GMAIL_ADDRESS"] = gmail_address
    if gmail_app_password:
        # Strip spaces — Gmail shows app passwords as "xxxx xxxx xxxx xxxx"
        normalized = gmail_app_password.replace(" ", "")
        update_env_var("GMAIL_APP_PASSWORD", normalized)
        os.environ["GMAIL_APP_PASSWORD"] = normalized
    if sender_email:
        update_config_field("sender_email", sender_email)

    flash("Settings saved.", "success")
    return redirect(url_for("settings"))


# ---------------------------------------------------------------------------
# Routes: JSON API
# ---------------------------------------------------------------------------

@app.route("/api/status")
def api_status():
    state = job_runner.status()
    state["stats_summary"] = get_stats_summary()
    return jsonify(state)


@app.route("/api/run/<stage_name>", methods=["POST"])
def api_run(stage_name):
    if stage_name not in {"discover", "score", "affinity", "enrich", "draft", "send"}:
        return jsonify({"error": "Invalid stage"}), 400
    started, message = job_runner.start(stage_name)
    if not started:
        return jsonify({"error": message}), 409
    return jsonify({"started": True, "stage": stage_name}), 202


@app.route("/api/stop", methods=["POST"])
def api_stop():
    job_runner.request_stop()
    return jsonify({"stopping": True}), 202


@app.route("/api/usage")
def api_usage():
    return jsonify(get_usage_summary())


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _get_lan_ip():
    """Best-effort: discover this machine's LAN IP for phone access."""
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        # Doesn't need to be reachable — we just want the routing-decision IP.
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return None


if __name__ == "__main__":
    init_db()
    # Port 5001 instead of 5000 — macOS uses 5000 for AirPlay Receiver.
    port = int(os.getenv("PORT", "5001"))
    lan_ip = _get_lan_ip()
    print("\n" + "=" * 60)
    print("RA Outreach Pipeline")
    print(f"  Local:    http://localhost:{port}")
    if lan_ip:
        print(f"  Phone:    http://{lan_ip}:{port}   ← from any device on your wifi")
    print("=" * 60 + "\n")
    # host=0.0.0.0 binds to all interfaces so phones on the same wifi can reach it.
    # debug=False because debug mode breaks threading; threaded=True so polling
    # and the job runner can coexist with normal requests.
    app.run(debug=False, port=port, host="0.0.0.0", threaded=True)
