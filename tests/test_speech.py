import json
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from ail_2611_takehome_candidate_pack_v2 import SAMPLES
from ail_2611_takehome_candidate_pack_v2.analytics import collect_provider_calls
from ail_2611_takehome_candidate_pack_v2.api import create_app
from ail_2611_takehome_candidate_pack_v2.providers import ReplayProviders
from ail_2611_takehome_candidate_pack_v2.repository import Repository
from ail_2611_takehome_candidate_pack_v2.speech import SpeechProviders


CASES = {case["id"]: case for case in json.loads((SAMPLES / "scenarios_visible.json").read_text(encoding="utf-8"))["scenarios"]}
MP3 = b"ID3" + bytes(32)
WAV = b"RIFF" + bytes(4) + b"WAVE" + bytes(32)


def replay_provider():
    return ReplayProviders(SAMPLES / "replay.json", SAMPLES)


def test_speech_adapters_use_expected_formats_languages_and_auth(tmp_path):
    calls = []

    def respond(request):
        host = request.url.host
        path = request.url.path
        calls.append((host, path))
        if host == "app.shunyalabs.ai":
            assert request.headers["api-key"] == "shunya-test"
            return httpx.Response(200, json={"token": "test-token", "expires_in": 300})
        if host.endswith("shunyalabs.ai"):
            assert request.headers["authorization"] == "Bearer test-token"
            if path.endswith("/speech"):
                payload = json.loads(request.content)
                assert (payload["model"], payload["language"], payload["voice"]) == ("radiance-indic", "hi", "Sunita")
                return httpx.Response(200, content=MP3)
            assert b"verbose_json" in request.content
            return httpx.Response(200, json={"text": "Hindi test", "detected_language": "hi", "audio_duration": 3})
        if host.endswith("munsit.com"):
            assert host == "ae.api.munsit.com"
            assert request.headers["x-api-key"] == "munsit-test"
            if "/text-to-speech/" in path:
                assert json.loads(request.content)["text"] == "هذا نص الاختبار"
                return httpx.Response(200, content=WAV)
            assert b"munsit-en-ar" in request.content
            return httpx.Response(200, json={"data": {"transcription": "هذا نص الاختبار", "duration": 4.5}})
        assert request.headers["authorization"] == "Bearer uplift-test"
        if path.endswith("speech-to-text"):
            assert b"scribe-mini" in request.content
            return httpx.Response(200, json={"transcript": "اردو متن"})
        payload = json.loads(request.content)
        assert payload["voiceId"] == "v_8eelc901"
        return httpx.Response(200, content=MP3)

    speech = SpeechProviders({"shunya": "shunya-test", "munsit": "munsit-test", "uplift": "uplift-test"}, munsit_region="uae",
                             transport=httpx.MockTransport(respond))
    mp3 = tmp_path / "sample.mp3"
    mp3.write_bytes(MP3)
    ogg = SAMPLES / "audio/S7_arabic_voice_note.ogg"
    with collect_provider_calls() as measurements:
        assert speech.transcribe("munsit-en-ar", ogg, "audio/ogg").language is None
        assert speech.transcribe("horizon-auto", ogg, "audio/ogg").language == "hi"
        assert speech.transcribe("scribe-mini", mp3, "audio/mpeg").language == "ur"
        assert speech.synthesize("faseeh", "هذا نص الاختبار", "ar") == (WAV, "audio/wav")
        assert speech.synthesize("radiance-indic", "नमस्ते", "hi") == (MP3, "audio/mpeg")
        assert speech.synthesize("orator", "اردو متن", "ur") == (MP3, "audio/mpeg")
    assert [call["audio_seconds"] for call in measurements[:3]] == [4.5, 3, None]
    assert calls.count(("app.shunyalabs.ai", "/api/auth/token")) == 1


