import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Callable, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .providers import LiveProviders
from .repository import dump, identifier, timestamp
from .triage import InputError, build_report


class TriageRun(BaseModel):
    mode: Literal["live", "replay"] = "replay"


class ReviewAction(BaseModel):
    action: Literal["edit", "approve", "reject"]
    revision: int = Field(ge=0)
    text: str | None = Field(default=None, max_length=12000)


class TriageStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, report TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS work_orders (
                    run_id TEXT NOT NULL REFERENCES runs(id), job_id TEXT NOT NULL, text TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('draft', 'approved', 'rejected')),
                    revision INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, job_id)
                );
                CREATE TABLE IF NOT EXISTS review_events (
                    id INTEGER PRIMARY KEY, run_id TEXT NOT NULL, job_id TEXT NOT NULL,
                    action TEXT NOT NULL, text TEXT NOT NULL, occurred_at TEXT NOT NULL,
                    FOREIGN KEY (run_id, job_id) REFERENCES work_orders(run_id, job_id)
                );
            """)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db

    def save(self, report: dict) -> dict:
        run_id, created = identifier(), timestamp()
        with self.connection() as db:
            db.execute("INSERT INTO runs VALUES (?, ?, ?)", (run_id, created, dump(report)))
            db.executemany(
                "INSERT INTO work_orders (run_id, job_id, text, status, updated_at) VALUES (?, ?, ?, 'draft', ?)",
                [(run_id, group["id"], group["draft"], created) for group in report["groups"]],
            )
        return self.get(run_id)

    def get(self, run_id: str | None = None) -> dict | None:
        with self.connection() as db:
            if run_id is None:
                row = db.execute("SELECT * FROM runs ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
            else:
                row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if row is None:
                return None
            report = json.loads(row["report"])
            reviews = {
                entry["job_id"]: dict(entry) for entry in db.execute(
                    "SELECT job_id, text, status, revision, updated_at FROM work_orders WHERE run_id=?", (row["id"],),
                )
            }
            for group in report["groups"]:
                group["review"] = reviews[group["id"]]
            return {"id": row["id"], "created_at": row["created_at"], **report}

    def review(self, run_id: str, job_id: str, action: ReviewAction) -> dict:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT job_id, text, status, revision, updated_at FROM work_orders WHERE run_id=? AND job_id=?",
                (run_id, job_id),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "That work order was not found.")
            if row["status"] != "draft" or row["revision"] != action.revision:
                raise HTTPException(409, "This work order has changed. Refresh the report before reviewing it.")
            text = row["text"]
            status = {"edit": "draft", "approve": "approved", "reject": "rejected"}[action.action]
            if action.action == "edit":
                if not action.text or not action.text.strip():
                    raise HTTPException(422, "Enter the work order text before saving.")
                text = action.text.strip()
            elif action.text is not None:
                raise HTTPException(422, "Save text edits before making a review decision.")
            now = timestamp()
            db.execute(
                """UPDATE work_orders SET text=?, status=?, revision=revision+1, updated_at=?
                   WHERE run_id=? AND job_id=?""",
                (text, status, now, run_id, job_id),
            )
            db.execute(
                "INSERT INTO review_events (run_id, job_id, action, text, occurred_at) VALUES (?, ?, ?, ?, ?)",
                (run_id, job_id, action.action, text, now),
            )
            return {"job_id": job_id, "text": text, "status": status, "revision": row["revision"] + 1, "updated_at": now}


def triage_routes(
    store: TriageStore, folder: Path, live_provider: Callable[[], LiveProviders] | None,
) -> APIRouter:
    router = APIRouter(prefix="/triage")

    @router.post("/runs", status_code=201)
    def run(body: TriageRun):
        try:
            return store.save(build_report(folder, body.mode, live_provider))
        except InputError as exc:
            raise HTTPException(422, str(exc)) from None

    @router.get("/runs/latest")
    def latest():
        return store.get()

    @router.get("/runs/{run_id}")
    def get(run_id: str):
        report = store.get(run_id)
        if report is None:
            raise HTTPException(404, "That triage report was not found.")
        return report

    @router.patch("/runs/{run_id}/work-orders/{job_id}")
    def review(run_id: str, job_id: str, body: ReviewAction):
        return store.review(run_id, job_id, body)

    return router
