"""An LLM service that moves to the next model when one is rate limited or slow.

Free tiers return 429 often. A caller should hear an answer, not an error, so
the request is retried on the next backend before any text has been spoken.
"""

import asyncio
import time

from loguru import logger
from openai import APIError, AsyncOpenAI
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.openai.llm import OpenAILLMService

from agent.config import LLMBackend

COOLDOWN_SECS = 30


class FallbackLLMService(OpenAILLMService):
    supports_developer_role = False

    def __init__(self, backends: tuple[LLMBackend, ...], *, timeout_secs: float, **kwargs):
        first = backends[0]
        super().__init__(
            api_key=first.api_key,
            base_url=first.base_url,
            settings=self.Settings(model=first.model, temperature=0.3),
            **kwargs,
        )
        self._timeout_secs = timeout_secs
        self._backends = backends
        # The SDK's own retries wait out the rate limit on the same model.
        self._clients: list[AsyncOpenAI] = [
            self.create_client(b.api_key, b.base_url).with_options(max_retries=0) for b in backends
        ]
        self._resting_until = [0.0] * len(backends)

    async def get_chat_completions(self, context: LLMContext):
        request = await self.get_llm_adapter().get_llm_invocation_params(
            context,
            system_instruction=self._settings.system_instruction,
            convert_developer_to_user=True,
        )
        params = self.build_chat_completion_params(request)

        order = self._order()
        for attempt, i in enumerate(order, start=1):
            backend = self._backends[i]
            try:
                return await asyncio.wait_for(
                    self._clients[i].chat.completions.create(
                        **{**params, "model": backend.model, **backend.extra}
                    ),
                    timeout=self._timeout_secs,
                )
            except (APIError, TimeoutError) as error:
                self._resting_until[i] = time.monotonic() + COOLDOWN_SECS
                logger.warning(f"{backend.name} failed ({type(error).__name__}): {error}")
                if attempt == len(order):
                    raise

    def _order(self) -> list[int]:
        """Backends as listed, with the ones that failed recently moved to the end."""
        now = time.monotonic()
        return sorted(range(len(self._backends)), key=lambda i: self._resting_until[i] > now)
