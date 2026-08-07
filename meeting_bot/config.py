"""Configuration for the Feishu meeting voice bot.

All knobs are environment-driven so the bot can run as a service next to the
Hermes gateway without a second config file. See meeting_bot/README.md.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(key: str, default: str = "") -> str:
    return (os.environ.get(key) or default).strip()


def _env_int(key: str, default: int) -> int:
    raw = _env(key)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(key: str, default: float) -> float:
    raw = _env(key)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_bool(key: str, default: bool = False) -> bool:
    raw = _env(key).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _env_list(key: str, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    raw = _env(key)
    if not raw:
        return default
    return tuple(part.strip() for part in raw.split(",") if part.strip())


ASR_RATE = 16_000  # faster-whisper expects 16 kHz mono


@dataclass(slots=True)
class AudioConfig:
    """Device selection and framing for the loopback transport."""

    # Substring match against sounddevice device names (case-insensitive).
    # Windows + VB-Cable A/B topology:
    #   input_device  = "CABLE-A Output"  (carries the meeting's audio)
    #   output_device = "CABLE-B Input"   (becomes the Feishu client's mic)
    input_device: str = field(default_factory=lambda: _env("MEETING_BOT_INPUT_DEVICE", "CABLE-A Output"))
    output_device: str = field(default_factory=lambda: _env("MEETING_BOT_OUTPUT_DEVICE", "CABLE-B Input"))
    # 0 lets the transport adopt the device's native rate and resample to 16k.
    capture_rate: int = field(default_factory=lambda: _env_int("MEETING_BOT_CAPTURE_RATE", 48_000))
    playback_rate: int = field(default_factory=lambda: _env_int("MEETING_BOT_PLAYBACK_RATE", 48_000))
    frame_ms: int = field(default_factory=lambda: _env_int("MEETING_BOT_FRAME_MS", 20))

    @property
    def frame_samples(self) -> int:
        return ASR_RATE * self.frame_ms // 1000


@dataclass(slots=True)
class VADConfig:
    """Utterance segmentation thresholds."""

    aggressiveness: int = field(default_factory=lambda: _env_int("MEETING_BOT_VAD_LEVEL", 2))
    silence_ms: int = field(default_factory=lambda: _env_int("MEETING_BOT_SILENCE_MS", 800))
    min_utterance_ms: int = field(default_factory=lambda: _env_int("MEETING_BOT_MIN_UTTERANCE_MS", 500))
    max_utterance_ms: int = field(default_factory=lambda: _env_int("MEETING_BOT_MAX_UTTERANCE_MS", 25_000))
    preroll_ms: int = field(default_factory=lambda: _env_int("MEETING_BOT_PREROLL_MS", 320))
    # Energy fallback when webrtcvad is unavailable (RMS on int16).
    energy_threshold: float = field(default_factory=lambda: _env_float("MEETING_BOT_ENERGY_THRESHOLD", 380.0))


@dataclass(slots=True)
class ASRConfig:
    model: str = field(default_factory=lambda: _env("MEETING_BOT_ASR_MODEL", "small"))
    device: str = field(default_factory=lambda: _env("MEETING_BOT_ASR_DEVICE", "auto"))
    compute_type: str = field(default_factory=lambda: _env("MEETING_BOT_ASR_COMPUTE", "int8"))
    language: str = field(default_factory=lambda: _env("MEETING_BOT_ASR_LANGUAGE", "zh"))
    beam_size: int = field(default_factory=lambda: _env_int("MEETING_BOT_ASR_BEAM", 1))
    # Whisper decides Simplified vs Traditional per segment and left alone will
    # happily return 我們下週 for Simplified input, which breaks wake-word
    # matching. A Simplified prompt biases the decoder; it is not transcribed.
    # Set to empty to disable, or override for a Traditional-script meeting.
    initial_prompt: str = field(
        default_factory=lambda: _env(
            "MEETING_BOT_ASR_PROMPT",
            "以下是简体中文会议记录。",
        )
    )


@dataclass(slots=True)
class TTSConfig:
    voice: str = field(default_factory=lambda: _env("MEETING_BOT_TTS_VOICE", "zh-CN-XiaoxiaoNeural"))
    rate: str = field(default_factory=lambda: _env("MEETING_BOT_TTS_RATE", "+8%"))
    volume: str = field(default_factory=lambda: _env("MEETING_BOT_TTS_VOLUME", "+0%"))


def _provider_from_hermes_config(name: str) -> dict[str, str]:
    """Look up a `custom_providers` entry in hermes/config.yaml.

    Lets the meeting bot reuse a gateway already configured for the agent
    instead of duplicating the credential into another file. Returns {} on any
    problem — the env vars stay authoritative, this is only a fallback.
    """

    import os

    candidates = [
        os.environ.get("HERMES_CONFIG"),
        os.path.join("hermes", "config.yaml"),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hermes", "config.yaml"),
    ]
    for path in candidates:
        if not path or not os.path.isfile(path):
            continue
        try:
            import yaml

            with open(path, encoding="utf-8") as handle:
                data = yaml.safe_load(handle) or {}
        except Exception:
            continue
        for entry in data.get("custom_providers") or []:
            if isinstance(entry, dict) and str(entry.get("name", "")).lower() == name.lower():
                return {k: str(v) for k, v in entry.items() if isinstance(v, (str, int, float))}
    return {}


def _llm_default(
    key: str,
    env_names: tuple[str, ...],
    fallback: str = "",
    *,
    inherit: bool = True,
) -> str:
    """Resolve a setting: env var, then hermes custom_providers, then fallback.

    ``inherit=False`` skips the hermes lookup. Used for the model name: the
    endpoint and credential are worth reusing, but a model pinned in someone
    else's provider entry goes stale silently and only shows up as a 404 at
    the first question asked in a live meeting.
    """

    for env_name in env_names:
        value = _env(env_name)
        if value:
            return value
    if not inherit:
        return fallback
    provider = _provider_from_hermes_config(_env("MEETING_BOT_LLM_PROVIDER", "JeasAPI"))
    return provider.get(key) or fallback


@dataclass(slots=True)
class BrainConfig:
    """When to speak, and how the LLM is reached."""

    wake_words: tuple[str, ...] = field(
        default_factory=lambda: _env_list("MEETING_BOT_WAKE_WORDS", ("小助手", "助手", "hermes"))
    )
    # If true the bot answers any detected question, not just wake-word turns.
    answer_all_questions: bool = field(default_factory=lambda: _env_bool("MEETING_BOT_ANSWER_ALL"))
    max_context_turns: int = field(default_factory=lambda: _env_int("MEETING_BOT_CONTEXT_TURNS", 14))
    reply_char_limit: int = field(default_factory=lambda: _env_int("MEETING_BOT_REPLY_CHARS", 220))
    base_url: str = field(
        default_factory=lambda: _llm_default("base_url", ("MEETING_BOT_LLM_BASE_URL",))
    )
    api_key: str = field(
        default_factory=lambda: _llm_default(
            "api_key", ("MEETING_BOT_LLM_API_KEY", "JEASAPI_API_KEY")
        )
    )
    model: str = field(
        default_factory=lambda: _llm_default(
            "model", ("MEETING_BOT_LLM_MODEL",), "gpt-5.4", inherit=False
        )
    )
    timeout: float = field(default_factory=lambda: _env_float("MEETING_BOT_LLM_TIMEOUT", 25.0))
    system_prompt: str = field(
        default_factory=lambda: _env(
            "MEETING_BOT_SYSTEM_PROMPT",
            "你是会议里的语音助手。你听到的是实时转写，可能有错字。"
            "只在被点名或被明确提问时回答。回答要口语化、一句到三句话说完，"
            "不要念标点符号，不要说“根据转写”。不确定就直接说不确定。",
        )
    )


@dataclass(slots=True)
class BotConfig:
    audio: AudioConfig = field(default_factory=AudioConfig)
    vad: VADConfig = field(default_factory=VADConfig)
    asr: ASRConfig = field(default_factory=ASRConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)
    brain: BrainConfig = field(default_factory=BrainConfig)
    transport: str = field(default_factory=lambda: _env("MEETING_BOT_TRANSPORT", "loopback"))
    # Announce presence in the meeting chat on join. Keep this on.
    announce_on_join: bool = field(default_factory=lambda: _env_bool("MEETING_BOT_ANNOUNCE", True))
    transcript_dir: str = field(default_factory=lambda: _env("MEETING_BOT_TRANSCRIPT_DIR", "meeting_bot/transcripts"))

    @classmethod
    def from_env(cls) -> "BotConfig":
        return cls()
