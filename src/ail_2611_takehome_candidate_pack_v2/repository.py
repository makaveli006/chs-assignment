import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .analytics import MessageAnalytics


class MissingRecord(Exception):
    pass


class ApprovalError(Exception):
    pass


def identifier() -> str:
    return uuid4().hex


def timestamp() -> str:
    return datetime.now(UTC).isoformat()


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


class Repository:
    def __init__(self, path: Path, default_mode: str = "live") -> None:
        self.path = path
        self.default_mode = default_mode
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS active_demo (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    session_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL, sender TEXT NOT NULL,
                    mode TEXT CHECK (mode IN ('live', 'replay'))
                );
                CREATE TABLE IF NOT EXISTS messages (
                    seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id),
                    role TEXT NOT NULL, text TEXT NOT NULL, language TEXT NOT NULL,
                    attachments TEXT NOT NULL, created_at TEXT NOT NULL, analytics TEXT, text_model TEXT, stt_model TEXT
                );
                CREATE TABLE IF NOT EXISTS processed_turns (
                    message_id TEXT PRIMARY KEY, reply_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tickets (
                    id TEXT PRIMARY KEY, conversation_id TEXT UNIQUE NOT NULL REFERENCES conversations(id),
                    body TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    ticket_id TEXT PRIMARY KEY REFERENCES tickets(id),
                    visit_at TEXT NOT NULL, callback_completed INTEGER NOT NULL,
                    confirmed_at TEXT NOT NULL, message_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit (
                    seq INTEGER PRIMARY KEY, session_id TEXT NOT NULL, at TEXT NOT NULL,
                    event TEXT NOT NULL, data TEXT NOT NULL
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            message_columns = {row["name"] for row in db.execute("PRAGMA table_info(messages)")}
            if "analytics" not in message_columns:
                db.execute("ALTER TABLE messages ADD COLUMN analytics TEXT")
            if "text_model" not in message_columns:
                db.execute("ALTER TABLE messages ADD COLUMN text_model TEXT")
            if "stt_model" not in message_columns:
                db.execute("ALTER TABLE messages ADD COLUMN stt_model TEXT")
            if "mode" not in {row["name"] for row in db.execute("PRAGMA table_info(conversations)")}:
                db.execute("ALTER TABLE conversations ADD COLUMN mode TEXT CHECK (mode IN ('live', 'replay'))")
                for row in db.execute("SELECT data FROM audit WHERE event='turn_completed' ORDER BY seq"):
                    event = json.loads(row["data"])
                    sources = [call.get("source") for call in event.get("tools", []) if call.get("source")]
                    if sources:
                        previous_mode = "replay" if "ReplayProviders" in sources else "live"
                        db.execute(
                            "UPDATE conversations SET mode=? WHERE id=? AND mode IS NULL",
                            (previous_mode, event["conversation_id"]),
                        )
            db.execute("INSERT OR IGNORE INTO active_demo VALUES (1, ?)", (identifier(),))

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

    def _session(self, db: sqlite3.Connection) -> str:
        return db.execute("SELECT session_id FROM active_demo WHERE singleton=1").fetchone()[0]

    def reset(self) -> str:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            old, new = self._session(db), identifier()
            db.execute("UPDATE active_demo SET session_id=? WHERE singleton=1", (new,))
            self._event(db, new, "demo_reset", {"prior_session_id": old})
        return new

    def start(self, sender: str, mode: str | None = None) -> str:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            chat_id, session = identifier(), self._session(db)
            selected = mode or self.default_mode
            db.execute("INSERT INTO conversations (id, session_id, sender, mode) VALUES (?, ?, ?, ?)",
                       (chat_id, session, sender, selected))
            self._event(db, session, "conversation_started", {"conversation_id": chat_id, "sender": sender, "mode": selected})
        return chat_id

    def _conversation(self, db: sqlite3.Connection, chat_id: str) -> sqlite3.Row:
        record = db.execute(
            "SELECT * FROM conversations WHERE id=? AND session_id=?", (chat_id, self._session(db))
        ).fetchone()
        if record is None:
            raise MissingRecord
        return record

    def conversation(self, chat_id: str) -> dict:
        with self.connection() as db:
            chat = dict(self._conversation(db, chat_id))
            chat.pop("session_id")
            chat["mode"] = chat["mode"] or self.default_mode
            rows = db.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY seq", (chat_id,))
            chat["messages"] = [self._public_message(row) for row in rows]
            pending = db.execute(
                """SELECT m.id FROM messages m LEFT JOIN processed_turns p ON p.message_id=m.id
                   WHERE m.conversation_id=? AND m.role='customer' AND p.message_id IS NULL""", (chat_id,)
            ).fetchone()
            chat["pending_message_id"] = pending["id"] if pending else None
            return chat

    def _public_message(self, row: sqlite3.Row) -> dict:
        message = {
            "id": row["id"], "role": row["role"], "text": row["text"], "language": row["language"],
            "created_at": row["created_at"],
            "attachments": [
                {key: item[key] for key in ("id", "name", "type")} for item in json.loads(row["attachments"])
            ],
        }
        if row["analytics"] is not None:
            message["analytics"] = json.loads(row["analytics"])
        if row["text_model"] is not None:
            message["text_model"] = row["text_model"]
        if row["stt_model"] is not None:
            message["stt_model"] = row["stt_model"]
        return message

    def pending_input(self, chat_id: str, message_id: str) -> tuple[dict, bool] | None:
        with self.connection() as db:
            self._conversation(db, chat_id)
            record = db.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
            if record is None:
                return None
            if record["conversation_id"] != chat_id or record["role"] != "customer":
                raise ApprovalError("Message ID is already in use.")
            done = db.execute("SELECT 1 FROM processed_turns WHERE message_id=?", (message_id,)).fetchone()
            return {
                "text": record["text"], "attachments": json.loads(record["attachments"]), "text_model": record["text_model"],
                "stt_model": record["stt_model"],
            }, bool(done)

    def save_input(
        self, chat_id: str, message_id: str, text: str, attachments: list[dict], text_model: str | None = None,
        *, stt_model: str | None = None,
    ) -> dict:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            chat = self._conversation(db, chat_id)
            previous = db.execute(
                """SELECT m.id FROM messages m LEFT JOIN processed_turns p ON p.message_id=m.id
                   WHERE m.conversation_id=? AND m.role='customer' AND p.message_id IS NULL""", (chat_id,)
            ).fetchone()
            if previous is not None:
                raise ApprovalError("Retry the previous message before starting a new turn.")
            self._message(db, message_id, chat_id, "customer", text, "und", attachments, text_model=text_model,
                          stt_model=stt_model)
            self._event(db, chat["session_id"], "customer_message", {
                "conversation_id": chat_id, "message_id": message_id, "text": text, "attachments": attachments,
                "text_model": text_model, "stt_model": stt_model,
            })
            return dict(chat)

    def _ticket_context(self, db: sqlite3.Connection, chat_id: str) -> dict | None:
        row = db.execute(
            """SELECT t.*, a.visit_at FROM tickets t LEFT JOIN approvals a ON a.ticket_id=t.id
               WHERE t.conversation_id=?""", (chat_id,)
        ).fetchone()
        return self._ticket(row) if row else None

    def _ticket(self, row: sqlite3.Row) -> dict:
        return {
            "id": row["id"], "conversation_id": row["conversation_id"], "ticket": json.loads(row["body"]),
            "updated_at": row["updated_at"], "visit_at": row["visit_at"],
        }

    def complete_turn(self, chat_id: str, message_id: str, result: dict) -> None:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            chat = self._conversation(db, chat_id)
            if db.execute("SELECT 1 FROM processed_turns WHERE message_id=?", (message_id,)).fetchone():
                return
            previous = self._ticket_context(db, chat_id)
            ticket_id = previous["id"] if previous else None
            ticket = result["ticket"]
            if ticket is not None:
                ticket_id = ticket_id or f"CHS-{identifier()[:8].upper()}"
                db.execute(
                    """INSERT INTO tickets VALUES (?, ?, ?, ?)
                       ON CONFLICT(conversation_id) DO UPDATE SET body=excluded.body, updated_at=excluded.updated_at""",
                    (ticket_id, chat_id, dump(ticket), timestamp()),
                )
            language = result.get("customer_language") or (ticket or {}).get("customer_language") or result["reply_language"]
            reply_id = identifier()
            analytics = result["analytics"]
            db.execute("UPDATE messages SET language=?, analytics=? WHERE id=?", (
                language, dump(analytics["customer"]), message_id,
            ))
            self._message(db, reply_id, chat_id, "assistant", result["reply"], result["reply_language"], [], analytics["assistant"])
            db.execute("INSERT INTO processed_turns VALUES (?, ?)", (message_id, reply_id))
            self._event(db, chat["session_id"], "turn_completed", {
                "conversation_id": chat_id, "message_id": message_id, "ticket_id": ticket_id,
                "tools": result["tools"], "reply": result["reply"],
                "ticket": ticket if ticket is not None else (previous or {}).get("ticket"),
            })

    def queue(self) -> list[dict]:
        with self.connection() as db:
            rows = db.execute(
                """SELECT t.*, a.visit_at FROM tickets t JOIN conversations c ON c.id=t.conversation_id
                   LEFT JOIN approvals a ON a.ticket_id=t.id WHERE c.session_id=? ORDER BY t.updated_at DESC""",
                (self._session(db),),
            )
            tickets = [self._ticket(row) for row in rows]
        return sorted(tickets, key=lambda row: (
            row["ticket"]["status"] != "escalated_to_human_now", row["visit_at"] is not None,
            row["ticket"]["urgency_suggested"],
        ))

    def confirm(self, ticket_id: str, visit_at: str, callback: bool, reply) -> dict:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT t.*, c.session_id, c.mode, a.visit_at FROM tickets t JOIN conversations c ON c.id=t.conversation_id
                   LEFT JOIN approvals a ON a.ticket_id=t.id WHERE t.id=? AND c.session_id=?""",
                (ticket_id, self._session(db)),
            ).fetchone()
            if row is None:
                raise MissingRecord
            data = self._ticket(row)
            if data["visit_at"]:
                return data
            ticket = data["ticket"]
            if ticket["status"] == "needs_info":
                raise ApprovalError("Collect the missing details before booking this ticket.")
            if not ticket["customer_verified"] and not callback:
                raise ApprovalError("Complete and record the callback before booking.")
            text, language = reply(ticket["customer_language"], row["mode"] or self.default_mode)
            message_id, now = identifier(), timestamp()
            self._message(db, message_id, row["conversation_id"], "dispatcher", text, language, [])
            db.execute("INSERT INTO approvals VALUES (?, ?, ?, ?, ?)", (ticket_id, visit_at, callback, now, message_id))
            self._event(db, row["session_id"], "dispatcher_confirmed", {
                "ticket_id": ticket_id, "visit_at": visit_at, "callback_completed": callback, "reply": text,
            })
            data["visit_at"] = visit_at
            return data

    def attachment(self, chat_id: str, attachment_id: str) -> dict:
        with self.connection() as db:
            self._conversation(db, chat_id)
            rows = db.execute("SELECT attachments FROM messages WHERE conversation_id=?", (chat_id,))
            for row in rows:
                for attachment in json.loads(row["attachments"]):
                    if attachment["id"] == attachment_id:
                        return attachment
        raise MissingRecord

    def speech_message(self, chat_id: str, message_id: str) -> dict:
        with self.connection() as db:
            chat = self._conversation(db, chat_id)
            row = db.execute(
                """SELECT text, language FROM messages
                   WHERE id=? AND conversation_id=? AND role IN ('assistant', 'dispatcher')""",
                (message_id, chat_id),
            ).fetchone()
            if row is None:
                raise MissingRecord
            return {**dict(row), "mode": chat["mode"] or self.default_mode}

    def record_speech(self, chat_id: str, message_id: str, model: str, status: str, calls: list[dict]) -> None:
        with self.connection() as db:
            chat = self._conversation(db, chat_id)
            self._event(db, chat["session_id"], "voice_reply_generated", {
                "conversation_id": chat_id, "message_id": message_id, "model": model, "status": status, "calls": calls,
            })

    def audit_events(self) -> list[dict]:
        with self.connection() as db:
            return [{**dict(row), "data": json.loads(row["data"])} for row in db.execute("SELECT * FROM audit ORDER BY seq")]

    def _message(
        self, db, message_id, chat_id, role, text, language, attachments,
        analytics: MessageAnalytics | None = None, *, text_model: str | None = None, stt_model: str | None = None,
    ) -> None:
        db.execute(
            """INSERT INTO messages (id, conversation_id, role, text, language, attachments, created_at, analytics, text_model, stt_model)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (message_id, chat_id, role, text, language, dump(attachments), timestamp(),
             dump(analytics) if analytics else None, text_model, stt_model),
        )

    def _event(self, db, session, event, data) -> None:
        db.execute(
            "INSERT INTO audit (session_id, at, event, data) VALUES (?, ?, ?, ?)",
            (session, timestamp(), event, dump(data)),
        )
