"""Tells the browser what the agent is doing: transcript, tool calls and latency."""

from collections.abc import Awaitable, Callable
from typing import Any

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    FunctionCallInProgressFrame,
    FunctionCallResultFrame,
    InterimTranscriptionFrame,
    TTSTextFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.observers.base_observer import BaseObserver, FramePushed
from pipecat.observers.user_bot_latency_observer import LatencyBreakdown, MeasuredFrom
from pipecat.processors.frame_processor import FrameDirection
from pipecat.transports.base_output import BaseOutputTransport

Send = Callable[[dict[str, Any]], Awaitable[None]]


class BrowserEvents(BaseObserver):
    def __init__(self, send: Send):
        super().__init__()
        self._send = send
        self._seen: set[int] = set()

    async def on_push_frame(self, data: FramePushed):
        frame = data.frame
        if data.direction != FrameDirection.DOWNSTREAM:
            return

        # The output transport releases text as it is spoken, so only its copy counts.
        if isinstance(frame, TTSTextFrame):
            if isinstance(data.source, BaseOutputTransport):
                await self._send({"type": "agent_text", "text": frame.text})
            return

        message = self._message(frame)
        if message and frame.id not in self._seen:
            self._seen.add(frame.id)
            await self._send(message)

    @staticmethod
    def _message(frame) -> dict[str, Any] | None:
        match frame:
            case InterimTranscriptionFrame():
                return {"type": "user_partial", "text": frame.text}
            case UserStartedSpeakingFrame():
                return {"type": "user_speaking", "on": True}
            case UserStoppedSpeakingFrame():
                return {"type": "user_speaking", "on": False}
            case BotStartedSpeakingFrame():
                return {"type": "agent_speaking", "on": True}
            case BotStoppedSpeakingFrame():
                return {"type": "agent_speaking", "on": False}
            case FunctionCallInProgressFrame():
                return {
                    "type": "tool_call",
                    "id": frame.tool_call_id,
                    "name": frame.function_name,
                    "args": dict(frame.arguments or {}),
                }
            case FunctionCallResultFrame():
                return {
                    "type": "tool_result",
                    "id": frame.tool_call_id,
                    "name": frame.function_name,
                    "result": frame.result,
                }
        return None


def latency_message(breakdown: LatencyBreakdown) -> dict[str, Any] | None:
    """One measured turn: caller goes silent to agent audio leaving the server."""
    if breakdown.measured_from is not MeasuredFrom.USER_SILENCE:
        return None
    return {
        "type": "latency",
        "total_ms": round(breakdown.total_secs * 1000),
        "parts": [
            {"key": c.key, "label": c.label, "ms": round(c.duration_secs * 1000)}
            for c in breakdown.contributions
        ],
    }
