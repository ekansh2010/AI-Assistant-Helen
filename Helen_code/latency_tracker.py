"""
Server-side per-turn latency tracking for a LiveKit AgentSession.

Records, for every agent reply:
  - response_ms : user stopped speaking -> agent started speaking (when the model reports
                  user speech boundaries; Gemini's server-side VAD often does not)
  - ttft_ms     : realtime model time-to-first-token, from LiveKit metrics
  - tools       : function tools executed during the turn
and appends them as JSON lines to benchmarks/runs/server_<timestamp>.jsonl.
"""
import json
import logging
import os
import statistics
import time
from typing import Any, Dict, List, Optional

from livekit.agents import AgentSession, MetricsCollectedEvent
from livekit.agents.metrics import RealtimeModelMetrics

logger = logging.getLogger(__name__)

RUNS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "benchmarks", "runs")


def percentile(values: List[float], pct: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def summarize(values: List[float]) -> Dict[str, Any]:
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "mean": round(statistics.mean(values)),
        "p50": round(percentile(values, 50)),
        "p90": round(percentile(values, 90)),
        "min": round(min(values)),
        "max": round(max(values)),
    }


class LatencyTracker:
    def __init__(self, profile: str, room_name: str):
        self.profile = profile
        self.room_name = room_name
        self.turns: List[Dict[str, Any]] = []
        self._user_stopped_at: Optional[float] = None
        self._current: Dict[str, Any] = {}
        os.makedirs(RUNS_DIR, exist_ok=True)
        self.path = os.path.join(RUNS_DIR, f"server_{time.strftime('%Y%m%d_%H%M%S')}_{profile}.jsonl")

    def attach(self, session: AgentSession) -> None:
        if os.getenv("HELEN_LATENCY_TRACE"):
            for name in ("user_state_changed", "agent_state_changed", "user_input_transcribed",
                         "function_tools_executed", "speech_created"):
                session.on(name, lambda ev, n=name: logger.info(
                    f"TRACE {getattr(ev, 'created_at', time.time()):.3f} {n} "
                    f"{getattr(ev, 'old_state', '')}->{getattr(ev, 'new_state', '')} "
                    f"{getattr(ev, 'transcript', '')!r} final={getattr(ev, 'is_final', '')}"))
        session.on("user_state_changed", self._on_user_state)
        session.on("agent_state_changed", self._on_agent_state)
        session.on("metrics_collected", self._on_metrics)
        session.on("function_tools_executed", self._on_tools)

    def _on_user_state(self, ev) -> None:
        if ev.old_state == "speaking" and ev.new_state != "speaking":
            self._user_stopped_at = ev.created_at

    def _on_agent_state(self, ev) -> None:
        if ev.new_state == "speaking":
            if self._user_stopped_at is not None:
                self._current["response_ms"] = round((ev.created_at - self._user_stopped_at) * 1000)
                self._user_stopped_at = None
        elif ev.old_state == "speaking":
            self._finish_turn()

    def _on_metrics(self, ev: MetricsCollectedEvent) -> None:
        m = ev.metrics
        if isinstance(m, RealtimeModelMetrics) and m.ttft is not None and m.ttft >= 0:
            self._current["ttft_ms"] = round(m.ttft * 1000)
            self._current["output_tokens"] = m.output_tokens

    def _on_tools(self, ev) -> None:
        self._current.setdefault("tools", []).extend(fc.name for fc in ev.function_calls)

    def _finish_turn(self) -> None:
        if not self._current:
            return
        turn = {"turn": len(self.turns), "profile": self.profile, "room": self.room_name, "ts": time.time(), **self._current}
        self._current = {}
        self.turns.append(turn)
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(turn) + "\n")
        except OSError as e:
            logger.warning(f"Could not write latency log: {e}")

    def summary(self) -> Dict[str, Any]:
        return {
            "profile": self.profile,
            "turns": len(self.turns),
            "ttft_ms": summarize([t["ttft_ms"] for t in self.turns if "ttft_ms" in t]),
            "response_ms": summarize([t["response_ms"] for t in self.turns if "response_ms" in t]),
        }

    async def aclose(self) -> None:
        self._finish_turn()
        if self.turns:
            logger.info(f"Latency summary: {json.dumps(self.summary())}")
