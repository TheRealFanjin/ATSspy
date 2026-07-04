from datetime import datetime
import sqlite3
import time
from dataclasses import asdict
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_jobs (
    job_key    TEXT PRIMARY KEY,
    company    TEXT NOT NULL,
    title      TEXT NOT NULL,
    url        TEXT NOT NULL,
    date       TEXT,
    location   TEXT,
    id         TEXT NOT NULL,        -- raw ATS id
    first_seen INTEGER NOT NULL,
    last_seen  INTEGER NOT NULL,
    alerted    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def job_key(job) -> str:
    return f"{job.company}:{job.id}"


def _coerce_date(date) -> str | None:
    if date is None:
        return None
    if isinstance(date, datetime):
        return date.isoformat()
    return str(date)


class SQLite:
    def __init__(self, path: str = "data/jobs.sqlite3"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def seen(self, job) -> bool:
        cur = self.conn.execute(
            "SELECT 1 FROM seen_jobs WHERE job_key = ? LIMIT 1", (job_key(job),)
        )
        return cur.fetchone() is not None

    def mark_seen(self, job, alerted: bool = False) -> None:
        now = int(time.time())
        d = asdict(job)
        d.pop("raw")
        d["date"] = _coerce_date(d["date"])  # datetime → ISO string
        d["job_key"] = job_key(job)
        d["first_seen"] = now
        d["last_seen"] = now
        d["alerted"] = int(alerted)

        self.conn.execute(
            """
            INSERT INTO seen_jobs
            (job_key, company, title, url, date, location, id,
             first_seen, last_seen, alerted)
            VALUES (:job_key, :company, :title, :url, :date, :location, :id,
                    :first_seen, :last_seen, :alerted) ON CONFLICT(job_key) DO
            UPDATE SET
                last_seen = excluded.last_seen,
                alerted = MAX (seen_jobs.alerted, excluded.alerted)
            """,
            d,
        )
        self.conn.commit()

    def touch(self, job) -> None:
        """Bump last_seen for a job that's still posted but already handled."""
        self.conn.execute(
            "UPDATE seen_jobs SET last_seen = ? WHERE job_key = ?",
            (int(time.time()), job_key(job)),
        )
        self.conn.commit()

    def total_seen(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM seen_jobs").fetchone()[0]

    def total_alerted(self) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM seen_jobs WHERE alerted = 1"
        ).fetchone()[0]

    def was_alerted(self, job) -> bool:
        cur = self.conn.execute(
            "SELECT alerted FROM seen_jobs WHERE job_key = ? LIMIT 1", (job_key(job),)
        )
        row = cur.fetchone()
        return bool(row[0]) if row else False

    def get_cursor(self, name: str) -> int:
        """Read a persisted rotation cursor (0 if unset)."""
        cur = self.conn.execute(
            "SELECT value FROM kv WHERE key = ?", (f"cursor:{name}",)
        )
        row = cur.fetchone()
        return int(row[0]) if row else 0

    def set_cursor(self, name: str, value: int) -> None:
        self.conn.execute(
            "INSERT INTO kv (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (f"cursor:{name}", str(value)),
        )
        self.conn.commit()

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
