import os
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from threading import Lock
from time import monotonic

import httpx

from .analytics import measure_provider_call
from .contracts import Transcript
from .providers import ProviderFailure


@dataclass(frozen=True)
class SpeechModel:
    id: str
    label: str
    provider: str
    model: str
    description: str
    languages: tuple[str, ...] = ()
    formats: tuple[str, ...] = ()

    def public(self) -> dict:
        return {"id": self.id, "label": self.label, "provider": self.provider, "description": self.description,
                "languages": self.languages, "formats": self.formats}


AUDIO_INPUTS = ("audio/ogg", "audio/wav", "audio/mpeg")
STT_MODELS = (
    SpeechModel("munsit", "Munsit", "munsit", "munsit", "Arabic voice notes", ("ar",), AUDIO_INPUTS),
    SpeechModel("munsit-en-ar", "Munsit EN–AR", "munsit", "munsit-en-ar", "Arabic and English, including mixed speech",
                ("ar", "en"), AUDIO_INPUTS),
    SpeechModel("horizon-auto", "Shunya Horizon Auto", "shunya", "horizon-auto", "Multilingual, detects the spoken language",
                (), AUDIO_INPUTS),
    SpeechModel("scribe", "Uplift Scribe (Beta)", "uplift", "scribe", "Urdu · MP3 only", ("ur",), ("audio/mpeg",)),
    SpeechModel("scribe-mini", "Uplift Scribe Mini (Beta)", "uplift", "scribe-mini", "Urdu · MP3 only", ("ur",), ("audio/mpeg",)),
)
TTS_MODELS = (
    SpeechModel("faseeh", "Munsit Faseeh", "munsit", "faseeh-v1-preview", "Arabic", ("ar",)),
    SpeechModel("radiance-indic", "Shunya Radiance Indic", "shunya", "radiance-indic", "English, Hindi and Urdu",
                ("en", "hi", "ur")),
    SpeechModel("orator", "Uplift Orator", "uplift", "orator", "Urdu", ("ur",)),
)
VOICE = {
    "munsit": {"ar": "ar-najdi-male-2"},
    "shunya": {"en": "Nisha", "hi": "Sunita", "ur": "Fatima"},
    "uplift": {"ur": "v_8eelc901"},
}
MUNSIT_URLS = {"global": "https://api.munsit.com/api/v1", "uae": "https://ae.api.munsit.com/api/v1"}
MAX_VOICE_OUTPUT = 8 * 1024 * 1024
MAX_VOICE_TEXT = 2500


