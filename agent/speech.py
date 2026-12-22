"""Speech-to-text and text-to-speech, either hosted (Deepgram) or on this machine."""

import os

from pipecat.turns.user_turn_strategies import UserTurnStrategies

from agent.config import Config


def build_speech(config: Config):
    """Returns (stt, tts, user turn strategies)."""
    if config.speech == "local":
        return _local()

    from pipecat.services.deepgram.flux.stt import DeepgramFluxSTTService
    from pipecat.services.deepgram.tts import DeepgramTTSService

    # Flux transcribes and decides when the caller has finished a thought, so it
    # brings its own turn strategies and none are set here.
    stt = DeepgramFluxSTTService(
        api_key=config.deepgram_api_key,
        settings=DeepgramFluxSTTService.Settings(
            model="flux-general-en",
            keyterm=["Ali Ahmed", "Pipecat", "voice agent", "recruiter"],
        ),
    )
    tts = DeepgramTTSService(
        api_key=config.deepgram_api_key,
        settings=DeepgramTTSService.Settings(voice=config.deepgram_voice),
    )
    return stt, tts, None


def _local():
    """Whisper and Kokoro on the CPU. Free and private, but much slower."""
    from pipecat.services.kokoro.tts import KokoroTTSService
    from pipecat.services.whisper.stt import WhisperSTTService

    stt = WhisperSTTService(
        device="cpu",
        compute_type="int8",
        settings=WhisperSTTService.Settings(model=os.getenv("WHISPER_MODEL") or "base.en"),
    )
    tts = KokoroTTSService(settings=KokoroTTSService.Settings(voice="af_heart"))
    return stt, tts, UserTurnStrategies()
