"""
Named latency profiles for the Gemini realtime model.

A profile is chosen per session (room metadata -> HELEN_LATENCY_PROFILE env -> user_config
"latency_profile" -> DEFAULT_PROFILE) so the benchmark can A/B them against a single worker.
"""
import json
import logging
import os
from typing import Any, Dict, Optional

from google.genai import types

logger = logging.getLogger(__name__)

DEFAULT_PROFILE = "gated_fast"  # chosen from benchmarks/RESULTS.md
# Non-model setting carried in a profile: whether to run BVC noise cancellation on user audio.
NOISE_CANCELLATION_KEY = "_noise_cancellation"


def model_kwargs(profile: str) -> Dict[str, Any]:
    return {k: v for k, v in PROFILES[profile].items() if not k.startswith("_")}


def use_noise_cancellation(profile: str) -> bool:
    return PROFILES[profile].get(NOISE_CANCELLATION_KEY, True)


# Non-model setting: run turn detection locally with Silero VAD instead of on Gemini's server.
LOCAL_VAD_KEY = "_local_vad_silence_s"


# Non-model-kwarg setting: override the configured Gemini model for this profile.
MODEL_KEY = "_model"


def model_override(profile: str) -> Optional[str]:
    return PROFILES[profile].get(MODEL_KEY)


# Non-model-kwarg setting: forward audio to Gemini only while the user speaks (gated_realtime.py).
GATE_AUDIO_KEY = "_gate_audio"


def gate_audio(profile: str) -> bool:
    return bool(PROFILES[profile].get(GATE_AUDIO_KEY))


def local_vad_silence(profile: str) -> Optional[float]:
    """Seconds of silence that end the user's turn when local VAD is used, else None."""
    return PROFILES[profile].get(LOCAL_VAD_KEY)

# Each profile maps to extra kwargs for google.realtime.RealtimeModel.
PROFILES: Dict[str, Dict[str, Any]] = {
    # Plugin / API defaults - what Helen shipped with.
    "baseline": {},
}


def _vad(end: types.EndSensitivity, silence_ms: int, prefix_ms: Optional[int] = None) -> types.RealtimeInputConfig:
    return types.RealtimeInputConfig(
        automatic_activity_detection=types.AutomaticActivityDetection(
            end_of_speech_sensitivity=end,
            silence_duration_ms=silence_ms,
            prefix_padding_ms=prefix_ms,
        )
    )


def _register_profiles() -> None:
    no_thinking = types.ThinkingConfig(thinking_budget=0)
    PROFILES.update(
        {
            # Only disable "thinking" on the native-audio model.
            "no_thinking": {"thinking_config": no_thinking},
            # Only make end-of-turn detection snappier.
            "fast_vad": {"realtime_input_config": _vad(types.EndSensitivity.END_SENSITIVITY_HIGH, 300)},
            # Both together.
            "fast": {
                "thinking_config": no_thinking,
                "realtime_input_config": _vad(types.EndSensitivity.END_SENSITIVITY_HIGH, 300),
            },
            # fast, with the BVC noise-cancellation filter removed from the input path.
            "fast_no_nc": {
                "thinking_config": no_thinking,
                "realtime_input_config": _vad(types.EndSensitivity.END_SENSITIVITY_HIGH, 300),
                NOISE_CANCELLATION_KEY: False,
            },
            # Turn detection moved to the agent: local Silero VAD decides when the user stops and
            # sends explicit activity start/end to Gemini (server-side VAD disabled).
            "local_vad": {
                "thinking_config": no_thinking,
                "realtime_input_config": types.RealtimeInputConfig(
                    automatic_activity_detection=types.AutomaticActivityDetection(disabled=True)
                ),
                LOCAL_VAD_KEY: 0.4,
            },
            # Speech-gated input + audio_stream_end flush (fixes the growing-latency backlog).
            "gated": {GATE_AUDIO_KEY: True},
            "gated_fast": {
                "thinking_config": no_thinking,
                "realtime_input_config": _vad(types.EndSensitivity.END_SENSITIVITY_HIGH, 300),
                GATE_AUDIO_KEY: True,
            },
            # Newer Gemini Live models (API defaults otherwise).
            "live31": {MODEL_KEY: "gemini-3.1-flash-live-preview"},
            "live38": {MODEL_KEY: "gemini-3.8-live"},
            # Aggressive: very short silence window (may cut off slow speakers).
            "turbo": {
                "thinking_config": no_thinking,
                "realtime_input_config": _vad(types.EndSensitivity.END_SENSITIVITY_HIGH, 150, prefix_ms=20),
            },
        }
    )


_register_profiles()


def resolve_profile(room_metadata: Optional[str], configured: Optional[str]) -> str:
    candidates = []
    if room_metadata:
        try:
            candidates.append(json.loads(room_metadata).get("latency_profile"))
        except (ValueError, AttributeError):
            pass
    candidates += [os.getenv("HELEN_LATENCY_PROFILE"), configured, DEFAULT_PROFILE]
    for name in candidates:
        if name in PROFILES:
            return name
        if name:
            logger.warning(f"Unknown latency profile {name!r}; ignoring")
    return DEFAULT_PROFILE
