"""The database: one SQLite file with every quiz and every answer.

An *attempt* is one run through a section's questions. The order of the
questions is fixed when it starts, and each answer is kept with a copy of the
question's text and its right answer, so that a student's history stays
readable even after the content changes. A student has at most one unfinished
attempt per section; starting a new one abandons it (it is kept, marked as
abandoned).
"""

# Copyright (C) 2026 Nadav Har'El
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts (
    id           INTEGER PRIMARY KEY,
    student      TEXT NOT NULL,     -- email address, or 'local'
    section      TEXT NOT NULL,     -- 'chapter/section'
    seed         TEXT NOT NULL,     -- fixes the order of each question's choices
    questions    TEXT NOT NULL,     -- JSON: the question ids, in the order asked
    started_at   TEXT NOT NULL,     -- ISO 8601, UTC
    finished_at  TEXT,
    abandoned_at TEXT
);
CREATE INDEX IF NOT EXISTS attempts_student ON attempts(student, section);

CREATE TABLE IF NOT EXISTS answers (
    attempt_id  INTEGER NOT NULL REFERENCES attempts(id),
    pos         INTEGER NOT NULL,   -- 0 for the first question asked
    question_id TEXT NOT NULL,
    question    TEXT NOT NULL,      -- the question as it was asked
    chosen      TEXT NOT NULL,      -- the answer the student picked
    answer      TEXT NOT NULL,      -- the right answer at the time
    correct     INTEGER NOT NULL,
    answered_at TEXT NOT NULL,
    PRIMARY KEY (attempt_id, pos)
);
"""

_SELECT = """
SELECT a.*,
       (SELECT COUNT(*) FROM answers WHERE attempt_id = a.id) AS answered,
       (SELECT COALESCE(SUM(correct), 0) FROM answers WHERE attempt_id = a.id) AS right
