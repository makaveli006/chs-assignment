import asyncio
import json
import logging
import re
import sqlite3
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import partial
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Annotated, Callable
from uuid import UUID

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel, Field

from .analytics import collect_provider_calls
from .contracts import ConfirmVisit, StartConversation
from .providers import LiveProviders, ProviderFailure, Providers, TextModel
from .replies import TEMPLATES, render
from .repository import ApprovalError, MissingRecord, Repository, identifier
from .speech import MAX_VOICE_TEXT, VOICE, SpeechProviders
from .triage_store import TriageStore, triage_routes
from .workflow import DUBAI, IntakeWorkflow, Registry, ReportProgress, Stage, phone_number


MAX_FILE = 8 * 1024 * 1024
MAX_BODY = 2 * MAX_FILE + 64 * 1024
MISSING_DETAIL = "This item is not in the current demo session."
logger = logging.getLogger(__name__)


class PlaySpeech(BaseModel):
    model: str = Field(min_length=1, max_length=100)


def media_format(blob: bytes) -> tuple[str, str, str]:
    if blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "image/png", ".png"
    if blob.startswith(b"\xff\xd8\xff"):
        return "image", "image/jpeg", ".jpg"
    if blob.startswith(b"OggS"):
        return "voice", "audio/ogg", ".ogg"
    if blob.startswith(b"RIFF") and blob[8:12] == b"WEBP":
        return "image", "image/webp", ".webp"
    if blob.startswith(b"RIFF") and blob[8:12] == b"WAVE":
        return "voice", "audio/wav", ".wav"
    if blob.startswith(b"ID3") or (len(blob) > 2 and blob[0] == 0xFF and blob[1] & 0xE0 == 0xE0):
        return "voice", "audio/mpeg", ".mp3"
    raise HTTPException(415, "Attach a PNG, JPEG, WebP, Ogg, WAV or MP3 file.")


