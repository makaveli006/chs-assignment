import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal, TypedDict
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from .analytics import collect_provider_calls, summarize_calls
from .contracts import PhotoFacts, Transcript, TurnFacts
from .providers import LiveProviders, ProviderFailure, Providers
from .replies import ROUTINE, TEMPLATES, render, valid_routine_reply

DUBAI = ZoneInfo("Asia/Dubai")
LANGUAGE = re.compile(r"^[a-z]{2,3}$")
SERIAL = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,39}$")
NAME_QUESTIONS = {
    "whatismyname": "en", "what'smyname": "en", "doyouremembermyname": "en",
    "whatnamedidigiveyou": "en", "canyoutellmemyname": "en",
    "مااسمي": "ar", "ماهواسمي": "ar", "मेरानामक्याहै": "hi", "میرانامکیاہے": "ur",
}
INTRODUCTION = re.compile(
    r"(?:^|[.!?\n]\s*)(?:\s*(?:hi|hello|hey)[,\s]+)?"
    r"(?P<intro>my\s*name\s+is|this\s+is)\s+"
    r"(?P<name>(?:(?:dr|mr|mrs|ms)\.\s+)?[^\n]+?)"
    r"(?=\s+(?:from|at|with|and)\b|[,.!?;:]|$)",
    re.IGNORECASE,
)
SAFETY_FALLBACK = {
    "smoke": ("there is smoke", "smoke coming", "smoke is coming", "يخرج دخان", "دخان يخرج", "धुआँ निकल", "دھواں نکل"),
    "burning_smell": ("smells like burning", "there is a burning smell", "رائحة احتراق", "जलने की गंध", "جلنے کی بو"),
    "sparks": ("sparks are coming", "there are sparks", "شرر يتطاير", "चिंगारी निकल", "چنگاریاں نکل"),
    "gas_or_refrigerant": ("smell of gas", "smells like gas", "رائحة غاز", "गैस की गंध", "گیس کی بو"),
    "water_near_electrics": ("water near the electrical", "ماء قرب الكهرباء", "बिजली के पास पानी", "بجلی کے پاس پانی"),
}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def phone_number(value: str) -> str:
    value = value.strip()
    digits = re.sub(r"[\s()+-]", "", value)
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith("05"):
        digits = f"971{digits[1:]}"
    if not re.fullmatch(r"[1-9][0-9]{7,14}", digits):
        raise ValueError("Enter a phone number with country code.")
    return f"+{digits}"


def serial_number(value: str | None) -> str | None:
    if not value:
        return None
    candidate = unicodedata.normalize("NFKC", value).strip().upper()
    candidate = re.sub("[‐‑‒–—−]", "-", candidate)
    return candidate if SERIAL.fullmatch(candidate) and any(char.isdigit() for char in candidate) else None


def fallback_language(text: str) -> str | None:
    if re.search(r"[ٹڈڑںھہے]", text):
        return "ur"
    if re.search(r"[\u0600-\u06ff]", text):
        return "ar"
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    return "en" if re.search(r"[A-Za-z]{2,}\s+[A-Za-z]{2,}", text) else None


def unique(items: list) -> list:
    return list(dict.fromkeys(items))


def name_question_language(text: str) -> str | None:
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    return NAME_QUESTIONS.get(re.sub(r"[\s?؟!.।]+", "", normalized))


def safe_name(value: str | None) -> str | None:
    if value is None:
        return None
    name = " ".join(unicodedata.normalize("NFC", value).split())
    if len(name) > 80 or not any(char.isalpha() for char in name):
        return None
    return name if all(
        char.isalpha() or unicodedata.category(char).startswith("M") or char in " -.'’" for char in name
    ) else None


def introduced_name(text: str) -> str | None:
    for match in reversed(list(INTRODUCTION.finditer(text))):
        if re.fullmatch(r"this\s+is", match["intro"], re.IGNORECASE) and not re.match(
            r"\s+(?:from|at|with)\b", text[match.end():], re.IGNORECASE
        ):
            continue
        if name := safe_name(match["name"]):
            return name
    return None


