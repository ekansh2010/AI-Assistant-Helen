"""
Speech-gated audio input for the Gemini Live realtime model.

Problem (measured with benchmarks/voice_bench.py): the stock LiveKit Gemini plugin streams the
microphone to Gemini continuously, silence included. Gemini's response delay then grows with every
exchange, because the server falls further behind on the incoming stream.

Fix: forward audio only while the user is speaking (with pre-roll so the first syllable is not
clipped, and a short hangover so Gemini still sees the end of the utterance), then send
`audio_stream_end`, which tells the Live API to flush its buffered audio and close the turn
immediately instead of waiting for more input.
"""
import asyncio
import collections
import logging
import time
from typing import Deque, Optional, Set

import numpy as np
from livekit import rtc
from livekit.plugins.google.realtime import realtime_api

logger = logging.getLogger(__name__)


class SpeechGate:
    """
    Energy-based gate with an adaptive noise floor. Pure logic, no I/O (unit-testable).

    The noise floor is the minimum frame energy over the last `floor_window_s` seconds. Speech
    always has short dips between syllables, so the minimum follows the background (fan, hum)
    rather than the voice, and steady noise cannot hold the gate open.
    """

    def __init__(
        self,
        preroll_s: float = 0.3,
        hangover_s: float = 0.5,
        min_threshold: float = 300.0,
        noise_ratio: float = 3.0,
        floor_window_s: float = 3.0,
    ) -> None:
        self.preroll_s = preroll_s
        self.hangover_s = hangover_s
        self.min_threshold = min_threshold
        self.noise_ratio = noise_ratio
        self.floor_window_s = floor_window_s
        self.open = False
        self._last_voice = 0.0
        self._history: Deque[tuple] = collections.deque()  # (time, rms)

    @property
    def noise_floor(self) -> float:
        return min((r for _, r in self._history), default=0.0)

    def threshold(self) -> float:
        return max(self.min_threshold, self.noise_floor * self.noise_ratio)

    def update(self, rms: float, now: float) -> str:
        """Returns "open" (gate just opened), "pass", "close" (gate just closed) or "drop"."""
        self._history.append((now, rms))
        while self._history and now - self._history[0][0] > self.floor_window_s:
            self._history.popleft()

        is_voice = rms >= self.threshold()
        if is_voice:
            self._last_voice = now
            if not self.open:
                self.open = True
                return "open"
            return "pass"
        if self.open:
            if now - self._last_voice <= self.hangover_s:
                return "pass"
            self.open = False
            return "close"
        return "drop"


class GatedRealtimeSession(realtime_api.RealtimeSession):
    def __init__(self, realtime_model: "GatedRealtimeModel") -> None:
        super().__init__(realtime_model)
        self._gate = SpeechGate()
        self._preroll: Deque[rtc.AudioFrame] = collections.deque()
        self._preroll_dur = 0.0
        self._tasks: Set[asyncio.Task] = set()

    def push_audio(self, frame: rtc.AudioFrame) -> None:
        samples = np.frombuffer(frame.data, dtype=np.int16)
        rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2))) if samples.size else 0.0
        action = self._gate.update(rms, time.monotonic())

        if action == "drop":
            self._preroll.append(frame)
            self._preroll_dur += frame.duration
            while self._preroll and self._preroll_dur - self._preroll[0].duration >= self._gate.preroll_s:
                self._preroll_dur -= self._preroll.popleft().duration
            return

        if action == "open":
            while self._preroll:
                super().push_audio(self._preroll.popleft())
            self._preroll_dur = 0.0

        super().push_audio(frame)

        if action == "close":
            self._send_audio_stream_end()

    def _send_audio_stream_end(self) -> None:
        session = self._active_session
        if session is None:
            return

        async def _send() -> None:
            # Let already-queued audio chunks go out first so the flush lands after them.
            await asyncio.sleep(0.02)
            try:
                await session.send_realtime_input(audio_stream_end=True)
            except Exception as e:  # session may be reconnecting
                logger.debug(f"audio_stream_end not sent: {e}")

        task = asyncio.create_task(_send())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


class GatedRealtimeModel(realtime_api.RealtimeModel):
    def session(self) -> GatedRealtimeSession:  # type: ignore[override]
        sess = GatedRealtimeSession(self)
        self._sessions.add(sess)
        return sess
