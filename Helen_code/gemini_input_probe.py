"""
Diagnostic probe: measures how long microphone audio waits in the Gemini plugin's outbound
queue before it is actually sent over the websocket (enabled with HELEN_LATENCY_TRACE=1).
"""
import collections
import logging
import time

from google.genai.live import AsyncSession
from livekit.plugins.google.realtime import realtime_api

logger = logging.getLogger("gemini_input_probe")

_enqueued = collections.deque()
_stats = {"sent": 0, "max_lag": 0.0, "send_time": 0.0}


def install() -> None:
    if getattr(AsyncSession, "_helen_probe", False):
        return
    AsyncSession._helen_probe = True
    orig_send = AsyncSession.send_realtime_input
    orig_push = realtime_api.RealtimeSession.push_audio
    state = {"speaking": False, "last_voice": 0.0}

    def push_audio(self, frame):
        import numpy as np

        samples = np.frombuffer(frame.data, dtype=np.int16)
        rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2))) if samples.size else 0.0
        now = time.time()
        if rms > 500:
            if not state["speaking"]:
                logger.info(f"PROBE input speech onset wall={now:.3f}")
                state["speaking"] = True
            state["last_voice"] = now
        elif state["speaking"] and now - state["last_voice"] > 0.4:
            state["speaking"] = False
            logger.info(f"PROBE input speech end wall={state['last_voice']:.3f}")
        return orig_push(self, frame)

    realtime_api.RealtimeSession.push_audio = push_audio

    orig_handle = realtime_api.RealtimeSession._handle_server_content
    resp = {"in_turn": False}

    def handle_server_content(self, sc):
        now = time.time()
        has_audio = bool(sc.model_turn and any(p.inline_data for p in (sc.model_turn.parts or [])))
        if has_audio and not resp["in_turn"]:
            resp["in_turn"] = True
            logger.info(f"PROBE gemini first audio wall={now:.3f}")
        if sc.input_transcription and sc.input_transcription.text:
            logger.info(f"PROBE gemini input_transcript wall={now:.3f} {sc.input_transcription.text!r}")
        if sc.turn_complete or sc.interrupted:
            resp["in_turn"] = False
            logger.info(f"PROBE gemini turn_complete={bool(sc.turn_complete)} interrupted={bool(sc.interrupted)} wall={now:.3f}")
        return orig_handle(self, sc)

    realtime_api.RealtimeSession._handle_server_content = handle_server_content

    def _send_client_event_wrapper(orig):
        def wrapper(self, event):
            if getattr(event, "audio", None) is not None:
                _enqueued.append(time.perf_counter())
            return orig(self, event)
        return wrapper

    async def send_realtime_input(self, **kwargs):
        if kwargs.get("audio") is not None and _enqueued:
            lag = time.perf_counter() - _enqueued.popleft()
            _stats["max_lag"] = max(_stats["max_lag"], lag)
            t = time.perf_counter()
            result = await orig_send(self, **kwargs)
            _stats["send_time"] += time.perf_counter() - t
            _stats["sent"] += 1
            if _stats["sent"] % 100 == 0:  # every 5 s of audio
                logger.info(
                    f"PROBE audio chunks sent={_stats['sent']} queue_lag={lag * 1000:.0f}ms "
                    f"backlog={len(_enqueued)} max_lag={_stats['max_lag'] * 1000:.0f}ms "
                    f"avg_send={_stats['send_time'] / 100 * 1000:.1f}ms"
                )
                _stats["send_time"] = 0.0
            return result
        return await orig_send(self, **kwargs)

    realtime_api.RealtimeSession._send_client_event = _send_client_event_wrapper(
        realtime_api.RealtimeSession._send_client_event
    )
    AsyncSession.send_realtime_input = send_realtime_input
    logger.info("Gemini input probe installed")