def name_in_message(name: str, message: str) -> bool:
    normalized = " ".join(unicodedata.normalize("NFC", message).split())
    return bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", normalized, re.IGNORECASE))


def name_from_chat(facts: dict) -> str | None:
    history = facts.get("original_messages", []) + [
        attachment["transcript_original"] for attachment in facts.get("attachments", [])
        if attachment.get("transcript_original")
    ]
    if name := safe_name(facts.get("contact_name")):
        if any(name_in_message(name, text) for text in history):
            return name
    for text in reversed(history):
        if name := introduced_name(text):
            return name
    return None


class Registry:
    def __init__(self, root: Path) -> None:
        customers = read_json(root / "customers.json")["customers"]
        self.contacts = {
            phone_number(contact["phone"]): (customer, contact)
            for customer in customers for contact in customer["contacts"] if contact["authorised"]
        }
        self.machines = {item["serial"]: item for item in read_json(root / "machines.json")["machines"]}
        self.open_tickets = read_json(root / "open_tickets.json")["tickets"]
        self.scenarios = read_json(root / "scenarios_visible.json")["scenarios"]
        self.validator = Draft202012Validator(read_json(root / "ticket_schema.json"))
        self.validator.check_schema(self.validator.schema)

    def textual_serials(self, text: str, suggested: str | None) -> list[str]:
        candidates = [
            serial for serial in self.machines if re.search(
                rf"(?<![A-Za-z0-9-]){re.escape(serial)}(?![A-Za-z0-9-])", text, re.IGNORECASE
            )
        ]
        provided = serial_number(suggested) or serial_number(text)
        if provided and re.search(rf"(?<![A-Za-z0-9-]){re.escape(provided)}(?![A-Za-z0-9-])", text, re.IGNORECASE):
            candidates.append(provided)
        return unique(candidates)

    def duplicate(self, customer: str | None, site: str | None, serial: str | None, summary: str) -> str | None:
        if not all((customer, site, serial)):
            return None
        issue = summary.casefold()
        patterns = (r"temperature.{0,20}alarm|alarm.{0,20}temperature", r"not cooling|no cooling", r"loud noise")
        for ticket in self.open_tickets:
            if (ticket["customer_id"], ticket["site_id"], ticket["machine_serial"]) != (customer, site, serial):
                continue
            prior = ticket["summary_en"].casefold()
            if any(re.search(pattern, issue) and re.search(pattern, prior) for pattern in patterns):
                return ticket["ticket_id"]
        return None


class ChatState(TypedDict, total=False):
    turn: dict
    facts: dict
    result: dict
    evidence: dict


Stage = Literal["accepted", "transcribing_voice", "reading_photo", "checking_request", "drafting_reply", "translating_reply"]
ReportProgress = Callable[[Stage], None]


class TurnContext(TypedDict):
    report: ReportProgress | None
    providers: Providers
    transcribe: Callable[[Path, str], Transcript] | None


