"""Phone the agent with a synthetic caller and print what happened.

The caller's lines are streamed in real time, silence included, so the whole
pipeline is exercised the way a browser would. Fails when the agent reports an
error or answers nothing. Every deploy ends with this call.

The caller speaks through Deepgram when DEEPGRAM_API_KEY is set, and otherwise
through Kokoro on this machine (uv run --extra local ...).

    python scripts/call.py "What has Ali built?" "Thanks, bye"
"""

import argparse
import asyncio
import json
import os
import statistics
import sys
import time

import aiohttp
import numpy as np
import websockets

RATE = 16000
CHUNK = RATE // 50  # 20 ms
DEFAULT_LINES = [
    "Hi, what has Ali built?",
    "What technology are you built with?",
    "Which companies do the speech and the language model come from? Is it Deepgram?",
    "Is he open for a call on Thursday?",
    # No email is typed, so this stops short of sending Ali a request.
    "One PM works. My name is Sam, and it's about a voice AI role.",
    "I will do that later. That's all, thank you, bye.",
]


async def speak(lines: list[str]) -> list[np.ndarray]:
    if key := os.getenv("DEEPGRAM_API_KEY"):
        return await speak_with_deepgram(lines, key)
    return speak_with_kokoro(lines)


async def speak_with_deepgram(lines: list[str], key: str) -> list[np.ndarray]:
    url = "https://api.deepgram.com/v1/speak"
    voice = {
        "model": "aura-2-orion-en",
        "encoding": "linear16",
        "sample_rate": str(RATE),
        "container": "none",
    }
    clips = []
    async with aiohttp.ClientSession(headers={"Authorization": f"Token {key}"}) as session:
        for line in lines:
            async with session.post(url, params=voice, json={"text": line}) as response:
                if response.status != 200:
                    raise SystemExit(f"Deepgram said {response.status}: {await response.text()}")
                clips.append(np.frombuffer(await response.read(), dtype="<i2"))
    return clips


def speak_with_kokoro(lines: list[str]) -> list[np.ndarray]:
    from kokoro_onnx import Kokoro
    from pipecat.services.kokoro.tts import KOKORO_CACHE_DIR, _ensure_model_files

    model, voices = KOKORO_CACHE_DIR / "kokoro-v1.0.onnx", KOKORO_CACHE_DIR / "voices-v1.0.bin"
    _ensure_model_files(model, voices)
    kokoro = Kokoro(str(model), str(voices))
    clips = []
    for line in lines:
        audio, rate = kokoro.create(line, voice="am_michael")
        at = np.arange(0, len(audio), rate / RATE)
        resampled = np.interp(at, np.arange(len(audio)), audio)
        clips.append((np.clip(resampled, -1, 1) * 32767).astype("<i2"))
    return clips


class Caller:
    def __init__(self, socket, clips):
        self.socket = socket
        self.clips = clips
        self.agent_busy = True  # the greeting comes first
        self.agent_quiet_since = time.monotonic()
        self.agent_turns = 0
        self.events: list[dict] = []
        self.closed = asyncio.Event()

    async def listen(self):
        text = ""
        async for message in self.socket:
            if isinstance(message, bytes):
                continue
            event = json.loads(message)
            self.events.append(event)
            kind = event["type"]
            if kind == "agent_speaking":
                self.agent_busy = event["on"]
                self.agent_quiet_since = time.monotonic()
            elif kind == "agent_text":
                text += event["text"] + " "
            elif kind == "agent_done":
                # A turn that only calls a tool ends without speech.
                if text:
                    print(f"  agent:  {text.strip()}")
                    self.agent_turns += 1
                text = ""
            elif kind == "user_text":
                print(f"  caller: {event['text']}")
            elif kind == "tool_call":
                print(f"    -> {event['name']} {event['args']}")
            elif kind == "tool_result":
                print(f"    <- {event['result']}")
            elif kind == "latency":
                parts = ", ".join(f"{p['label']} {p['ms']}" for p in event["parts"])
                print(f"    {event['total_ms']} ms ({parts})")
            elif kind in ("refused", "error"):
                print(f"  {kind}: {event['message']}")
        self.closed.set()

    async def talk(self):
        silence = np.zeros(CHUNK, dtype="<i2").tobytes()
        clips = iter(self.clips)
        audio, position = None, 0
        turns_heard = 0
        next_at = time.monotonic()
        while not self.closed.is_set():
            if audio is None and self._agent_is_done(turns_heard):
                audio, position = next(clips, None), 0
                turns_heard = self.agent_turns
                if audio is None:
                    turns_heard = float("inf")
            if audio is None:
                chunk = silence
            else:
                piece = audio[position : position + CHUNK]
                position += CHUNK
                chunk = np.pad(piece, (0, CHUNK - len(piece))).astype("<i2").tobytes()
                if position >= len(audio):
                    audio = None
            try:
                await self.socket.send(chunk)
            except websockets.ConnectionClosed:
                return
            next_at += 0.02
            await asyncio.sleep(max(0, next_at - time.monotonic()))

    def _agent_is_done(self, turns_heard: float) -> bool:
        quiet = time.monotonic() - self.agent_quiet_since
        return self.agent_turns > turns_heard and not self.agent_busy and quiet > 0.6


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lines", nargs="*", default=DEFAULT_LINES)
    parser.add_argument("--url", default="ws://localhost:7860/ws")
    parser.add_argument("--origin", default=None)
    parser.add_argument("--timeout", type=float, default=170)
    args = parser.parse_args()

    clips = await speak(args.lines)
    async with websockets.connect(args.url, origin=args.origin) as socket:
        caller = Caller(socket, clips)
        listening = asyncio.create_task(caller.listen())
        talking = asyncio.create_task(caller.talk())
        await asyncio.wait({listening}, timeout=args.timeout)
        talking.cancel()
        listening.cancel()
        await asyncio.gather(talking, listening, return_exceptions=True)

    turns = [e["total_ms"] for e in caller.events if e["type"] == "latency"]
    if any(e["type"] in ("error", "refused") for e in caller.events):
        return 1
    if turns:
        print(
            f"\n{len(turns)} turns, median {statistics.median(turns):.0f} ms, max {max(turns)} ms"
        )
        return 0
    print("No reply was measured.")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
