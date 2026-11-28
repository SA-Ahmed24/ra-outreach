import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "outreach.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def _db():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with _db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS professors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT,
                university TEXT,
                country TEXT,
                research_area TEXT,
                recent_papers TEXT,
                faculty_url TEXT,
                lab_blurb TEXT,
                status TEXT DEFAULT 'discovered',
                discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS emails (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                prof_id INTEGER REFERENCES professors(id),
                subject TEXT,
                body TEXT,
                status TEXT DEFAULT 'draft',
                drafted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                sent_at TIMESTAMP,
                gmail_thread_id TEXT
            )
        """)

        for stmt in [
            "ALTER TABLE professors ADD COLUMN score INTEGER",
            "ALTER TABLE professors ADD COLUMN score_reasoning TEXT",
            "ALTER TABLE professors ADD COLUMN affinity_score INTEGER",
            "ALTER TABLE professors ADD COLUMN affinity_reasoning TEXT",
            # JSON list of URLs Gemini cited when enriching this prof.
            "ALTER TABLE professors ADD COLUMN source_links TEXT",
            # JSON dict of additional research data Gemini found (recent_focus, taking_students, etc.)
            "ALTER TABLE professors ADD COLUMN research_notes TEXT",
        ]:
            try:
                conn.execute(stmt)
            except sqlite3.OperationalError:
                pass

        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                model TEXT NOT NULL,
                source TEXT NOT NULL,
                request_count INTEGER DEFAULT 1
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_api_usage_time ON api_usage(timestamp)"
        )


def add_professor(name, university, country, research_area, recent_papers, faculty_url=None):
    with _db() as conn:
        cursor = conn.execute(
            """INSERT INTO professors (name, university, country, research_area, recent_papers, faculty_url)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (name, university, country, research_area, json.dumps(recent_papers), faculty_url),
        )
        return cursor.lastrowid


def professor_exists(name, university):
    with _db() as conn:
        row = conn.execute(
            "SELECT 1 FROM professors WHERE name = ? AND university = ?",
            (name, university),
        ).fetchone()
        return row is not None


def get_professors_needing_enrichment():
    """Returns profs that haven't been enriched yet OR previously failed.

    Ordering: Muslim profs first (affinity_score >= 50), best-fit-to-worst
    within that group; then everyone else, best-fit-to-worst.
    """
    with _db() as conn:
        return conn.execute(
            """SELECT * FROM professors
               WHERE status IN ('discovered', 'enrichment_failed')
               ORDER BY
                 CASE WHEN affinity_score >= 50 THEN 0 ELSE 1 END,
                 affinity_score DESC NULLS LAST,
                 score DESC NULLS LAST,
                 id ASC"""
        ).fetchall()


def get_professors_needing_drafts():
    """Same Muslim-first ordering."""
    with _db() as conn:
        return conn.execute(
            """SELECT p.* FROM professors p
               WHERE p.status = 'enriched'
               AND NOT EXISTS (SELECT 1 FROM emails e WHERE e.prof_id = p.id)
               ORDER BY
                 CASE WHEN p.affinity_score >= 50 THEN 0 ELSE 1 END,
                 p.affinity_score DESC NULLS LAST,
                 p.score DESC NULLS LAST,
                 p.id ASC""",
        ).fetchall()


def reset_failed_enrichments():
    """Set status='discovered' on all enrichment_failed rows so they retry."""
    with _db() as conn:
        cursor = conn.execute(
            "UPDATE professors SET status = 'discovered' WHERE status = 'enrichment_failed'"
        )
        return cursor.rowcount


def get_professors_needing_scoring():
    with _db() as conn:
        return conn.execute(
            "SELECT * FROM professors WHERE score IS NULL"
        ).fetchall()


def update_score(prof_id, score, reasoning):
    with _db() as conn:
        conn.execute(
            "UPDATE professors SET score = ?, score_reasoning = ? WHERE id = ?",
            (score, reasoning, prof_id),
        )


def get_professors_needing_affinity_check():
    with _db() as conn:
        return conn.execute(
            "SELECT * FROM professors WHERE score IS NOT NULL AND affinity_score IS NULL"
        ).fetchall()


def update_affinity(prof_id, affinity_score, reasoning):
    with _db() as conn:
        conn.execute(
            "UPDATE professors SET affinity_score = ?, affinity_reasoning = ? WHERE id = ?",
            (affinity_score, reasoning, prof_id),
        )


def log_api_call(model, source, count=1):
    with _db() as conn:
        conn.execute(
            "INSERT INTO api_usage (model, source, request_count) VALUES (?, ?, ?)",
            (model, source, count),
        )


