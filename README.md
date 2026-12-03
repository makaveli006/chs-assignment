# CHS Service Desk

Part A is a local WhatsApp-style simulator for equipment service requests. The browser has a customer chat and a dispatcher queue. It uses fictional sender numbers and the supplied CHS fixtures.

## Run the app

Requires `uv`, Python 3.13, Node.js 24 LTS, and npm. From this directory:

```sh
uv sync --locked
npm --prefix web ci
uv run chs serve
npm --prefix web run web
```

Run the last command in a second terminal. Open [the browser app](http://localhost:8081). The local API listens on `127.0.0.1:8765`. If you change the API port, set `EXPO_PUBLIC_API_URL` for the web process.

The default is **live provider mode**. Put `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` in the existing root `.env`. The backend loads credentials at runtime. `.env.example` lists the names and optional model overrides.

Use the **Live / Replay** control in Customer Chat to switch from the browser. Switching during a chat opens a new conversation for the same sender and keeps the earlier tickets. You can also start the API with `uv run chs serve --mode replay` to select replay by default. The seven scenario buttons load their messages and attachments. In Live mode, **Send message** runs the provider calls. Replay substitutes fixture-based model outputs and uses the same policy, SQLite, and dispatcher flow. It supports the seven cases, serial-only follow-ups, and the documented S5 follow-up below.

In Live Customer Chat, **Model** selects the text model and **Speech to text** selects the voice-note transcriber. The current default is OpenAI GPT-Transcribe (or the existing `CHS_AUDIO_MODEL` override). Optional keys in `.env.example` enable Munsit for Arabic or Arabic/English, Shunya Horizon Auto for multilingual recognition, and Uplift Scribe for Urdu MP3 files. Set `CHS_MUNSIT_REGION=uae` when the Munsit key came from its UAE dashboard.

**Text to speech** starts at **Text only**. Select Munsit Faseeh for Arabic, Shunya Radiance Indic for English, Hindi or Urdu, or Uplift Orator for Urdu, then choose **Play voice reply** on a saved reply. Speech is synthesized on request and reused for repeat playback. Replay makes no speech API calls. The hosted speech providers receive synthetic audio or the saved reply for the chosen operation. Munsit documents retention of transcripts and uploaded audio. [Munsit retention](https://docs.munsit.com/speech-to-text/transcribe)

## Part B · Morning Triage

Open **Morning Triage** and click **Run triage**. Replay is selected by default and works without credentials. The supplied night has 113 flags on 93 meters. Select the Block E gateway investigation to see 12 stale meters grouped into one developer job, or the Block D investigation to see 20 warm-supply flags grouped into one plant job. **Show flag evidence** exposes the source flags. Use **Edit** and **Save draft**, then **Approve** or **Reject**. Decisions are stored locally and nothing is sent.

To review a different night, put the same six files together and run `uv run chs triage --input-dir <folder> --mode replay`. The browser loads the most recent saved report on refresh. Each run creates a new set of drafts. Earlier reports and decisions are kept in `runtime/chs_triage.sqlite3`. The Part A demo reset opens a new chat session. Running triage again prepares a fresh review queue.

Python groups and prices the flags using the example tariff. Amounts cover only supported meter-nights, use an earlier median or the registered typical usage as the baseline, and are estimates for review. The screen shows underbilling, overbilling, uncertainty, missing reads, and the input assumptions. Live mode uses the Anthropic key for one bounded call considering up to ten investigations. It selects from allowed cause and check options. Python renders the order and owns all figures, locations, routing, and review state. Templates cover the other investigations and degraded runs.

See [the one-page Part B design note](PART_B_DESIGN.md) for the billing and efficiency extensions.

## Run the demo and tests

- Start with **S1 Dental clinic**. Send the message, switch to **Dispatcher queue**, and review the ticket. Enter a date and time in Dubai time and click **Confirm visit**. **Open chat** shows the dispatcher’s reply.
- Run **S4 Compressor alarm** next. The chat reply is in Urdu, the technician ticket is in English, and the image contributes serial `SC-LT-51231` and alarm `A12`. The requested time stays on the ticket when you approve an actual time.
- To continue a missing-serial case in replay, send `SPL-SB-1288` in S2 or `PAC-SF-3310` in S7. For S5, try “I am Noor from Demo Bakery, at the Al Quoz shop. Serial DEMO-1234. The AC is down and the shop has closed.” The dispatcher has to record the callback before booking.
- Before recording, run `uv run chs demo reset`. It opens a fresh session for both screens. `uv run chs demo audit` prints timestamped events from all sessions as JSON Lines.
- Run `uv run pytest -q`, `npm --prefix web run typecheck`, and `npm --prefix web run lint` to verify the backend and web app.

## How the workflow works

The Python API resolves the sender and scopes machine lookups to authorized sites. LangGraph and SQLite checkpoints retain intake facts by conversation ID, while SQLite stores the chat, ticket, dispatcher approval, and audit trail. The dispatcher action commits the visit and the chat confirmation together. Ticket JSON keeps the requested time in its original wording and uses the status values defined by CHS.

Claude Sonnet 5.5 extracts multilingual facts and writes the English technician summary by default. Python validates its result with Pydantic and applies the service policy. The selected text model drafts routine acknowledgments and follow-up questions in live mode using the action approved by Python. Reviewed wording covers safety, service policy notices, dispatcher confirmations, and degraded operation. OpenAI GPT-5.4 mini reads image labels and alarms. The browser renders Arabic and Urdu right to left and plays customer voice notes and on-demand spoken replies.

The API is bound to loopback and the UI simulates both roles. Provider calls receive only the content needed for the current turn. Upload limits, file signatures, and server-generated filenames apply before provider calls. The demo keeps synthetic messages and audit records on disk under `runtime/`. Unusable provider output sends the input to the dispatcher queue with a recovery message. The four template languages and sample media are the main evaluation targets.

## Real WhatsApp connection

Register a business number and point Meta’s webhook at a production FastAPI endpoint. Verify webhook signatures and use Meta’s sender and message IDs for contact lookup and deduplication. Fetch attached media through Meta’s API, then pass it to the same intake workflow. Protect dispatcher actions with staff authentication and send confirmations through the WhatsApp API after approval.

## Indicative Part A model cost

The brief assumes 150 tickets a month, or roughly 1,200 customer turns, 18.75 audio minutes, and 30 photos. These token counts are estimates for budgeting. Replay has zero provider usage.

| Model | Monthly assumption and unit prices | Estimate |
|---|---|---:|
| Claude Sonnet 5.5 | 2,200 input and 260 output tokens per turn for extraction and reply drafting, at $2 and $10 per million | $8.40 |
| GPT-5.4 mini | 1,000 input and 200 output tokens per photo at $0.75 and $4.50 per million | $0.05 |
| GPT-Transcribe | 18.75 minutes at $0.0045 per minute | $0.08 |

The Part A estimate is **about $8.53/month** for model calls at that usage. Hosting and WhatsApp messaging are outside this local demo estimate. [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing) · [OpenAI vision model pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini) · [OpenAI transcription pricing](https://developers.openai.com/api/docs/models/gpt-transcribe)

## Indicative Part B model cost

One measured Live run took about 3.6 seconds and cost **$0.00734** for Claude Sonnet 5.5 at $2 per million input tokens and $10 per million output tokens. At one run each night for 30 nights over about 2,500 meters with 150 flags per night, budget **about $0.22/month** at comparable prompt size. The model receives evidence for at most ten ranked investigations per run. Replay has zero API cost. The local implementation has no hosting or outbound messaging cost. [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)
