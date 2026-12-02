from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from .analysis import analyze, validate_report
from .models import Attempt, Coaching, Report


@dataclass(frozen=True)
class Media:
    id: str
    mime: str
    data: bytes


class Conflict(ValueError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def setup(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path.touch(mode=0o600, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS attempts (
                  id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
                  question TEXT NOT NULL, method TEXT NOT NULL, sample INTEGER NOT NULL,
                  created TEXT NOT NULL, state TEXT NOT NULL, revision INTEGER NOT NULL,
                  reviewed TEXT, report TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS attempts_owner ON attempts(owner, created);
                CREATE INDEX IF NOT EXISTS attempts_state ON attempts(state, created);
                CREATE TABLE IF NOT EXISTS media (
                  attempt TEXT NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
                  id TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL, PRIMARY KEY(attempt, id)
                );
            """)

    @staticmethod
    def _attempt(row) -> Attempt:
        fields = dict(row)
        del fields["owner"]
        fields["report"] = Report.model_validate_json(fields["report"])
        return Attempt.model_validate(fields)

    def create(self, owner: str, title: str, question: str, method: str, sample: bool,
               report: Report, media: list[Media]) -> str:
        validate_report(report)
        identifier = uuid4().hex
        with self.connection() as db:
            db.execute("INSERT INTO attempts VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, NULL, ?)",
                       (identifier, owner, title, question, method, int(sample), now(), "draft", report.model_dump_json()))
            db.executemany("INSERT INTO media VALUES (?, ?, ?, ?)",
                           [(identifier, item.id, item.mime, item.data) for item in media])
        return identifier

    def get(self, identifier: str, owner: str, mentor: bool = False) -> Attempt | None:
        with self.connection() as db:
            row = db.execute(
                "SELECT * FROM attempts WHERE id=? AND (owner=? OR (? AND state != 'draft'))",
                (identifier, owner, mentor),
            ).fetchone()
        return self._attempt(row) if row else None

    def list(self, owner: str, queue: bool = False, mentor: bool = False):
        where = "(? AND state != 'draft') OR (owner=? AND sample=1 AND state != 'draft')" if queue else "owner=?"
        params = (mentor, owner) if queue else (owner,)
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                f"""SELECT id, title, created, state, sample, method,
                    json_extract(report, '$.rubric[0].score') AS structure,
                    json_extract(report, '$.rubric[1].score') AS specificity,
                    json_extract(report, '$.rubric[2].score') AS relevance,
                    json_extract(report, '$.rubric[3].score') AS contribution
                    FROM attempts WHERE {where}
                    ORDER BY CASE WHEN state='in_review' THEN 0 ELSE 1 END, created DESC, rowid DESC LIMIT 100""",
                params,
            )]

    def submit(self, identifier: str, owner: str):
        with self.connection() as db:
            updated = db.execute("""UPDATE attempts SET state='in_review', revision=revision+1
                                  WHERE id=? AND owner=? AND state='draft'""", (identifier, owner))
            if updated.rowcount != 1:
                raise Conflict("This attempt has already been submitted for review.")

    def review(self, attempt: Attempt, revision: int, coaching: Coaching, approve: bool,
               confirmed: set[str]):
        sources = [
            source.model_copy(update={"confirmed": source.id in confirmed})
            if source.kind == "project" and not attempt.sample else source
            for source in attempt.report.sources
        ]
        report = analyze(sources, attempt.question).model_copy(update={"coaching": coaching})
        validate_report(report)
        with self.connection() as db:
            updated = db.execute("""UPDATE attempts SET report=?, state=?, revision=revision+1, reviewed=?
                                  WHERE id=? AND state!='draft' AND revision=?""",
                                 (report.model_dump_json(), "approved" if approve else "in_review",
                                  now() if approve else None, attempt.id, revision))
            if updated.rowcount != 1:
                raise Conflict("Another review changed this attempt. Reload and try again.")

    def media(self, attempt: Attempt, media_id: str) -> Media | None:
        with self.connection() as db:
            row = db.execute("SELECT mime, data FROM media WHERE attempt=? AND id=?",
                             (attempt.id, media_id)).fetchone()
        return Media(media_id, row["mime"], row["data"]) if row else None


def persistent_secret(path: Path) -> str:
    from secrets import token_urlsafe
    configured = os.environ.get("CAREERBRIDGE_SESSION_SECRET", "").strip()
    if configured:
        if len(configured) < 32:
            raise RuntimeError("CAREERBRIDGE_SESSION_SECRET must contain at least 32 characters.")
        return configured
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return path.read_text().strip()
    with os.fdopen(fd, "w") as file:
        value = token_urlsafe(48)
        file.write(value)
    return value
