"""The fallback is exercised against real HTTP servers that answer like Groq does."""

import json

import pytest
from aiohttp import web
from pipecat.processors.aggregators.llm_context import LLMContext

from agent.config import LLMBackend
from agent.llm import FallbackLLMService


class FakeProvider:
    def __init__(self, status=200, text=("Hello",), breaks=False):
        self.status = status
        self.text = text
        self.breaks = breaks
        self.requests = []

    async def handle(self, request):
        self.requests.append(await request.json())
        if self.status != 200:
            return web.json_response(
                {"error": {"message": "slow down"}},
                status=self.status,
                headers={"retry-after": "20"},
            )
        chunks = [
            {
                "id": "1",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "m",
                "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}],
            }
            for text in self.text
        ]
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        if self.breaks:
            # Groq answers 200 and then reports a function call it could not parse.
            error = {"error": {"message": "Parsing failed.", "type": "invalid_request_error"}}
            body = body.replace("data: [DONE]", f"data: {json.dumps(error)}")
        return web.Response(text=body, content_type="text/event-stream")


@pytest.fixture
async def serve():
    runners = []

    async def start(provider, name, **extra):
        app = web.Application()
        app.router.add_post("/v1/chat/completions", provider.handle)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        runners.append(runner)
        port = site._server.sockets[0].getsockname()[1]
        return LLMBackend(name, name, f"http://127.0.0.1:{port}/v1", "key", extra)

    yield start
    for runner in runners:
        await runner.cleanup()


async def ask(service):
    context = LLMContext(messages=[{"role": "user", "content": "hi"}])
    stream = await service.get_chat_completions(context)
    return "".join([c.choices[0].delta.content or "" async for c in stream])


async def test_a_rate_limited_model_is_skipped_and_then_rested(serve):
    limited, healthy = FakeProvider(429), FakeProvider()
    service = FallbackLLMService(
        (await serve(limited, "big", reasoning_effort="low"), await serve(healthy, "small")),
        timeout_secs=2,
    )
    assert await ask(service) == "Hello"
    assert await ask(service) == "Hello"
    assert len(limited.requests) == 1
    assert len(healthy.requests) == 2
    assert limited.requests[0]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in healthy.requests[0]
    assert healthy.requests[0]["model"] == "small"


async def test_the_error_surfaces_when_every_model_fails(serve):
    service = FallbackLLMService(
        (await serve(FakeProvider(429), "a"), await serve(FakeProvider(500), "b")), timeout_secs=2
    )
    with pytest.raises(Exception, match="slow down"):
        await ask(service)


async def test_a_reply_ends_at_its_first_question(serve):
    talkative = FakeProvider(text=("Which time", " works? Great", ", booking ten now."))
    service = FallbackLLMService((await serve(talkative, "a"),), timeout_secs=2)
    assert await ask(service) == "Which time works?"


async def test_a_reply_that_breaks_before_any_text_is_retried(serve):
    broken, healthy = FakeProvider(text=("",), breaks=True), FakeProvider()
    service = FallbackLLMService(
        (await serve(broken, "a"), await serve(healthy, "b")), timeout_secs=2
    )
    assert await ask(service) == "Hello"


async def test_a_reply_that_breaks_halfway_is_not_repeated(serve):
    broken, healthy = FakeProvider(text=("He builds",), breaks=True), FakeProvider()
    service = FallbackLLMService(
        (await serve(broken, "a"), await serve(healthy, "b")), timeout_secs=2
    )
    with pytest.raises(Exception, match="Parsing failed"):
        await ask(service)
    assert healthy.requests == []
