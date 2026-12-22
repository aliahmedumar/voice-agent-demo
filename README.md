# Voice agent demo

A voice agent you can call from the browser. It answers the phone for a fictional bike repair shop, checks a calendar, books an appointment, and shows how long every reply took.

Built by [Ali Ahmed](https://aliahmed.work), AI Engineer (Voice AI & Agents).

## What it does

- Holds a spoken conversation in real time, and stops talking when you interrupt.
- Books, moves and cancels appointments through tool calls. The calendar decides what is free, not the model.
- Measures each reply from the moment you stop talking to the first sound leaving the server, and breaks that time down by stage on the page.
- Switches to a second model when the first is rate limited, before the caller hears anything.
- Limits call length, simultaneous calls, calls per visitor and calls per day, so a public link cannot drain the quota.
- Accepts typed messages for visitors without a microphone.

## How it works

```mermaid
flowchart LR
  mic[Browser mic] -- 16 kHz PCM --> stt[Deepgram Flux<br>speech-to-text and end of turn]
  stt --> llm[gpt-oss on Groq]
  llm <--> tools[Calendar tools]
  llm --> tts[Deepgram Aura-2<br>text-to-speech]
  tts -- 24 kHz PCM --> speaker[Browser speaker]
```

Everything runs in one [Pipecat](https://github.com/pipecat-ai/pipecat) pipeline behind one FastAPI WebSocket.

| File | Job |
|---|---|
| `agent/bot.py` | Builds the pipeline for one call |
| `agent/tools.py`, `agent/calendar.py` | Functions the model can call, and the booking rules |
| `agent/llm.py` | Model fallback |
| `agent/events.py` | Sends transcript, tool calls and latency to the page |
| `agent/limits.py` | Call limits |
| `web/` | The page. Plain JavaScript and Web Audio, no build step |

## Design choices

**WebSocket instead of WebRTC.** WebRTC copes better with poor networks, but it needs UDP ports and often a TURN server. A WebSocket works through any HTTPS proxy, which matters more for a demo opened from office networks.

**The model cannot invent an opening.** `book_appointment` rejects a time that is not free and returns the closest open ones. The appointment card on the page is filled only from that function's result.

**Turn detection belongs to speech-to-text.** Flux judges from the words and the audio whether you have finished, instead of waiting for a fixed silence.

**Nothing is stored by this app.** Each call has its own calendar in memory, and it disappears when the call ends. Audio is processed by Deepgram and text by Groq.

## Run it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), a [Deepgram](https://console.deepgram.com) key and a [Groq](https://console.groq.com/keys) key. Both have free tiers.

```bash
git clone https://github.com/aliahmedumar/voice-agent-demo.git
cd voice-agent-demo
cp .env.example .env    # then paste the two keys into .env
uv run uvicorn app:app --port 7860
```

Open http://localhost:7860 and start the call. To put it on a server, see [DEPLOY.md](DEPLOY.md).

### Without any accounts

Speech can run on your own CPU with Whisper and Kokoro, and any OpenAI-compatible server (Ollama, llama.cpp) can be the model. It works, but replies take seconds.

```bash
uv sync --extra local
SPEECH=local LLM_BASE_URL=http://localhost:11434/v1 LLM_MODEL=gpt-oss:20b LLM_TIMEOUT_SECS=60 \
  uv run --extra local uvicorn app:app --port 7860
```

## Test it

```bash
uv run pytest
```

`scripts/call.py` phones a running agent with a synthetic caller, prints the conversation with the time of every reply, and fails if no appointment was booked:

```bash
uv run --extra local python scripts/call.py
```

## License

MIT
