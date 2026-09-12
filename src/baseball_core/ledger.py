"""Small SQLite job and artifact ledger; analytical data never lives here."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping

from .paths import contained_path


class JobLedger:
    def __init__(self, root: Path, relative_path: str | Path = "ledger/jobs.sqlite3"):
        self.root = root.resolve(strict=False)
        self.path = contained_path(self.root, relative_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA foreign_keys=ON")
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    job_type TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','running','succeeded','failed')),
                    root TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    detail_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    job_id TEXT NOT NULL REFERENCES jobs(job_id),
                    artifact_id TEXT NOT NULL,
                    relative_path TEXT NOT NULL,
                    sha256 TEXT NOT NULL CHECK(length(sha256) = 64),
                    PRIMARY KEY(job_id, artifact_id)
                );
                """
            )

    def create(self, job_id: str, job_type: str, detail: Mapping[str, Any] | None = None) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO jobs(job_id,job_type,status,root,detail_json) VALUES(?,?,?,?,?)",
                (job_id, job_type, "pending", str(self.root), json.dumps(detail or {}, sort_keys=True)),
            )

    def transition(self, job_id: str, expected: str, new: str) -> None:
        allowed = {("pending", "running"), ("running", "succeeded"), ("running", "failed")}
        if (expected, new) not in allowed:
            raise ValueError(f"invalid job transition: {expected}->{new}")
        now = datetime.now(timezone.utc).isoformat()
        started = now if new == "running" else None
        finished = now if new in {"succeeded", "failed"} else None
        with self._connection() as connection:
            cursor = connection.execute(
                """UPDATE jobs SET status=?, started_at=COALESCE(started_at,?),
                   finished_at=COALESCE(?,finished_at) WHERE job_id=? AND status=?""",
                (new, started, finished, job_id, expected),
            )
            if cursor.rowcount != 1:
                raise RuntimeError(f"job {job_id!r} is not in expected state {expected!r}")

    def add_artifact(self, job_id: str, artifact_id: str, relative_path: str, sha256: str) -> None:
        contained_path(self.root, relative_path)
        if len(sha256) != 64 or any(character not in "0123456789abcdef" for character in sha256):
            raise ValueError("artifact sha256 must be lowercase hexadecimal")
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO artifacts(job_id,artifact_id,relative_path,sha256) VALUES(?,?,?,?)",
                (job_id, artifact_id, relative_path, sha256),
            )

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        return None if row is None else dict(row)