FROM attempts a
"""


@dataclass(frozen=True)
class Attempt:
    id: int
    student: str
    section: str
    seed: str
    questions: tuple[str, ...]
    started_at: str
    finished_at: str | None
    abandoned_at: str | None
    answered: int
    right: int

    @property
    def total(self) -> int:
        return len(self.questions)

    @property
    def is_open(self) -> bool:
        return self.finished_at is None and self.abandoned_at is None

    @property
    def percent(self) -> int:
        return round(100 * self.right / self.total) if self.total else 0


@dataclass(frozen=True)
class Answer:
    pos: int
    question_id: str
    question: str
    chosen: str
    answer: str
    correct: bool
    answered_at: str


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    # isolation_level=None: we open transactions ourselves, with BEGIN
    # IMMEDIATE, so two writers never deadlock upgrading a read lock.
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
    finally:
        conn.close()


def _attempt(row: sqlite3.Row | None) -> Attempt | None:
    if row is None:
        return None
    return Attempt(
        id=row["id"], student=row["student"], section=row["section"],
        seed=row["seed"], questions=tuple(json.loads(row["questions"])),
        started_at=row["started_at"], finished_at=row["finished_at"],
        abandoned_at=row["abandoned_at"], answered=row["answered"],
        right=row["right"],
    )


def start(conn: sqlite3.Connection, student: str, section: str,
          question_ids: list[str]) -> int:
    """A new attempt, abandoning the student's unfinished one in that section."""
    t = now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "UPDATE attempts SET abandoned_at = ? WHERE student = ? AND section = ?"
            " AND finished_at IS NULL AND abandoned_at IS NULL",
            (t, student, section))
        cur = conn.execute(
            "INSERT INTO attempts (student, section, seed, questions, started_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (student, section, secrets.token_hex(8), json.dumps(question_ids), t))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return cur.lastrowid


def get(conn: sqlite3.Connection, attempt_id: int) -> Attempt | None:
    return _attempt(conn.execute(_SELECT + " WHERE a.id = ?", (attempt_id,)).fetchone())


def open_attempt(conn: sqlite3.Connection, student: str, section: str) -> Attempt | None:
    return _attempt(conn.execute(
        _SELECT + " WHERE a.student = ? AND a.section = ?"
        " AND a.finished_at IS NULL AND a.abandoned_at IS NULL"
        " ORDER BY a.id DESC LIMIT 1", (student, section)).fetchone())


def finished(conn: sqlite3.Connection, student: str, section: str,
             limit: int = 20) -> list[Attempt]:
    """The student's finished attempts in a section, newest first."""
    rows = conn.execute(
        _SELECT + " WHERE a.student = ? AND a.section = ? AND a.finished_at IS NOT NULL"
        " ORDER BY a.id DESC LIMIT ?", (student, section, limit)).fetchall()
    return [_attempt(r) for r in rows]


def latest(conn: sqlite3.Connection, student: str) -> dict[str, Attempt]:
    """The student's latest quiz in each section, finished or not (one given
    up for a new one does not count)."""
    rows = conn.execute(
        _SELECT + " WHERE a.id IN (SELECT MAX(id) FROM attempts WHERE student = ?"
        " AND abandoned_at IS NULL GROUP BY section)", (student,)).fetchall()
    return {r["section"]: _attempt(r) for r in rows}


def answered_questions(conn: sqlite3.Connection, student: str,
                       except_section: str) -> list[tuple[str, str]]:
    """Every question the student ever answered, as (section, question id),
    in the attempts of all sections but one."""
    rows = conn.execute(
        "SELECT DISTINCT a.section, n.question_id FROM answers n"
        " JOIN attempts a ON a.id = n.attempt_id"
        " WHERE a.student = ? AND a.section != ?", (student, except_section))
    return [(r["section"], r["question_id"]) for r in rows]


def latest_finished(conn: sqlite3.Connection, student: str) -> dict[str, Attempt]:
    """The student's latest finished quiz in each section."""
    rows = conn.execute(
        _SELECT + " WHERE a.id IN (SELECT MAX(id) FROM attempts WHERE student = ?"
        " AND finished_at IS NOT NULL GROUP BY section)", (student,)).fetchall()
    return {r["section"]: _attempt(r) for r in rows}


def answers(conn: sqlite3.Connection, attempt_id: int) -> list[Answer]:
    rows = conn.execute(
        "SELECT * FROM answers WHERE attempt_id = ? ORDER BY pos", (attempt_id,))
    return [Answer(r["pos"], r["question_id"], r["question"], r["chosen"],
                   r["answer"], bool(r["correct"]), r["answered_at"]) for r in rows]


def answer(conn: sqlite3.Connection, attempt_id: int, pos: int) -> Answer | None:
    r = conn.execute("SELECT * FROM answers WHERE attempt_id = ? AND pos = ?",
                     (attempt_id, pos)).fetchone()
    if r is None:
        return None
    return Answer(r["pos"], r["question_id"], r["question"], r["chosen"],
                  r["answer"], bool(r["correct"]), r["answered_at"])


def record(conn: sqlite3.Connection, attempt_id: int, pos: int, question_id: str,
           question: str, chosen: str, right_answer: str) -> bool:
    """Record the answer to question ``pos``; the last one finishes the
    attempt. False, and nothing recorded, if the attempt is not open or ``pos``
    is not its next question (a form sent twice, or from an old page)."""
    t = now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        a = get(conn, attempt_id)
        if a is None or not a.is_open or pos != a.answered or pos >= a.total:
            conn.execute("ROLLBACK")
            return False
        conn.execute(
            "INSERT INTO answers VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (attempt_id, pos, question_id, question, chosen, right_answer,
             int(chosen == right_answer), t))
        if pos + 1 == a.total:
            conn.execute("UPDATE attempts SET finished_at = ? WHERE id = ?",
                         (t, attempt_id))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return True


def replace_remaining(conn: sqlite3.Connection, attempt_id: int,
                      question_ids: list[str]) -> None:
    """After questions were removed from the content: set the attempt's
    questions, finishing it if all that are left were answered, or abandoning
    it if none were."""
    t = now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        a = get(conn, attempt_id)
        if a is not None and a.is_open:
            conn.execute("UPDATE attempts SET questions = ? WHERE id = ?",
                         (json.dumps(question_ids), attempt_id))
            if not question_ids:
                conn.execute("UPDATE attempts SET abandoned_at = ? WHERE id = ?",
                             (t, attempt_id))
            elif a.answered >= len(question_ids):
                conn.execute("UPDATE attempts SET finished_at = ? WHERE id = ?",
                             (t, attempt_id))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