def get_api_usage_today(model=None) -> dict:
    with _db() as conn:
        params = []
        where = "WHERE date(timestamp, 'localtime') = date('now', 'localtime')"
        if model:
            where += " AND model = ?"
            params.append(model)

        total_row = conn.execute(
            f"SELECT COALESCE(SUM(request_count), 0) AS total FROM api_usage {where}",
            params,
        ).fetchone()
        total = total_row["total"] if total_row else 0

        by_source = {"score": 0, "draft": 0}
        for row in conn.execute(
            f"SELECT source, COALESCE(SUM(request_count), 0) AS count "
            f"FROM api_usage {where} GROUP BY source",
            params,
        ).fetchall():
            by_source[row["source"]] = row["count"]

        return {"total": total, "by_source": by_source}


def update_professor_email(prof_id, email, lab_blurb, faculty_url=None,
                           source_links=None, research_notes=None):
    """Mark prof as 'enriched' and store the data Stage 2 found.

    `source_links` is a Python list of URLs (will be JSON-serialized).
    `research_notes` is a Python dict of extra fields (will be JSON-serialized).
    """
    sl_json = json.dumps(source_links) if source_links is not None else None
    rn_json = json.dumps(research_notes) if research_notes is not None else None
    with _db() as conn:
        conn.execute(
            """UPDATE professors
               SET email = ?,
                   lab_blurb = ?,
                   faculty_url = COALESCE(?, faculty_url),
                   source_links = COALESCE(?, source_links),
                   research_notes = COALESCE(?, research_notes),
                   status = 'enriched'
               WHERE id = ?""",
            (email, lab_blurb, faculty_url, sl_json, rn_json, prof_id),
        )


def mark_enrichment_failed(prof_id):
    with _db() as conn:
        conn.execute(
            "UPDATE professors SET status = 'enrichment_failed' WHERE id = ?",
            (prof_id,),
        )


def add_email_draft(prof_id, subject, body):
    with _db() as conn:
        cursor = conn.execute(
            "INSERT INTO emails (prof_id, subject, body) VALUES (?, ?, ?)",
            (prof_id, subject, body),
        )
        return cursor.lastrowid


def get_pending_drafts():
    with _db() as conn:
        return conn.execute(
            """SELECT e.*, p.name, p.email AS prof_email, p.university, p.country,
                      p.research_area, p.recent_papers, p.faculty_url, p.lab_blurb,
                      p.source_links, p.research_notes,
                      p.score, p.affinity_score, p.score_reasoning, p.affinity_reasoning
               FROM emails e
               JOIN professors p ON e.prof_id = p.id
               WHERE e.status = 'draft'
               ORDER BY (COALESCE(p.score, 0) + COALESCE(p.affinity_score, 0)) DESC,
                        p.score IS NULL, p.score DESC,
                        p.id ASC""",
        ).fetchall()


def get_draft_by_id(email_id):
    with _db() as conn:
        return conn.execute(
            """SELECT e.*, p.name, p.email AS prof_email, p.university, p.country,
                      p.research_area, p.recent_papers, p.faculty_url, p.lab_blurb,
                      p.source_links, p.research_notes,
                      p.score, p.affinity_score, p.score_reasoning, p.affinity_reasoning
               FROM emails e
               JOIN professors p ON e.prof_id = p.id
               WHERE e.id = ?""",
            (email_id,),
        ).fetchone()


def approve_email(email_id):
    with _db() as conn:
        conn.execute("UPDATE emails SET status = 'approved' WHERE id = ?", (email_id,))


def skip_email(email_id):
    with _db() as conn:
        conn.execute("UPDATE emails SET status = 'skipped' WHERE id = ?", (email_id,))


def update_draft(email_id, subject, body):
    with _db() as conn:
        conn.execute(
            "UPDATE emails SET subject = ?, body = ? WHERE id = ?",
            (subject, body, email_id),
        )


def get_approved_emails():
    with _db() as conn:
        return conn.execute(
            """SELECT e.*, p.name, p.email AS prof_email, p.university, p.country,
                      p.research_area, p.recent_papers, p.faculty_url, p.lab_blurb,
                      p.source_links, p.research_notes,
                      p.score, p.affinity_score, p.score_reasoning, p.affinity_reasoning
               FROM emails e
               JOIN professors p ON e.prof_id = p.id
               WHERE e.status = 'approved'""",
        ).fetchall()


def mark_sent(email_id, thread_id):
    with _db() as conn:
        conn.execute(
            "UPDATE emails SET status = 'sent', sent_at = ?, gmail_thread_id = ? WHERE id = ?",
            (datetime.now().isoformat(), thread_id, email_id),
        )


def get_stats():
    with _db() as conn:
        prof_stats = {}
        for row in conn.execute(
            "SELECT status, COUNT(*) as count FROM professors GROUP BY status"
        ).fetchall():
            prof_stats[row["status"]] = row["count"]

        email_stats = {}
        for row in conn.execute(
            "SELECT status, COUNT(*) as count FROM emails GROUP BY status"
        ).fetchall():
            email_stats[row["status"]] = row["count"]

        return {
            "professors": prof_stats,
            "emails": email_stats,
            "total_professors": sum(prof_stats.values()),
            "total_emails": sum(email_stats.values()),
        }
