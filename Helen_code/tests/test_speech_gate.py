"""Unit tests for the speech gate. Run: python -m pytest Helen_code/tests (or python this_file.py)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gated_realtime import SpeechGate  # noqa: E402

FRAME = 0.01  # 10 ms frames


def run(gate, levels, start=0.0):
    t, events = start, []
    for rms in levels:
        action = gate.update(rms, t)
        if action in ("open", "close"):
            events.append((round(t, 2), action))
        t += FRAME
    return events, t


def test_silence_never_opens():
    events, _ = run(SpeechGate(), [20] * 500)
    assert events == []


def test_opens_on_speech_and_closes_after_hangover():
    gate = SpeechGate(hangover_s=0.5)
    events, _ = run(gate, [20] * 50 + [3000] * 100 + [20] * 100)
    assert events[0] == (0.5, "open")
    # last voice at 1.49 s; closes on the first frame more than 0.5 s later
    assert events[1][1] == "close" and 1.99 <= events[1][0] <= 2.01


def test_short_pause_inside_utterance_keeps_gate_open():
    gate = SpeechGate(hangover_s=0.5)
    events, _ = run(gate, [3000] * 50 + [20] * 30 + [3000] * 50 + [20] * 100)
    assert [e[1] for e in events] == ["open", "close"]


def test_steady_loud_noise_does_not_hold_gate_open():
    gate = SpeechGate(min_threshold=300, noise_ratio=3.0)
    # steady fan noise at RMS 400 is above the 300 minimum, but the floor tracks it
    # (fan switches on at t=1 s after a quiet second)
    events, t = run(gate, [20] * 100 + [400] * 1000)
    # it may open when the fan starts, but must close once the 3 s floor window has learned it
    assert [e[1] for e in events] in ([], ["open", "close"])
    if events:
        assert events[-1][0] <= 1.0 + gate.floor_window_s + gate.hangover_s + 0.05
    assert not gate.open and gate.threshold() >= 1200
    # louder real speech over the fan still opens it
    events, _ = run(gate, [5000] * 20, start=t)
    assert events and events[0][1] == "open"


def syllables(n_frames, loud=4000, quiet=30):
    """Speech-like envelope: 150 ms voiced, 50 ms near-silent gap between syllables."""
    return [(loud if (i % 20) < 15 else quiet) for i in range(n_frames)]


def test_continuous_speech_keeps_gate_open_and_floor_low():
    gate = SpeechGate(hangover_s=0.5)
    run(gate, [20] * 100)
    events, _ = run(gate, syllables(1000), start=1.0)  # 10 s of talking
    assert [e[1] for e in events] == ["open"]
    assert gate.noise_floor <= 30


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
