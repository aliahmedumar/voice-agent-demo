"""Lets visitors without a microphone type to the agent instead."""

from pipecat.frames.frames import Frame, InputTransportMessageFrame, LLMMessagesAppendFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

MAX_CHARS = 300


class TypedInput(FrameProcessor):
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if not isinstance(frame, InputTransportMessageFrame):
            await self.push_frame(frame, direction)
            return
        if direction != FrameDirection.DOWNSTREAM or frame.message.get("type") != "say":
            return
        text = frame.message.get("text")
        if isinstance(text, str) and (text := text.strip()[:MAX_CHARS]):
            await self.broadcast_interruption()
            await self.push_frame(
                LLMMessagesAppendFrame([{"role": "user", "content": text}], run_llm=True)
            )
