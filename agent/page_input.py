"""What visitors type on the page: messages, and the email address for a booking."""

from collections.abc import Awaitable, Callable

from pipecat.frames.frames import Frame, InputTransportMessageFrame, LLMMessagesAppendFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from agent.booking import BookingDesk
from agent.prompt import EMAIL_TYPED

MAX_CHARS = 300


class PageInput(FrameProcessor):
    def __init__(self, desk: BookingDesk, send: Callable[[dict], Awaitable[None]]):
        super().__init__()
        self._desk = desk
        self._send = send

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if not isinstance(frame, InputTransportMessageFrame):
            await self.push_frame(frame, direction)
            return
        text = frame.message.get("text")
        if direction != FrameDirection.DOWNSTREAM or not isinstance(text, str):
            return
        match frame.message.get("type"):
            case "say":
                if text := text.strip()[:MAX_CHARS]:
                    await self._tell_llm(text)
            case "email":
                # The address itself stays out of the conversation the LLM sees.
                accepted = self._desk.set_email(text)
                await self._send({"type": "email", "accepted": accepted})
                if accepted:
                    await self._tell_llm(EMAIL_TYPED)

    async def _tell_llm(self, text: str) -> None:
        await self.broadcast_interruption()
        await self.push_frame(
            LLMMessagesAppendFrame([{"role": "user", "content": text}], run_llm=True)
        )
