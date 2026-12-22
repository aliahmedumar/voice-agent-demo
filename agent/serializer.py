"""The wire format between the browser and the agent.

Binary messages are raw 16-bit mono PCM: 16 kHz up, 24 kHz down.
Text messages are JSON objects with a "type".
"""

import json

from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    InputTransportMessageFrame,
    InterruptionFrame,
    OutputAudioRawFrame,
    OutputTransportMessageFrame,
    OutputTransportMessageUrgentFrame,
)
from pipecat.serializers.base_serializer import FrameSerializer

SAMPLE_RATE_IN = 16000
SAMPLE_RATE_OUT = 24000
MAX_AUDIO_BYTES = SAMPLE_RATE_IN * 2  # one second
MAX_TEXT_CHARS = 2000


class BrowserSerializer(FrameSerializer):
    async def serialize(self, frame: Frame) -> list[str | bytes]:
        if isinstance(frame, OutputAudioRawFrame):
            return [frame.audio]
        if isinstance(frame, InterruptionFrame):
            return [json.dumps({"type": "interrupt"})]
        if isinstance(frame, (OutputTransportMessageFrame, OutputTransportMessageUrgentFrame)):
            return [json.dumps(frame.message)]
        return []

    async def deserialize(self, data: str | bytes) -> list[Frame]:
        if isinstance(data, bytes):
            if not data or len(data) % 2 or len(data) > MAX_AUDIO_BYTES:
                return []
            return [InputAudioRawFrame(audio=data, sample_rate=SAMPLE_RATE_IN, num_channels=1)]
        if len(data) > MAX_TEXT_CHARS:
            return []
        try:
            message = json.loads(data)
        except json.JSONDecodeError:
            return []
        return [InputTransportMessageFrame(message=message)] if isinstance(message, dict) else []
