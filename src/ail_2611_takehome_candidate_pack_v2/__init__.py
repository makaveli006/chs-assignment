import argparse
import os
import sys
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from .api import create_app
from .providers import LiveProviders, ProviderFailure, ReplayProviders, configured_text_models
from .repository import Repository, dump
from .speech import SpeechProviders
from .triage import InputError, build_report
from .triage_store import TriageStore


ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "sample_data" / "partA"


def _live_providers() -> LiveProviders:
    load_dotenv(ROOT / ".env", override=False)
    providers = LiveProviders()
    if providers.claude is None and providers.openai is None:
        raise ProviderFailure("Live mode needs an Anthropic or OpenAI API key in the project .env. Replay mode works without keys.")
    return providers


def _replay_providers() -> ReplayProviders:
    return ReplayProviders(SAMPLES / "replay.json", SAMPLES)


def main() -> None:
    parser = argparse.ArgumentParser(prog="chs", description="CHS service desk simulator")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Start the local API")
    serve.add_argument("--mode", choices=("live", "replay"), default=os.getenv("CHS_MODE", "live"))
    serve.add_argument("--port", type=int, default=8765)
    demo = commands.add_parser("demo", help="Manage the local demonstration")
    demo.add_argument("action", choices=("reset", "audit"))
    triage = commands.add_parser("triage", help="Build a morning triage report for local review")
    triage.add_argument("--input-dir", type=Path, default=SAMPLES.parent / "partB")
    triage.add_argument("--mode", choices=("live", "replay"), default="replay")
    args = parser.parse_args()
    runtime = Path(os.getenv("CHS_RUNTIME_DIR", str(ROOT / "runtime"))).resolve()
    if args.command == "serve":
        load_dotenv(ROOT / ".env", override=False)
        factories = {"live": _live_providers, "replay": _replay_providers}
        default = factories.pop(args.mode)
        app = create_app(SAMPLES, runtime, default, args.mode, alternate_providers=factories,
                         live_text_models=configured_text_models(), triage_live_provider=_live_providers,
                         speech_providers=SpeechProviders.from_environment())
        uvicorn.run(app, host="127.0.0.1", port=args.port)
        return
    if args.command == "triage":
        try:
            report = build_report(args.input_dir, args.mode, _live_providers)
        except InputError as exc:
            parser.exit(2, f"Triage could not run: {exc}\n")
        saved = TriageStore(runtime / "chs_triage.sqlite3").save(report)
        print(f"{saved['night']}: {saved['flags']} flags, {saved['meters']} meters, {len(saved['groups'])} work orders.")
        print(f"Estimated AED {saved['tonight']['total']} tonight and AED {saved['subtotal']['total']} over the available history.")
        print(f"Report {saved['id']} saved. Open Morning Triage in the web app to review.")
        return
    repo = Repository(runtime / "chs_demo.sqlite3")
    if args.action == "reset":
        repo.reset()
        print("Demo reset. Start a new chat or reload the browser.")
    else:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        for event in repo.audit_events():
            print(dump(event))
