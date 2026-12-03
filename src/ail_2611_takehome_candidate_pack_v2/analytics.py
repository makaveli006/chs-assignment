from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from math import isfinite
from time import perf_counter_ns
from typing import Literal, NotRequired, TypedDict


class CallRecord(TypedDict):
    model: str
    elapsed_ns: int
    tokens: int | None
    audio_seconds: float | None
    estimated_usd: str | None
    cache_read_input_tokens: NotRequired[int]
    cache_creation_input_tokens: NotRequired[int]


class MessageAnalytics(TypedDict):
    status: Literal["measured", "replay", "no_model_call"]
    estimated_usd: str | None
    tokens: int | None
    audio_seconds: float | None
    latency_ms: int | None


_collector: ContextVar[list[CallRecord] | None] = ContextVar("provider_call_records", default=None)


@contextmanager
def collect_provider_calls():
    calls: list[CallRecord] = []
    token = _collector.set(calls)
    try:
        yield calls
    finally:
        _collector.reset(token)


@contextmanager
def measure_provider_call(model: str):
    record: CallRecord = {
        "model": model, "elapsed_ns": 0, "tokens": None, "audio_seconds": None, "estimated_usd": None,
    }
    calls = _collector.get()
    if calls is not None:
        calls.append(record)
    started = perf_counter_ns()
    try:
        yield record
    finally:
        record["elapsed_ns"] = perf_counter_ns() - started


def _count(value) -> int | None:
    return value if type(value) is int and value >= 0 else None


def capture_usage(record: CallRecord, response, kind: Literal["anthropic", "openai", "transcription"]):
    record["model"] = getattr(response, "model", None) or record["model"]
    usage = getattr(response, "usage", None)
    if kind == "transcription" and getattr(usage, "type", None) == "duration":
        seconds = getattr(usage, "seconds", None)
        if type(seconds) in (int, float) and isfinite(seconds) and seconds >= 0:
            record["audio_seconds"] = seconds
            if record["model"] == "gpt-transcribe":
                # https://developers.openai.com/api/docs/models/gpt-transcribe
                cost = Decimal(str(seconds)) * Decimal("0.0045") / 60
                record["estimated_usd"] = format(cost, "f")
        return

    input_tokens = _count(getattr(usage, "input_tokens", None))
    output_tokens = _count(getattr(usage, "output_tokens", None))
    if kind == "anthropic":
        if input_tokens is None or output_tokens is None:
            return
        cached = _count(getattr(usage, "cache_read_input_tokens", None))
        written = _count(getattr(usage, "cache_creation_input_tokens", None))
        if cached is not None:
            record["cache_read_input_tokens"] = cached
        if written is not None:
            record["cache_creation_input_tokens"] = written
        cached, written = cached or 0, written or 0
        record["tokens"] = input_tokens + output_tokens + cached + written
        if record["model"] == "claude-sonnet-5-5":
            cache = getattr(usage, "cache_creation", None)
            short = _count(getattr(cache, "ephemeral_5m_input_tokens", None)) or 0
            long = _count(getattr(cache, "ephemeral_1h_input_tokens", None)) or 0
            if short + long == written:
                # https://platform.claude.com/docs/en/about-claude/pricing
                cost = input_tokens * 2 + output_tokens * 10 + cached * Decimal("0.10")
                cost += short * Decimal("2.50") + long * 4
                record["estimated_usd"] = format(cost / 1_000_000, "f")
        return

    total = _count(getattr(usage, "total_tokens", None))
    if total is None and input_tokens is not None and output_tokens is not None:
        total = input_tokens + output_tokens
    record["tokens"] = total
    if kind != "openai":
        return
    details = getattr(usage, "input_tokens_details", None)
    cached = _count(getattr(details, "cached_tokens", None))
    written = _count(getattr(details, "cache_write_tokens", None))
    if cached is not None:
        record["cache_read_input_tokens"] = cached
    if written is not None:
        record["cache_creation_input_tokens"] = written
    if record["model"] not in {"gpt-5.4-mini", "gpt-5.4-mini-2026-03-17"}:
        return
    if input_tokens is not None and output_tokens is not None and cached is not None and cached <= input_tokens and not written:
        # https://developers.openai.com/api/docs/models/gpt-5.4-mini
        cost = (input_tokens - cached) * Decimal("0.75") + cached * Decimal("0.075")
        cost += output_tokens * Decimal("4.50")
        record["estimated_usd"] = format(cost / 1_000_000, "f")


def summarize_calls(calls: list[CallRecord], *, live: bool) -> MessageAnalytics:
    status = "measured" if live and calls else "no_model_call" if live else "replay"
    summary: MessageAnalytics = {
        "status": status, "estimated_usd": None, "tokens": None, "audio_seconds": None, "latency_ms": None,
    }
    if status != "measured":
        return summary
    costs = [Decimal(value) for call in calls if (value := call["estimated_usd"]) is not None]
    tokens = [count for call in calls if (count := call["tokens"]) is not None]
    audio = [seconds for call in calls if (seconds := call["audio_seconds"]) is not None]
    summary["estimated_usd"] = format(sum(costs), "f") if len(costs) == len(calls) else None
    summary["tokens"] = sum(tokens) if tokens and len(tokens) + len(audio) == len(calls) else None
    summary["audio_seconds"] = sum(audio) if audio else None
    summary["latency_ms"] = round(sum(call["elapsed_ns"] for call in calls) / 1_000_000)
    return summary