class SpeechProviders:
    def __init__(self, keys: dict[str, str], audio_model: str = "gpt-transcribe", *,
                 munsit_region: str = "global", transport: httpx.BaseTransport | None = None):
        self._keys = keys
        self._munsit_base = MUNSIT_URLS.get(munsit_region)
        self._transport = transport
        self._token_lock = Lock()
        self._token = ""
        self._token_until = 0.0
        self.stt = {option.id: option for option in STT_MODELS if keys.get(option.provider)}
        self.tts = {option.id: option for option in TTS_MODELS if keys.get(option.provider)}
        self.default_stt = None
        if keys.get("openai"):
            self.default_stt = f"openai:{audio_model}"
            self.stt = {self.default_stt: SpeechModel(
                self.default_stt, "GPT-Transcribe" if audio_model == "gpt-transcribe" else audio_model,
                "openai", audio_model, "Default multilingual transcription", (), AUDIO_INPUTS,
            ), **self.stt}

    @classmethod
    def from_environment(cls) -> "SpeechProviders":
        keys = {
            name: os.getenv(env, "") for name, env in (
                ("openai", "OPENAI_API_KEY"), ("munsit", "MUNSIT_API_KEY"),
                ("shunya", "SHUNYALABS_API_KEY"), ("uplift", "UPLIFTAI_API_KEY"),
            )
        }
        return cls(keys, os.getenv("CHS_AUDIO_MODEL", "gpt-transcribe"),
                   munsit_region=os.getenv("CHS_MUNSIT_REGION", "global").strip().lower())

    def _client(self) -> httpx.Client:
        return httpx.Client(transport=self._transport, timeout=25, follow_redirects=False)

    def _munsit_url(self, path: str) -> str:
        if not self._munsit_base:
            raise ProviderFailure("munsit_invalid_region")
        return self._munsit_base + path

    def _shunya_token(self, client: httpx.Client) -> str:
        with self._token_lock:
            if monotonic() < self._token_until:
                return self._token
            reply = client.post("https://app.shunyalabs.ai/api/auth/token",
                                headers={"api-key": self._keys["shunya"]})
            reply.raise_for_status()
            data = reply.json()
            token = data.get("token") if isinstance(data, dict) else None
            if not isinstance(token, str) or not token:
                raise ProviderFailure("shunya_token_unavailable")
            self._token = token
            # If a response omits expiry, use the token for this request only.
            expires_in = _seconds(data.get("expires_in"))
            self._token_until = monotonic() + max(0, (expires_in or 0) - 15)
            return token

    def transcribe(self, model_id: str, path: Path, mime: str) -> Transcript:
        option = self.stt.get(model_id)
        if option is None or option.provider == "openai":
            raise ProviderFailure("speech_model_unavailable")
        if mime not in option.formats:
            raise ProviderFailure("speech_format_unsupported")
        try:
            with path.open("rb") as audio, self._client() as client:
                files = {"file": (path.name, audio, mime)}
                with measure_provider_call(option.model) as call:
                    if option.provider == "munsit":
                        reply = client.post(self._munsit_url("/audio/transcribe"),
                                            headers={"x-api-key": self._keys["munsit"]}, files=files,
                                            data={"model": option.model, "return_timestamps": "false"})
                    elif option.provider == "shunya":
                        reply = client.post("https://asrv2prod.shunyalabs.ai/v1/audio/transcriptions",
                                            headers={"Authorization": f"Bearer {self._shunya_token(client)}"}, files=files,
                                            data={"language_code": "auto", "response_format": "verbose_json"})
                    else:
                        reply = client.post("https://api.upliftai.org/v1/transcribe/speech-to-text",
                                            headers={"Authorization": f"Bearer {self._keys['uplift']}"}, files=files,
                                            data={"model": option.model, "language": "ur"})
                reply.raise_for_status()
                data = reply.json()
            if not isinstance(data, dict):
                raise ProviderFailure("speech_invalid_transcript")
            if option.provider == "munsit":
                data = data.get("data")
                if not isinstance(data, dict):
                    raise ProviderFailure("speech_invalid_transcript")
                transcript = data.get("transcription")
                language = data.get("language") or ("ar" if option.model == "munsit" else None)
                call["audio_seconds"] = _seconds(data.get("duration"))
            else:
                # Uplift's beta has returned "transcript" as well as the documented "text".
                transcript = data.get("text", data.get("transcript")) if option.provider == "uplift" else data.get("text")
                language = data.get("detected_language") if option.provider == "shunya" else "ur"
                call["audio_seconds"] = _seconds(data.get("audio_duration"))
            if not isinstance(transcript, str):
                raise ProviderFailure("speech_invalid_transcript")
            return normalize_transcript(transcript, language)
        except (httpx.HTTPError, OSError, ValueError) as exc:
            raise ProviderFailure(_failure(option.provider, exc)) from None

    def synthesize(self, model_id: str, text: str, language: str) -> tuple[bytes, str]:
        option = self.tts.get(model_id)
        if option is None:
            raise ProviderFailure("speech_model_unavailable")
        if language not in option.languages or not text or len(text) > MAX_VOICE_TEXT:
            raise ProviderFailure("speech_text_unsupported")
        voice = VOICE[option.provider][language]
        try:
            with self._client() as client, measure_provider_call(option.model):
                if option.provider == "munsit":
                    base = self._munsit_url(f"/text-to-speech/{option.model}")
                    headers = {"x-api-key": self._keys["munsit"]}
                    payload = {"text": text, "voice_id": voice, "stability": 0.5, "streaming": False}
                    mime = "audio/wav"
                elif option.provider == "shunya":
                    base = "https://ttsv2.shunyalabs.ai/v1/audio/speech"
                    headers = {"Authorization": f"Bearer {self._shunya_token(client)}"}
                    payload = {"model": option.model, "input": text, "voice": voice,
                               "language": language, "response_format": "mp3"}
                    mime = "audio/mpeg"
                else:
                    base = "https://api.upliftai.org/v1/synthesis/text-to-speech"
                    headers = {"Authorization": f"Bearer {self._keys['uplift']}"}
                    payload = {"text": text, "voiceId": voice, "outputFormat": "MP3_22050_128"}
                    mime = "audio/mpeg"
                audio = bytearray()
                with client.stream("POST", base, headers=headers, json=payload) as reply:
                    reply.raise_for_status()
                    for chunk in reply.iter_bytes(65_536):
                        if len(audio) + len(chunk) > MAX_VOICE_OUTPUT:
                            raise ProviderFailure("speech_audio_too_large")
                        audio.extend(chunk)
            if mime == "audio/wav":
                valid = audio.startswith(b"RIFF") and audio[8:12] == b"WAVE"
            else:
                valid = audio.startswith(b"ID3") or (len(audio) > 2 and audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0)
            if not valid:
                raise ProviderFailure("speech_invalid_audio")
            return bytes(audio), mime
        except (httpx.HTTPError, OSError, ValueError) as exc:
            raise ProviderFailure(_failure(option.provider, exc)) from None


def normalize_transcript(text: str, language) -> Transcript:
    text = text.strip()
    marker = text.strip(" []().…").casefold()
    intelligible = bool(marker) and marker not in {"inaudible", "unintelligible", "silence", "noise", "no speech"}
    code = language.strip().lower() if isinstance(language, str) else ""
    return Transcript(text=text if intelligible else "", language=code if code.isascii() and code.isalpha() and len(code) in (2, 3) else None,
                      intelligible=intelligible)


def _seconds(value) -> float | None:
    return float(value) if type(value) in (float, int) and isfinite(value) and value >= 0 else None


def _failure(provider: str, exc: Exception) -> str:
    response = getattr(exc, "response", None)
    return f"{provider}_speech_{getattr(response, 'status_code', None) or type(exc).__name__}"