def test_stt_selection_is_saved_before_processing_and_survives_retry(tmp_path):
    provider = replay_provider()
    case = CASES["S7"]
    fixture = SAMPLES / case["messages"][0]["file"]
    expected = provider.transcribe(fixture, "audio/ogg")
    requests = []

    def respond(request):
        requests.append(request.url.host)
        assert request.url.host == "api.munsit.com"
        if len(requests) == 1:
            raise RuntimeError("Interrupted after storing the message")
        return httpx.Response(200, json={"data": {"transcription": expected.text, "duration": 6}})

    speech = SpeechProviders({"openai": "test", "munsit": "test", "shunya": "test"}, transport=httpx.MockTransport(respond))
    service = create_app(SAMPLES, tmp_path, provider, "live", speech_providers=speech)
    with TestClient(service) as client:
        assert client.get("/demo/senders").json()["default_stt_model"] == "openai:gpt-transcribe"
        chat = client.post("/conversations", json={"sender": case["from_phone"]}).json()
        mid = uuid4()
        route = f"/conversations/{chat['id']}/messages"
        response = client.post(route, data={"message_id": mid.hex, "stt_model": "munsit"},
                               files={"attachments": (fixture.name, fixture.read_bytes(), "audio/ogg")},
                               headers={"Accept": "text/event-stream"})
        assert "event: error" in response.text
    with TestClient(create_app(SAMPLES, tmp_path, provider, "live", speech_providers=speech)) as client:
        saved = client.get(f"/conversations/{chat['id']}").json()
        assert saved["messages"][0]["stt_model"] == "munsit"
        assert saved["pending_message_id"] == mid.hex
        reply = client.post(route, data={"message_id": mid.hex, "stt_model": "horizon-auto"})
        assert reply.status_code == 200
        messages = reply.json()["messages"]
        assert len(messages) == 2 and messages[-1]["language"] == "ar"
        assert messages[0]["analytics"]["audio_seconds"] == 6
        assert requests == ["api.munsit.com", "api.munsit.com"]


def test_playback_uses_saved_reply_and_caches_the_clip(tmp_path):
    sent = []

    def respond(request):
        sent.append(json.loads(request.content)["text"])
        return httpx.Response(200, content=WAV)

    speech = SpeechProviders({"munsit": "test", "uplift": "test"}, transport=httpx.MockTransport(respond))
    case = CASES["S2"]
    service = create_app(SAMPLES, tmp_path, replay_provider(), "live",
                         alternate_providers={"replay": replay_provider}, speech_providers=speech)
    with TestClient(service) as client:
        chat = client.post("/conversations", json={"sender": case["from_phone"]}).json()
        root = f"/conversations/{chat['id']}/messages"
        chat = client.post(root, data={"message_id": uuid4().hex, "text": case["messages"][0]["content"]}).json()
        customer, assistant = chat["messages"]
        assert sent == []
        assert client.post(f"{root}/{customer['id']}/speech", json={"model": "faseeh"}).status_code == 404
        target = f"{root}/{assistant['id']}/speech"
        assert client.post(target, json={"model": "orator"}).status_code == 422
        assert client.post(target, json={"model": "radiance-indic"}).status_code == 422
        for _ in range(2):
            result = client.post(target, json={"model": "faseeh"})
            assert result.headers["content-type"] == "audio/wav" and result.content == WAV
        assert sent == [assistant["text"]]
        assert client.get(f"/conversations/{chat['id']}").json() == chat
        replay = client.post("/conversations", json={"sender": case["from_phone"], "mode": "replay"}).json()
        replay_root = f"/conversations/{replay['id']}/messages"
        reply = client.post(replay_root, data={"message_id": uuid4().hex, "text": case["messages"][0]["content"]})
        reply_id = reply.json()["messages"][-1]["id"]
        assert client.post(f"{replay_root}/{reply_id}/speech", json={"model": "faseeh"}).status_code == 422
        assert len(sent) == 1
    audit = Repository(tmp_path / "chs_demo.sqlite3").audit_events()
    generated = [event for event in audit if event["event"] == "voice_reply_generated"]
    assert len(generated) == 1 and generated[0]["data"]["status"] == "ok"


def test_incompatible_voice_format_does_not_save_a_message(tmp_path):
    speech = SpeechProviders({"uplift": "test"})
    case = CASES["S7"]
    audio = SAMPLES / case["messages"][0]["file"]
    with TestClient(create_app(SAMPLES, tmp_path, replay_provider(), "live", speech_providers=speech)) as client:
        chat = client.post("/conversations", json={"sender": case["from_phone"]}).json()
        path = f"/conversations/{chat['id']}"
        response = client.post(f"{path}/messages", data={"message_id": uuid4().hex, "stt_model": "scribe"},
                               files={"attachments": (audio.name, audio.read_bytes(), "audio/ogg")},
                               headers={"Accept": "text/event-stream"})
        assert response.status_code == 415
        assert client.get(path).json()["messages"] == []
