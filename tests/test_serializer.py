import json

from pipecat.frames.frames import (
    InputAudioRawFrame,
    InputTransportMessageFrame,
    InterruptionFrame,
    OutputAudioRawFrame,
    OutputTransportMessageUrgentFrame,
)

from agent.serializer import BrowserSerializer


async def test_audio_travels_as_raw_pcm():
    serializer = BrowserSerializer()
    [frame] = await serializer.deserialize(b"\x01\x02" * 320)
    assert isinstance(frame, InputAudioRawFrame) and frame.sample_rate == 16000
    out = OutputAudioRawFrame(audio=b"\x03\x04", sample_rate=24000, num_channels=1)
    assert await serializer.serialize(out) == [b"\x03\x04"]


async def test_events_travel_as_json():
    serializer = BrowserSerializer()
    [text] = await serializer.serialize(OutputTransportMessageUrgentFrame(message={"type": "x"}))
    assert json.loads(text) == {"type": "x"}
    [text] = await serializer.serialize(InterruptionFrame())
    assert json.loads(text) == {"type": "interrupt"}
    [frame] = await serializer.deserialize('{"type": "say", "text": "hi"}')
    assert isinstance(frame, InputTransportMessageFrame)


async def test_malformed_input_is_dropped():
    serializer = BrowserSerializer()
    for bad in (b"", b"\x01", b"\x00" * 64000, "not json", "[1]", '"text"', "{" + "x" * 5000):
        assert await serializer.deserialize(bad) == []
