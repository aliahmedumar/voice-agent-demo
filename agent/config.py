"""All settings come from environment variables (see .env.example)."""

import os
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


@dataclass(frozen=True)
class LLMBackend:
    """One OpenAI-compatible model the agent can use."""

    name: str
    model: str
    base_url: str
    api_key: str
    extra: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Config:
    speech: str
    deepgram_api_key: str
    deepgram_voice: str
    llm_backends: tuple[LLMBackend, ...]
    llm_timeout_secs: float
    allowed_origins: tuple[str, ...]
    trust_proxy: bool
    max_call_secs: int
    max_concurrent_calls: int
    max_calls_per_visitor_per_hour: int
    max_calls_per_day: int
    booking_url: str

    @classmethod
    def from_env(cls) -> "Config":
        config = cls(
            speech=os.getenv("SPEECH") or "deepgram",
            deepgram_api_key=os.getenv("DEEPGRAM_API_KEY", ""),
            deepgram_voice=os.getenv("DEEPGRAM_VOICE") or "aura-2-thalia-en",
            llm_backends=tuple(_llm_backends()),
            llm_timeout_secs=float(os.getenv("LLM_TIMEOUT_SECS") or 4),
            allowed_origins=tuple(
                o.strip().rstrip("/")
                for o in os.getenv("ALLOWED_ORIGINS", "").split(",")
                if o.strip()
            ),
            trust_proxy=os.getenv("TRUST_PROXY", "").lower() in ("1", "true", "yes"),
            max_call_secs=_int("MAX_CALL_SECS", 180),
            max_concurrent_calls=_int("MAX_CONCURRENT_CALLS", 2),
            max_calls_per_visitor_per_hour=_int("MAX_CALLS_PER_VISITOR_PER_HOUR", 5),
            max_calls_per_day=_int("MAX_CALLS_PER_DAY", 20),
            booking_url=os.getenv("BOOKING_URL") or "https://aliahmed.work/api/book",
        )
        config.validate()
        return config

    def validate(self) -> None:
        if self.speech not in ("deepgram", "local"):
            raise SystemExit("SPEECH must be 'deepgram' or 'local'.")
        if self.speech == "deepgram" and not self.deepgram_api_key:
            raise SystemExit("DEEPGRAM_API_KEY is missing. Add it to your .env file.")
        if not self.llm_backends:
            raise SystemExit("No LLM configured. Add GROQ_API_KEY to your .env file.")


def _llm_backends() -> list[LLMBackend]:
    """Models in the order they are tried.

    Groq's free limits are counted per model, so a second Groq model is a useful
    fallback on the same key. LLM_BASE_URL adds any other OpenAI-compatible
    server: a paid provider, or llama.cpp / Ollama running locally.
    """
    backends = []
    if key := os.getenv("GROQ_API_KEY"):
        models = os.getenv("GROQ_MODELS") or "openai/gpt-oss-120b,openai/gpt-oss-20b"
        for model in models.split(","):
            model = model.strip()
            backends.append(
                LLMBackend(
                    name=f"groq/{model}",
                    model=model,
                    base_url="https://api.groq.com/openai/v1",
                    api_key=key,
                    extra={"reasoning_effort": "low"} if "gpt-oss" in model else {},
                )
            )
    if base_url := os.getenv("LLM_BASE_URL"):
        model = os.getenv("LLM_MODEL") or "local"
        backends.append(
            LLMBackend(
                name=f"custom/{model}",
                model=model,
                base_url=base_url,
                api_key=os.getenv("LLM_API_KEY") or "not-needed",
            )
        )
    return backends
