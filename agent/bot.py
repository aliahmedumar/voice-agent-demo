"""One call: browser audio in, speech out, with Ali's calendar in between."""

import asyncio
from zoneinfo import ZoneInfo

from fastapi import WebSocket
from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import (
    EndFrame,
    OutputTransportMessageUrgentFrame,
    TTSSpeakFrame,
)
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker, ProcessorUnusablePolicy
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport
from pipecat.workers.runner import WorkerRunner

from agent.booking import BookingDesk
from agent.config import Config
from agent.events import BrowserEvents, latency_message
from agent.llm import FallbackLLMService
from agent.page_input import PageInput
from agent.prompt import GREETING, LLM_DOWN, STILL_THERE, TIME_LIMIT, system_prompt
from agent.serializer import SAMPLE_RATE_IN, SAMPLE_RATE_OUT, BrowserSerializer
from agent.speech import build_speech
from agent.tools import build_tools

IDLE_SECS = 15


async def run_call(websocket: WebSocket, config: Config, timezone: ZoneInfo, visitor: str) -> None:
    desk = BookingDesk(config.booking_url, timezone, visitor)
    stt, tts, turn_strategies = build_speech(config)
    llm = FallbackLLMService(config.llm_backends, timeout_secs=config.llm_timeout_secs)

    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            serializer=BrowserSerializer(),
            # app.py has already checked the origin.
            allowed_origins=[],
        ),
    )

    async def send(message: dict) -> None:
        await worker.queue_frame(OutputTransportMessageUrgentFrame(message=message))

    async def ask_for_email() -> None:
        await send({"type": "ask_email"})

    context = LLMContext(
        messages=[{"role": "system", "content": system_prompt(desk)}],
        tools=build_tools(desk, ask_for_email),
    )
    user, assistant = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(),
            user_turn_strategies=turn_strategies,
            user_idle_timeout=IDLE_SECS,
        ),
    )

    latency = UserBotLatencyObserver()
    worker = PipelineWorker(
        Pipeline(
            [
                transport.input(),
                PageInput(desk, send),
                stt,
                user,
                llm,
                tts,
                transport.output(),
                assistant,
            ]
        ),
        params=PipelineParams(
            audio_in_sample_rate=SAMPLE_RATE_IN,
            audio_out_sample_rate=SAMPLE_RATE_OUT,
            enable_metrics=True,
        ),
        observers=[BrowserEvents(send), latency],
        enable_rtvi=False,
        # A rejected key will not fix itself, so hang up instead of going silent.
        processor_unusable_policy=ProcessorUnusablePolicy.END,
    )
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)

    async def say_and_hang_up(text: str) -> None:
        await worker.queue_frames([TTSSpeakFrame(text), EndFrame()])

    async def enforce_time_limit() -> None:
        await asyncio.sleep(config.max_call_secs)
        await say_and_hang_up(TIME_LIMIT)

    idle_prompts = 0

    @transport.event_handler("on_client_connected")
    async def on_connected(_transport, _client):
        await send({"type": "ready", "max_secs": config.max_call_secs})
        await worker.queue_frame(TTSSpeakFrame(GREETING))

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(_transport, _client):
        await runner.cancel()

    @user.event_handler("on_user_turn_stopped")
    async def on_user_turn(_aggregator, _strategy, message):
        nonlocal idle_prompts
        idle_prompts = 0
        await send({"type": "user_text", "text": message.content})

    @user.event_handler("on_user_turn_idle")
    async def on_idle(_aggregator):
        nonlocal idle_prompts
        idle_prompts += 1
        if idle_prompts == 1:
            await worker.queue_frame(TTSSpeakFrame(STILL_THERE))
        else:
            await worker.queue_frame(EndFrame())

    @assistant.event_handler("on_assistant_turn_stopped")
    async def on_agent_turn(_aggregator, message):
        await send({"type": "agent_done", "interrupted": message.interrupted})

    @latency.event_handler("on_latency_breakdown")
    async def on_latency(_observer, breakdown):
        if message := latency_message(breakdown):
            logger.info(f"Turn latency: {message['total_ms']} ms")
            await send(message)

    @worker.event_handler("on_pipeline_error")
    async def on_error(_worker, frame):
        logger.error(f"Pipeline error: {frame.error}")
        await send({"type": "error", "message": "The agent hit a problem. Try saying that again."})
        if frame.processor is llm:
            await worker.queue_frame(TTSSpeakFrame(LLM_DOWN, append_to_context=False))

    timer = asyncio.create_task(enforce_time_limit())
    try:
        await runner.run()
    finally:
        timer.cancel()
