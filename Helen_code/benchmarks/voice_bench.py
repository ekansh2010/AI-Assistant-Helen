"""
End-to-end voice latency benchmark for Helen.

Joins a fresh LiveKit room as a fake user, speaks pre-recorded questions into it, and measures
what a real user experiences:

    response latency = (end of our speech) -> (first audible frame of Helen's reply)

This includes network, Gemini's end-of-turn detection, model time-to-first-audio and any tool
calls - i.e. the full "dead air" a user hears. The room carries {"benchmark": true,
"latency_profile": <name>} metadata so the agent uses that profile and skips memory writes.

Usage (agent worker must be running: python Helen_code/agent.py start):
    python Helen_code/benchmarks/voice_bench.py --profiles baseline fast --rounds 2
"""
import argparse
import asyncio
import json
import os
import statistics
import sys
import time
import uuid
import wave
from typing import Dict, List, Optional

import numpy as np
from livekit import api, rtc

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
AUDIO_DIR = os.path.join(HERE, "audio")
RESULTS_DIR = os.path.join(HERE, "results")

SAMPLE_RATE = 48000
FRAME_MS = 10
SAMPLES_PER_FRAME = SAMPLE_RATE * FRAME_MS // 1000

VOICE_RMS_THRESHOLD = 500        # int16 RMS above which a frame counts as speech
REPLY_END_SILENCE_S = 1.5        # agent reply considered finished after this much silence
REPLY_TIMEOUT_S = 25             # give up waiting for a reply after this long
GREETING_TIMEOUT_S = 15


def load_config() -> Dict[str, str]:
    with open(os.path.join(ROOT, "user_config.json"), encoding="utf-8") as f:
        keys = json.load(f)["api_keys"]
    return {"url": keys["livekit_url"], "key": keys["livekit_key"], "secret": keys["livekit_secret"]}


def load_wav(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        assert w.getframerate() == SAMPLE_RATE and w.getnchannels() == 1 and w.getsampwidth() == 2, path
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def pct(values: List[float], p: float) -> float:
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def stats(values: List[float]) -> Dict[str, float]:
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "mean": round(statistics.mean(values)),
        "p50": round(pct(values, 50)),
        "p90": round(pct(values, 90)),
        "min": round(min(values)),
        "max": round(max(values)),
    }


class AgentAudioMonitor:
    """Tracks when the agent's audio is audible."""

    def __init__(self) -> None:
        self.last_voice_at: float = 0.0
        self.voice_onsets: List[float] = []
        self._speaking = False
        self.track_ready = asyncio.Event()

    async def consume(self, track: rtc.Track) -> None:
        self.track_ready.set()
        stream = rtc.AudioStream(track, sample_rate=SAMPLE_RATE, num_channels=1)
        async for ev in stream:
            samples = np.frombuffer(ev.frame.data, dtype=np.int16)
            rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2))) if samples.size else 0.0
            now = time.perf_counter()
            if rms >= VOICE_RMS_THRESHOLD:
                if not self._speaking:
                    self.voice_onsets.append(now)
                    self._speaking = True
                self.last_voice_at = now
            elif self._speaking and now - self.last_voice_at > 0.3:
                self._speaking = False

    def first_onset_after(self, t: float) -> Optional[float]:
        for onset in self.voice_onsets:
            if onset >= t:
                return onset
        return None

    async def wait_until_quiet(self, silence_s: float, timeout_s: float) -> None:
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            if self.last_voice_at and time.perf_counter() - self.last_voice_at >= silence_s:
                return
            await asyncio.sleep(0.05)


class Mic:
    """Publishes a continuous 48 kHz mono stream: queued speech, otherwise silence."""

    def __init__(self) -> None:
        # Small queue so capture_frame() blocks like a real mic; a 1 s default queue would make
        # "speech ended" fire up to 1 s before the audio actually left the client.
        self.source = rtc.AudioSource(SAMPLE_RATE, 1, queue_size_ms=40)
        self._queue: List[np.ndarray] = []
        self._speech_done: Optional[asyncio.Future] = None
        self._task: Optional[asyncio.Task] = None

    def realtime_ratio(self) -> float:
        """Audio seconds sent per wall-clock second (1.0 = perfect real-time pacing)."""
        elapsed = time.perf_counter() - self.started_at
        return self.frames_sent * FRAME_MS / 1000 / elapsed if elapsed > 0 else 0.0

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def say(self, samples: np.ndarray) -> float:
        """Plays samples in real time; returns perf_counter() when the last speech frame was sent."""
        pad = (-len(samples)) % SAMPLES_PER_FRAME
        samples = np.concatenate([samples, np.zeros(pad, dtype=np.int16)])
        self._queue = [samples[i:i + SAMPLES_PER_FRAME] for i in range(0, len(samples), SAMPLES_PER_FRAME)]
        self._speech_done = asyncio.get_running_loop().create_future()
        return await self._speech_done

    async def _run(self) -> None:
        # Real microphones never emit exact digital zeros; a faint noise floor (about -70 dBFS)
        # keeps the stream realistic for codecs and voice-activity detectors.
        rng = np.random.default_rng(0)
        noise_floor = os.getenv("BENCH_DIGITAL_SILENCE") is None
        self.frames_sent, self.started_at = 0, time.perf_counter()
        while True:
            if self._queue:
                chunk = self._queue.pop(0)
            elif noise_floor:
                chunk = rng.integers(-8, 9, SAMPLES_PER_FRAME, dtype=np.int16)
            else:
                chunk = np.zeros(SAMPLES_PER_FRAME, dtype=np.int16)
            frame = rtc.AudioFrame(chunk.tobytes(), SAMPLE_RATE, 1, SAMPLES_PER_FRAME)
            await self.source.capture_frame(frame)  # paces itself to real time
            self.frames_sent += 1
            if not self._queue and self._speech_done and not self._speech_done.done():
                self._speech_done.set_result(time.perf_counter())

    async def aclose(self) -> None:
        if self._task:
            self._task.cancel()
        await self.source.aclose()