def create_app(
    sample_dir: Path, runtime: Path, providers: Providers | Callable[[], Providers], mode: str,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    *, alternate_providers: dict[str, Callable[[], Providers]] | None = None,
    live_text_models: Sequence[TextModel] = (),
    triage_live_provider: Callable[[], LiveProviders] | None = None,
    speech_providers: SpeechProviders | None = None,
) -> FastAPI:
    registry = Registry(sample_dir)
    db_path = runtime / "chs_demo.sqlite3"
    files = runtime / "uploads"
    files.mkdir(parents=True, exist_ok=True)
    repo = Repository(db_path, default_mode=mode)
    locks = [Lock() for _ in range(32)]
    speech = speech_providers or SpeechProviders({})
    speech_locks = [Lock() for _ in range(16)]
    sources = {**(alternate_providers or {}), mode: providers}
    models = {model["id"]: model for model in live_text_models} if "live" in sources else {}
    default_text_model = next(iter(models), None)
    workflow_lock = Lock()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        connection = sqlite3.connect(db_path, timeout=10, check_same_thread=False)
        try:
            app.state.checkpointer = SqliteSaver(connection)
            app.state.workflows = {}
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="chs-turn") as executor:
                app.state.turn_executor = executor
                yield
        finally:
            connection.close()

    app = FastAPI(title="CHS service desk simulator", lifespan=lifespan)
    app.include_router(triage_routes(TriageStore(runtime / "chs_triage.sqlite3"), sample_dir.parent / "partB", triage_live_provider))

    def intake_for(selected: str) -> IntakeWorkflow:
        if selected not in sources:
            raise HTTPException(422, "This provider mode is unavailable.")
        with workflow_lock:
            if selected not in app.state.workflows:
                source = sources[selected]
                try:
                    provider = source() if callable(source) else source
                except ProviderFailure as exc:
                    raise HTTPException(503, str(exc)) from None
                app.state.workflows[selected] = IntakeWorkflow(
                    registry, provider, now, app.state.checkpointer, live=selected == "live",
                )
            return app.state.workflows[selected]

    def select_text_model(conversation_mode: str, requested: str | None) -> str | None:
        if conversation_mode != "live":
            if requested is not None:
                raise HTTPException(422, "Choose a text model in Live mode.")
            return None
        if requested is not None and requested not in models:
            raise HTTPException(422, "That text model is unavailable. Choose another model.")
        return requested or default_text_model

    def select_stt(conversation_mode: str, requested: str | None, uploads: list[tuple[bytes, dict]]) -> str | None:
        voice_formats = {item["mime"] for _, item in uploads if item["type"] == "voice"}
        if not voice_formats:
            return None
        if conversation_mode != "live":
            if requested is not None:
                raise HTTPException(422, "Choose a speech-to-text model in Live mode.")
            return None
        selected = requested or speech.default_stt
        if selected is None:
            return None
        option = speech.stt.get(selected)
        if option is None:
            raise HTTPException(422, "That speech-to-text model is unavailable.")
        if not voice_formats.issubset(option.formats):
            raise HTTPException(415, f"{option.label} accepts MP3 in this demo. Pick another model for this voice note.")
        return selected

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"http://(?:localhost|127\.0\.0\.1):[0-9]{1,5}",
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        declared = request.headers.get("content-length")
        if declared and declared.isdecimal() and int(declared) > MAX_BODY:
            return JSONResponse({"detail": "The attachments are too large."}, status_code=413)
        return await call_next(request)

    @app.exception_handler(MissingRecord)
    async def missing_record(request: Request, exc: MissingRecord):
        return JSONResponse({"detail": MISSING_DETAIL}, status_code=404)

    @app.exception_handler(ApprovalError)
    async def approval_error(request: Request, exc: ApprovalError):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": mode}

    @app.get("/demo/senders")
    def demo_senders():
        senders = [
            {"phone": phone, "label": customer["name"]}
            for phone, (customer, _) in registry.contacts.items()
        ]
        present = {item["phone"] for item in senders}
        for scenario in registry.scenarios:
            if scenario["from_phone"] not in present:
                senders.append({"phone": scenario["from_phone"], "label": "Unknown sender"})
                present.add(scenario["from_phone"])
        scenarios = [
            {
                "id": scenario["id"], "title": scenario["title"], "sender": scenario["from_phone"],
                "text": "\n".join(message["content"] for message in scenario["messages"] if message["type"] == "text"),
                "attachments": [
                    {"name": Path(message["file"]).name, "url": f"/demo/scenarios/{scenario['id']}/attachment/{i}"}
                    for i, message in enumerate(scenario["messages"]) if message["type"] != "text"
                ],
            }
            for scenario in registry.scenarios
        ]
        return {"mode": mode, "modes": [item for item in ("live", "replay") if item in sources],
                "senders": senders, "scenarios": scenarios, "text_models": list(models.values()),
                "default_text_model": default_text_model,
                "stt_models": [option.public() for option in speech.stt.values()] if "live" in sources else [],
                "default_stt_model": speech.default_stt if "live" in sources else None,
                "tts_models": [option.public() for option in speech.tts.values()] if "live" in sources else []}

    @app.get("/demo/scenarios/{scenario_id}/attachment/{index}")
    def scenario_attachment(scenario_id: str, index: int):
        scenario = next((item for item in registry.scenarios if item["id"] == scenario_id), None)
        if not scenario or not 0 <= index < len(scenario["messages"]):
            raise MissingRecord
        relative = scenario["messages"][index].get("file")
        if not relative:
            raise MissingRecord
        path = sample_dir / relative
        _, content_type, _ = media_format(path.read_bytes())
        return FileResponse(path, media_type=content_type)

    @app.post("/conversations", status_code=201)
    def start(body: StartConversation):
        try:
            sender = phone_number(body.sender)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        selected = body.mode or mode
        intake_for(selected)
        return repo.conversation(repo.start(sender, selected))

    @app.get("/conversations/{chat_id}")
    def get_chat(chat_id: str):
        return repo.conversation(chat_id)

    def process_turn(
        chat_id: str,
        mid: str,
        text: str,
        read_uploads: Callable[[], list[tuple[bytes, dict]]],
        report: ReportProgress | None = None,
        *,
        text_model: str | None = None,
        stt_model: str | None = None,
    ):
        with locks[hash(chat_id) % len(locks)]:
            chat = repo.conversation(chat_id)
            saved = repo.pending_input(chat_id, mid)
            if saved and saved[1]:
                return chat
            intake = intake_for(chat["mode"])
            if saved:
                content = saved[0]
            else:
                selected_model = select_text_model(chat["mode"], text_model)
                held = read_uploads()
                if not text and not held:
                    raise HTTPException(422, "Add a message or attachment.")
                selected_stt = select_stt(chat["mode"], stt_model, held)
                content = {"text": text, "attachments": [], "text_model": selected_model, "stt_model": selected_stt}
                try:
                    for blob, attachment in held:
                        (files / attachment["path"]).write_bytes(blob)
                        content["attachments"].append(attachment)
                    repo.save_input(chat_id, mid, text, content["attachments"], selected_model, stt_model=selected_stt)
                except Exception:
                    for attachment in content["attachments"]:
                        (files / attachment["path"]).unlink(missing_ok=True)
                    raise
            if report:
                report("accepted")
            graph_input = {**content, "id": mid, "sender": chat["sender"], "attachments": [
                {**item, "path": str(files / item["path"])} for item in content["attachments"]
            ]}
            saved_stt = content.get("stt_model")
            transcribe = partial(speech.transcribe, saved_stt) if saved_stt and not saved_stt.startswith("openai:") else None
            result = intake.run(chat_id, graph_input, report, transcribe=transcribe)
            repo.complete_turn(chat_id, mid, result)
            return repo.conversation(chat_id)

    @app.post("/conversations/{chat_id}/messages")
    def send_message(
        chat_id: str,
        message_id: Annotated[UUID, Form()],
        text: Annotated[str, Form(max_length=6000)] = "",
        attachments: Annotated[list[UploadFile] | None, File()] = None,
        accept: Annotated[str, Header()] = "",
        text_model: Annotated[str | None, Form(max_length=100)] = None,
        stt_model: Annotated[str | None, Form(max_length=100)] = None,
    ):
        mid, text, incoming = message_id.hex, text.strip(), attachments or []
        if len(incoming) > 2:
            raise HTTPException(422, "Attach up to two files per message.")

        def read_uploads():
            return [_read_upload(upload) for upload in incoming]

        if "text/event-stream" not in {item.split(";", 1)[0].strip().lower() for item in accept.split(",")}:
            return process_turn(chat_id, mid, text, read_uploads, text_model=text_model, stt_model=stt_model)

        chat = repo.conversation(chat_id)
        saved = repo.pending_input(chat_id, mid)
        held = []
        if not saved or not saved[1]:
            if chat["pending_message_id"] not in (None, mid):
                raise ApprovalError("Retry the previous message before starting a new turn.")
            intake_for(chat["mode"])
            if not saved:
                select_text_model(chat["mode"], text_model)
                if not text and not incoming:
                    raise HTTPException(422, "Add a message or attachment.")
                # The upload streams belong to the request. Validate and hold bytes for the worker.
                held = read_uploads()
                select_stt(chat["mode"], stt_model, held)

        async def events():
            loop = asyncio.get_running_loop()
            messages: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()

            def emit(event: str, payload: dict):
                loop.call_soon_threadsafe(messages.put_nowait, (event, payload))

            def progress(stage: Stage):
                emit("progress", {"stage": stage})

            def work():
                try:
                    conversation = process_turn(chat_id, mid, text, lambda: held, progress, text_model=text_model,
                                                stt_model=stt_model)
                except MissingRecord:
                    emit("error", {"status": 404, "detail": MISSING_DETAIL})
                except ApprovalError as exc:
                    emit("error", {"status": 409, "detail": str(exc)})
                except HTTPException as exc:
                    emit("error", {"status": exc.status_code, "detail": exc.detail})
                except Exception as exc:
                    logger.error("Chat turn processing failed (%s)", type(exc).__name__)
                    emit("error", {"status": 500, "detail": "The service desk could not finish the reply. Retry send."})
                else:
                    emit("complete", conversation)

            # A disconnected browser may retry this message ID. Let the worker finish saving it.
            app.state.turn_executor.submit(work)
            while True:
                try:
                    event, payload = await asyncio.wait_for(messages.get(), timeout=10)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                if event in ("complete", "error"):
                    return

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Vary": "Accept",
        })

    @app.get("/conversations/{chat_id}/attachments/{attachment_id}")
    def get_attachment(chat_id: str, attachment_id: str):
        attachment = repo.attachment(chat_id, attachment_id)
        return FileResponse(files / attachment["path"], media_type=attachment["mime"], headers={
            "X-Content-Type-Options": "nosniff",
        })

    @app.post("/conversations/{chat_id}/messages/{message_id}/speech")
    def play_speech(chat_id: str, message_id: str, body: PlaySpeech):
        message = repo.speech_message(chat_id, message_id)
        if message["mode"] != "live":
            raise HTTPException(422, "Voice reply playback is available in Live mode.")
        model = speech.tts.get(body.model)
        if model is None:
            raise HTTPException(422, "That text-to-speech model is unavailable.")
        language, spoken_text = message["language"], message["text"]
        if language not in model.languages:
            raise HTTPException(422, "Choose a text-to-speech model that supports this reply’s language.")
        if not spoken_text or len(spoken_text) > MAX_VOICE_TEXT:
            raise HTTPException(422, "This reply is outside the supported speech length.")
        fingerprint = sha256(json.dumps([
            chat_id, message_id, model.model, VOICE[model.provider][language], language, spoken_text,
        ]).encode("utf-8")).hexdigest()
        wav = model.provider == "munsit"
        directory = runtime / "speech"
        clip = directory / (fingerprint + (".wav" if wav else ".mp3"))
        with speech_locks[int(fingerprint[:2], 16) % len(speech_locks)]:
            repo.speech_message(chat_id, message_id)
            if not clip.is_file():
                with collect_provider_calls() as calls:
                    try:
                        blob, _ = speech.synthesize(model.id, spoken_text, language)
                    except ProviderFailure as exc:
                        repo.record_speech(chat_id, message_id, model.model, str(exc), calls)
                        raise HTTPException(502, f"{model.label} could not generate this clip. Try again or choose another model.") from None
                repo.record_speech(chat_id, message_id, model.model, "ok", calls)
                directory.mkdir(exist_ok=True)
                temporary = clip.with_suffix(".tmp")
                try:
                    temporary.write_bytes(blob)
                    temporary.replace(clip)
                finally:
                    temporary.unlink(missing_ok=True)
        return FileResponse(clip, media_type="audio/wav" if wav else "audio/mpeg", headers={
            "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
        })

    @app.get("/dispatcher/tickets")
    def tickets():
        return repo.queue()

    @app.post("/dispatcher/tickets/{ticket_id}/confirm")
    def confirm(ticket_id: str, body: ConfirmVisit):
        visit_at = body.visit_at
        local = visit_at.replace(tzinfo=DUBAI) if visit_at.tzinfo is None else visit_at.astimezone(DUBAI)

        def message(language: str, conversation_mode: str) -> tuple[str, str]:
            text = render(["confirmed"], language, local)
            if language in TEMPLATES:
                return text, language
            if language != "und":
                try:
                    return intake_for(conversation_mode).providers.translate(text, language), language
                except (ProviderFailure, HTTPException):
                    pass
            return text, "en"

        return repo.confirm(ticket_id, local.isoformat(), body.callback_completed, message)

    return app


def _read_upload(upload: UploadFile) -> tuple[bytes, dict]:
    blob = upload.file.read(MAX_FILE + 1)
    if len(blob) > MAX_FILE:
        raise HTTPException(413, "Each attachment can be up to 8 MB.")
    kind, mime, suffix = media_format(blob)
    attachment_id = identifier()
    supplied = re.split(r"[/\\]", upload.filename or "")[-1]
    name = "".join(char for char in supplied if char.isprintable()).strip()[:120]
    return blob, {
        "id": attachment_id, "name": name or f"attachment{suffix}",
        "type": kind, "mime": mime, "path": f"{attachment_id}{suffix}",
    }
