"""SQLite-backed project board for Facts, Intents, and Hints."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

ENTRY_KINDS = frozenset({"fact", "intent", "hint"})


class NotFoundError(LookupError):
    """Raised when a project does not exist."""


class ValidationError(ValueError):
    """Raised when a request contains invalid data."""


class Blackboard:
    """Persist project state and append-only board entries in SQLite."""

    def __init__(self, database: str | Path) -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(
                """
                PRAGMA foreign_keys = ON;
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    origin TEXT NOT NULL,
                    goal TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'completed')),
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE TABLE IF NOT EXISTS entries (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL CHECK (kind IN ('fact', 'intent', 'hint')),
                    content TEXT NOT NULL,
                    source TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    metadata TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS entries_by_project
                    ON entries(project_id, created_at, id);
                """
            )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @staticmethod
    def _required_text(value: Any, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValidationError(f"{field} must be a non-empty string")
        return value.strip()

    def create_project(self, title: Any, origin: Any, goal: Any) -> dict[str, Any]:
        title = self._required_text(title, "title")
        origin = self._required_text(origin, "origin")
        goal = self._required_text(goal, "goal")
        project_id = str(uuid4())
        with self._lock:
            self._db.execute(
                "INSERT INTO projects (id, title, origin, goal) VALUES (?, ?, ?, ?)",
                (project_id, title, origin, goal),
            )
            self._db.commit()
            return self._project(project_id)

    def add_entry(
        self,
        project_id: str,
        kind: str,
        content: Any,
        source: Any = None,
        metadata: Any = None,
    ) -> dict[str, Any]:
        if not isinstance(kind, str) or kind not in ENTRY_KINDS:
            raise ValidationError("kind must be fact, intent, or hint")
        content = self._required_text(content, "content")
        if source is None:
            source = "human" if kind == "hint" else "agent"
        source = self._required_text(source, "source")
        if metadata is None:
            metadata = {}
        if not isinstance(metadata, dict):
            raise ValidationError("metadata must be a JSON object")
        entry_id = str(uuid4())
        with self._lock:
            if self._db.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone() is None:
                raise NotFoundError(f"project {project_id} not found")
            self._db.execute(
                """
                INSERT INTO entries (id, project_id, kind, content, source, metadata)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (entry_id, project_id, kind, content, source, json.dumps(metadata)),
            )
            self._db.commit()
            row = self._db.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
            return self._entry(row)

    def complete_project(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            cursor = self._db.execute(
                "UPDATE projects SET status = 'completed' WHERE id = ?", (project_id,)
            )
            if cursor.rowcount == 0:
                raise NotFoundError(f"project {project_id} not found")
            self._db.commit()
            return self._project(project_id)

    def list_projects(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                """
                SELECT projects.*,
                    (SELECT COUNT(*) FROM entries WHERE entries.project_id = projects.id) AS entry_count
                FROM projects
                ORDER BY created_at DESC, id
                """
            ).fetchall()
            return [dict(row) for row in rows]

    def get_board(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            project = self._project(project_id)
            rows = self._db.execute(
                "SELECT * FROM entries WHERE project_id = ? ORDER BY created_at, id",
                (project_id,),
            ).fetchall()
            return {"project": project, "entries": [self._entry(row) for row in rows]}

    def _project(self, project_id: str) -> dict[str, Any]:
        row = self._db.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        return dict(row)

    @staticmethod
    def _entry(row: sqlite3.Row) -> dict[str, Any]:
        entry = dict(row)
        entry["metadata"] = json.loads(entry["metadata"])
        return entry