async def run_profile(cfg: Dict[str, str], profile: str, questions: List[str], rounds: int) -> Dict:
    room_name = f"bench_{profile}_{uuid.uuid4().hex[:6]}"
    metadata = json.dumps({"benchmark": True, "latency_profile": profile})

    lkapi = api.LiveKitAPI(url=cfg["url"], api_key=cfg["key"], api_secret=cfg["secret"])
    await lkapi.room.create_room(api.CreateRoomRequest(name=room_name, metadata=metadata, empty_timeout=30))

    token = (
        api.AccessToken(cfg["key"], cfg["secret"])
        .with_identity(f"bench_user_{uuid.uuid4().hex[:4]}")
        .with_name("Benchmark")
        .with_grants(api.VideoGrants(room_join=True, room=room_name))
        .to_jwt()
    )

    room = rtc.Room()
    monitor = AgentAudioMonitor()
    mic = Mic()
    consumers: List[asyncio.Task] = []

    @room.on("track_subscribed")
    def _on_track(track: rtc.Track, pub, participant: rtc.RemoteParticipant) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            consumers.append(asyncio.create_task(monitor.consume(track)))

    results: List[Dict] = []
    try:
        await room.connect(cfg["url"], token)
        track = rtc.LocalAudioTrack.create_audio_track("mic", mic.source)
        await room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE, dtx=False)
        )
        mic.start()

        print(f"[{profile}] room={room_name} waiting for agent greeting...", flush=True)
        await asyncio.wait_for(monitor.track_ready.wait(), GREETING_TIMEOUT_S)
        t0 = time.perf_counter()
        while not monitor.voice_onsets and time.perf_counter() - t0 < GREETING_TIMEOUT_S:
            await asyncio.sleep(0.1)
        if monitor.voice_onsets:
            await monitor.wait_until_quiet(REPLY_END_SILENCE_S, 30)
        else:
            print(f"[{profile}] no greeting (model may not support it); continuing", flush=True)
        await asyncio.sleep(0.5)

        for r in range(rounds):
            for q in questions:
                audio = load_wav(os.path.join(AUDIO_DIR, q + ".wav"))
                speech_end = await mic.say(audio)
                deadline = speech_end + REPLY_TIMEOUT_S
                onset = None
                while time.perf_counter() < deadline:
                    onset = monitor.first_onset_after(speech_end)
                    if onset:
                        break
                    await asyncio.sleep(0.02)
                latency_ms = round((onset - speech_end) * 1000) if onset else None
                wall = time.time() - time.perf_counter()  # perf_counter -> wall clock offset
                results.append({"profile": profile, "round": r, "question": q, "latency_ms": latency_ms,
                                "speech_end_wall": round(speech_end + wall, 3),
                                "onset_wall": round(onset + wall, 3) if onset else None})
                print(f"[{profile}] r{r} {q:<12} -> {latency_ms if latency_ms is not None else 'TIMEOUT'} ms "
                      f"(mic pacing {mic.realtime_ratio():.3f}x)", flush=True)
                await monitor.wait_until_quiet(REPLY_END_SILENCE_S, 40)
                await asyncio.sleep(0.5)
    finally:
        await mic.aclose()
        await room.disconnect()
        for t in consumers:
            t.cancel()
        try:
            await lkapi.room.delete_room(api.DeleteRoomRequest(room=room_name))
        except Exception:
            pass
        await lkapi.aclose()

    ok = [x["latency_ms"] for x in results if x["latency_ms"] is not None]
    plain = [x["latency_ms"] for x in results if x["latency_ms"] is not None and x["question"].startswith("q")]
    tool = [x["latency_ms"] for x in results if x["latency_ms"] is not None and x["question"].startswith("t")]
    return {
        "profile": profile,
        "all": stats(ok),
        "plain": stats(plain),
        "tool": stats(tool),
        "timeouts": sum(1 for x in results if x["latency_ms"] is None),
        "samples": results,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profiles", nargs="+", default=["baseline", "fast"])
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--questions", nargs="*", help="WAV names without extension (default: all)")
    args = parser.parse_args()

    questions = args.questions or sorted(f[:-4] for f in os.listdir(AUDIO_DIR) if f.endswith(".wav"))
    cfg = load_config()

    summaries = []
    for profile in args.profiles:
        summaries.append(await run_profile(cfg, profile, questions, args.rounds))

    os.makedirs(RESULTS_DIR, exist_ok=True)
    out = os.path.join(RESULTS_DIR, f"bench_{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"timestamp": time.time(), "questions": questions, "rounds": args.rounds, "runs": summaries}, f, indent=2)

    print("\nprofile       |  n | p50 ms | p90 ms | mean | plain p50 | tool p50 | timeouts")
    for s in summaries:
        a, p, t = s["all"], s["plain"], s["tool"]
        print(
            f"{s['profile']:<13} | {a.get('n', 0):>2} | {a.get('p50', '-'):>6} | {a.get('p90', '-'):>6} | "
            f"{a.get('mean', '-'):>4} | {p.get('p50', '-'):>9} | {t.get('p50', '-'):>8} | {s['timeouts']}"
        )
    print(f"\nSaved {out}")


if __name__ == "__main__":
    if sys.platform == "win32" and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