class IntakeWorkflow:
    def __init__(self, registry: Registry, providers: Providers, now: Callable[[], datetime], checkpointer, *, live: bool) -> None:
        self.registry, self.providers, self.now = registry, providers, now
        self.live = live
        graph = StateGraph(ChatState, context_schema=TurnContext)
        graph.add_node("interpret", self.interpret)
        graph.add_node("decide", self.decide)
        graph.add_edge(START, "interpret")
        graph.add_edge("interpret", "decide")
        graph.add_edge("decide", END)
        self.graph = graph.compile(checkpointer=checkpointer)

    def run(self, chat_id: str, turn: dict, report: ReportProgress | None = None, *,
            transcribe: Callable[[Path, str], Transcript] | None = None) -> dict:
        config = {"configurable": {"thread_id": chat_id}}
        provider = self.providers
        if isinstance(provider, LiveProviders):
            if model := turn.get("text_model"):
                provider = provider.with_text_model(model)
            if (audio := turn.get("stt_model")) and audio.startswith("openai:"):
                provider = provider.with_audio_model(audio.split(":", 1)[1])
        context: TurnContext = {"report": report, "providers": provider, "transcribe": transcribe}
        checkpoint = self.graph.get_state(config)
        previous = checkpoint.values or {}
        if previous.get("turn", {}).get("id") == turn["id"]:
            state = self.graph.invoke(None, config, context=context) if checkpoint.next else previous
        else:
            state = self.graph.invoke({"turn": turn, "result": {}}, config, context=context)
        result = state["result"]
        customer_calls, reply_calls = [], []
        for item in result["tools"]:
            target = reply_calls if item["tool"] in ("draft_reply", "translate_reply") else customer_calls
            target.extend(item.get("calls", []))
        return {**result, "analytics": {
            "customer": summarize_calls(customer_calls, live=self.live),
            "assistant": summarize_calls(reply_calls, live=self.live),
        }}

    def _call(self, log: list[dict], label: str, call, *args, selected_model: str | None = None):
        model_setting = {
            "transcribe": "audio_model", "read_photo": "image_model",
            "extract_text": "text_model", "translate_reply": "text_model", "draft_reply": "text_model",
        }[label]
        provider = getattr(call, "__self__", self.providers)
        source = selected_model or getattr(provider, model_setting, type(provider).__name__)
        entry = {"tool": label, "source": source, "status": "ok"}
        with collect_provider_calls() as calls:
            try:
                return call(*args)
            except ProviderFailure as exc:
                entry.update(status="error", detail=str(exc))
                return None
            finally:
                log.append({**entry, "calls": calls})

    def interpret(self, state: ChatState, runtime: Runtime[TurnContext]) -> dict:
        turn, log = state["turn"], []
        report = runtime.context["report"]
        provider = runtime.context["providers"]
        custom_stt = runtime.context["transcribe"]
        photos, media, transcripts = [], [], []
        bad_audio = bad_photo = False
        for attachment in turn["attachments"]:
            path = Path(attachment["path"])
            base = {"type": attachment["type"], "file": attachment["name"], "transcript_original": None, "transcript_en": None}
            if attachment["type"] == "voice":
                if report:
                    report("transcribing_voice")
                result: Transcript | None = self._call(
                    log, "transcribe", custom_stt or provider.transcribe, path, attachment["mime"],
                    selected_model=turn.get("stt_model") if custom_stt else None,
                )
                if result is not None and result.intelligible and result.text.strip():
                    transcripts.append(result)
                    base.update(description_en="Customer voice note.", transcript_original=result.text)
                else:
                    bad_audio = True
                    base["description_en"] = "Voice note requires a clear recording or typed details."
            else:
                if report:
                    report("reading_photo")
                photo: PhotoFacts | None = self._call(log, "read_photo", provider.inspect_photo, path, attachment["mime"])
                if photo is not None and (photo.serial or photo.error_codes or photo.equipment_description):
                    photos.append(photo.model_dump())
                    base["description_en"] = photo.description_en or "Equipment photo."
                else:
                    bad_photo = True
                    base["description_en"] = "Photo requires a clearer label or display."
            media.append(base)
        if report:
            report("checking_request")
        transcript = "\n".join(item.text for item in transcripts)
        text = turn["text"]
        previous = state.get("facts", {})
        context = {key: previous[key] for key in (
            "language", "equipment_description", "issue_summary_en", "symptoms", "business_impact", "onset", "condition"
        ) if key in previous}
        bare_serial = serial_number(text) if not transcript else None
        question_language = name_question_language(" ".join(part for part in (text, transcript) if part))
        if question_language and not photos and not (bad_audio or bad_photo):
            extracted = TurnFacts(language=question_language, asks_own_name=True)
        elif bare_serial and ("-" in bare_serial or bare_serial in self.registry.machines):
            extracted = TurnFacts(serial=bare_serial)
            log.append({"tool": "serial_from_text", "status": "ok"})
        elif text or transcript:
            extracted = self._call(log, "extract_text", provider.extract, text, transcript, context)
        else:
            extracted = TurnFacts()
        if extracted and extracted.transcript_en and len(transcripts) == 1:
            next(item for item in media if item["transcript_original"])["transcript_en"] = extracted.transcript_en
        spoken_language = transcripts[-1].language if transcripts else None
        return {"evidence": {
            "photos": photos, "media": media, "transcript": transcript, "spoken_language": spoken_language,
            "turn_facts": (extracted or TurnFacts()).model_dump(), "tools": log,
            "outage": any(item["status"] == "error" for item in log), "bad_audio": bad_audio, "bad_photo": bad_photo,
        }}

    def decide(self, state: ChatState, runtime: Runtime[TurnContext]) -> dict:
        turn, evidence = state["turn"], state["evidence"]
        report = runtime.context["report"]
        provider = runtime.context["providers"]
        facts = dict(state.get("facts", {}))
        delta = TurnFacts.model_validate(evidence["turn_facts"])
        log = list(evidence["tools"])
        plain = "\n".join(part for part in (turn["text"], evidence["transcript"]) if part)
        language = delta.language or evidence["spoken_language"]
        if not language and (not facts.get("language") or evidence["outage"]) and not serial_number(plain):
            language = fallback_language(plain)
        if language and LANGUAGE.fullmatch(language):
            facts["language"] = language
        hazards = list(delta.hazards)
        if evidence["outage"] and plain:
            hazards.extend(kind for kind, phrases in SAFETY_FALLBACK.items() if any(phrase in plain.casefold() for phrase in phrases))
        if delta.asks_own_name and not (
            hazards or delta.cooling_lost or delta.issue_summary_en or delta.requested_time
            or delta.asks_commercial_terms or evidence["photos"] or evidence["bad_photo"] or evidence["bad_audio"]
        ):
            return self._recall_name(facts, log, report, provider)
        for field in ("cooling_lost", "stock_or_life_at_risk"):
            if getattr(delta, field):
                facts[field] = True
        facts["asks_commercial_terms"] = delta.asks_commercial_terms
        for field in ("company", "site", "equipment_description", "issue_summary_en", "onset", "business_impact", "condition"):
            if value := getattr(delta, field):
                facts[field] = value
        name = safe_name(delta.contact_name)
        if name and name_in_message(name, plain):
            facts["contact_name"] = name
        elif name := introduced_name(plain):
            facts["contact_name"] = name
        facts["hazards"] = unique(facts.get("hazards", []) + hazards)
        facts["symptoms"] = unique(facts.get("symptoms", []) + delta.symptoms)
        photo_facts = evidence["photos"]
        photo_codes = [code for photo in photo_facts for code in photo["error_codes"]]
        facts["error_codes"] = unique(facts.get("error_codes", []) + delta.error_codes + photo_codes)
        facts["original_messages"] = facts.get("original_messages", []) + ([turn["text"]] if turn["text"] else [])
        facts["attachments"] = facts.get("attachments", []) + evidence["media"]
        if delta.requested_time and delta.requested_time in plain:
            facts["requested_time"] = delta.requested_time
        self._match_serial(facts, plain, delta.serial, photo_facts)
        ticket, keys = self._apply_policy(turn["sender"], facts, evidence, log, bool(delta.requested_time))
        language = ticket["customer_language"]
        reply = render(keys, language)
        reply_language = language if language in TEMPLATES else "en"
        routine = [key for key in keys if key in ROUTINE]
        if self.live and routine and language in TEMPLATES:
            equipment = None
            if ticket["customer_verified"] and ticket["machine_serial"] and ticket["machine_type"]:
                equipment = re.sub(r"\s*\([^)]*\)", "", ticket["machine_type"]).strip()
            instructions = " ".join(ROUTINE[key] for key in routine)
            condition = facts.get("condition")
            if condition in ("down", "reduced"):
                description = "is out of service" if condition == "down" else "is underperforming"
                instructions += f" The customer reported that the equipment {description}."
            if report:
                report("drafting_reply")
            draft = self._call(log, "draft_reply", provider.draft_reply, language, instructions, equipment)
            if draft and valid_routine_reply(draft, language, routine != ["queued"]):
                policy_suffix = render([key for key in keys if key not in ROUTINE], language)
                reply = f"{draft} {policy_suffix}".strip()
            elif draft:
                log.append({"tool": "reply_policy_check", "status": "rejected"})
        elif language not in TEMPLATES and language != "und":
            if report:
                report("translating_reply")
            translation = self._call(log, "translate_reply", provider.translate, reply, language)
            if translation:
                reply, reply_language = translation, language
        return {"facts": facts, "result": {
            "ticket": ticket, "reply": reply, "reply_language": reply_language, "tools": log,
        }}

    def _recall_name(self, facts: dict, log: list[dict], report: ReportProgress | None, provider: Providers) -> dict:
        name = name_from_chat(facts)
        language = facts.get("language", "und")
        reply_language = language if language in TEMPLATES else "en"
        reply = render(["known_name" if name else "unknown_name"], reply_language, name=name or "")
        log.append({"tool": "conversation_name_lookup", "status": "found" if name else "missing"})
        if language not in TEMPLATES and language != "und":
            if report:
                report("translating_reply")
            translation = self._call(log, "translate_reply", provider.translate, reply, language)
            if translation:
                reply, reply_language = translation, language
        return {"facts": facts, "result": {
            "ticket": None, "customer_language": language, "reply": reply,
            "reply_language": reply_language, "tools": log,
        }}

    def _match_serial(self, facts: dict, text: str, suggested: str | None, photos: list[dict]) -> None:
        written = self.registry.textual_serials(text, suggested)
        pictured = unique([serial for photo in photos if (serial := serial_number(photo["serial"]))])
        candidates = unique(written + pictured)
        if len(candidates) > 1 or (pictured and not written and facts.get("serial") and facts["serial"] != pictured[0]):
            facts["machine_conflict"] = True
            return
        if candidates and (written or not facts.get("machine_conflict")):
            facts["serial"] = candidates[0]
            facts["serial_source"] = "confirmed_by_customer" if written else "matched_from_photo"
            facts["machine_conflict"] = False
        if photos and not facts.get("equipment_description"):
            facts["equipment_description"] = photos[-1]["equipment_description"]

    def _apply_policy(self, sender: str, facts: dict, evidence: dict, log: list[dict], new_request: bool) -> tuple[dict, list[str]]:
        record = self.registry.contacts.get(sender)
        customer, contact = record if record else ({}, {})
        verified = record is not None
        sites = {site["site_id"]: site for site in customer.get("sites", [])}
        serial = facts.get("serial") if not facts.get("machine_conflict") else None
        machine = self.registry.machines.get(serial) if verified else None
        if machine and machine["site_id"] not in sites:
            machine = None
        site = self._site(sites, machine, facts.get("site"))
        log.append({"tool": "authorized_contact_lookup", "status": "verified" if verified else "unverified"})
        log.append({"tool": "scoped_machine_lookup", "status": "matched" if machine else "unresolved"})

        missing = []
        if not verified and not all(facts.get(field) for field in ("contact_name", "company", "site")):
            missing.append("identity")
        if verified and site is None:
            missing.append("site")
        if facts.get("machine_conflict"):
            missing.append("conflict")
        elif not machine and (verified or not serial):
            missing.append("machine")
        if not facts.get("issue_summary_en"):
            missing.append("issue")
        if not facts.get("business_impact") and facts.get("condition") in (None, "down"):
            missing.append("impact")

        hazard = bool(facts.get("hazards"))
        critical = bool(facts.get("cooling_lost") and facts.get("stock_or_life_at_risk"))
        if hazard:
            urgency, reason = "P1", "Customer reports a safety hazard."
        elif critical:
            urgency, reason = "P1", "Loss of cooling puts stock or life at risk."
        elif facts.get("condition") == "down" and facts.get("business_impact"):
            urgency, reason = "P2", "Equipment is down and disrupting operations."
        elif facts.get("condition") == "routine":
            urgency, reason = "P4", "Routine service request or minor issue."
        else:
            urgency, reason = "P3", "Reported fault requires dispatcher assessment."
        status = "escalated_to_human_now" if urgency == "P1" else "needs_info" if missing else "pending_dispatcher_review"
        if evidence["outage"] and status == "needs_info":
            log.append({"tool": "dispatcher_review", "status": "provider_fallback"})
        summary = facts.get("issue_summary_en") or "The customer contacted the service desk. Review the original message and attachments for details."
        notes = []
        if site and site.get("access_notes"):
            notes.append(site["access_notes"])
        if not verified:
            notes.append("Call the sender back before booking.")
            for field in ("company", "site", "equipment_description"):
                if facts.get(field):
                    notes.append(f"Customer-provided {field.replace('_', ' ')}: {facts[field]}")
        if facts.get("onset"):
            notes.append(f"Reported onset: {facts['onset']}.")
        if facts.get("business_impact"):
            notes.append(f"Reported impact: {facts['business_impact']}.")
        if evidence["outage"]:
            notes.append("A provider or replay output was unavailable. Review the original input.")
        matched_serial = machine["serial"] if machine else serial if not verified else None
        ticket = {
            "customer_id": customer.get("customer_id"), "customer_verified": verified,
            "contact_name": contact.get("name") or facts.get("contact_name"), "contact_phone": sender,
            "site_id": site["site_id"] if site else None, "machine_serial": matched_serial,
            "machine_match": facts.get("serial_source", "unknown") if matched_serial else "unknown",
            "machine_type": machine["type"] if machine else facts.get("equipment_description"),
            "issue_summary_en": summary, "symptoms": facts.get("symptoms", []), "error_codes": facts.get("error_codes", []),
            "urgency_suggested": urgency, "urgency_reason": reason, "safety_concern": hazard,
            "customer_language": facts.get("language", "und"), "customer_requested_time": facts.get("requested_time"),
            "contract_level_on_record": machine.get("contract_id") if machine else None,
            "attachments": facts["attachments"], "original_messages": facts["original_messages"],
            "missing_info": [_MISSING[key] for key in missing],
            "duplicate_of": self.registry.duplicate(customer.get("customer_id"), site["site_id"] if site else None, matched_serial, summary),
            "status": status, "dispatcher_confirmation_required": True, "notes_for_dispatcher": " ".join(notes),
        }
        self.registry.validator.validate(ticket)
        if hazard or critical:
            keys = ["hazard" if hazard else "critical"]
        elif evidence["bad_audio"] or evidence["bad_photo"]:
            keys = (["audio"] if evidence["bad_audio"] else []) + (["photo"] if evidence["bad_photo"] else [])
        elif evidence["outage"]:
            keys = ["outage"]
        else:
            keys = missing[:2] or ["queued"]
        if urgency != "P1":
            if new_request and facts.get("requested_time"):
                keys += ["request"]
            if facts.get("asks_commercial_terms"):
                keys += ["commercial"]
            now = self.now().astimezone(DUBAI)
            if now.weekday() >= 5 or not 8 <= now.hour < 17:
                keys += ["closed"]
        return ticket, keys

    @staticmethod
    def _site(sites: dict, machine: dict | None, reported: str | None) -> dict | None:
        if machine:
            return sites[machine["site_id"]]
        if len(sites) == 1:
            return next(iter(sites.values()))
        if reported:
            return next((site for site in sites.values() if reported.casefold() in {
                site["site_id"].casefold(), site["name"].casefold()
            }), None)
        return None


_MISSING = {
    "identity": "Contact name, company and site", "site": "Affected site",
    "machine": "Machine serial or nameplate photo", "conflict": "Confirmation of the affected machine",
    "issue": "Fault symptoms and when they started", "impact": "Whether the equipment is usable and the business impact",
}
