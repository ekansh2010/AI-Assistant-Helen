# Helen voice latency: investigation and fix

**Result:** median response latency **12.0 s → 3.1 s (-74%)**, p90 **19.8 s → 3.4 s (-83%)**, and missed
replies **5/16 → 0/16**, measured end-to-end on 16 spoken turns per configuration.
Full table and chart: [RESULTS.md](RESULTS.md).

![latency chart](latency_chart.svg)

## How latency is measured

`voice_bench.py` joins a fresh LiveKit room as a fake user and speaks pre-recorded questions
(Windows SAPI TTS, 48 kHz) into it in real time. It measures what a person actually hears:

> **response latency** = end of the user's speech → first audible frame of Helen's reply

That covers network, end-of-turn detection, model generation and tool calls. Each room carries
`{"benchmark": true, "latency_profile": ...}` metadata, so one agent worker can A/B different
configurations, and benchmark conversations are never written to the user's Mem0 memory.

To separate the pipeline stages, `HELEN_LATENCY_TRACE=1` turns on two instruments inside the agent:
`latency_tracker.py` (agent/user state changes, transcripts) and `gemini_input_probe.py` (speech
energy entering the Gemini plugin, send-queue lag, first reply audio from Gemini). All timestamps
use wall-clock time, so client and server timelines can be merged.

## Investigation

1. **Baseline was slow, and got slower every turn.** Within one conversation, latency climbed
   4 s → 7 s → 9 s → 12 s → 16 s → 19 s, and about a third of the questions got no answer within 25 s.

2. **Tuning settings did not help.** Disabling model "thinking", making Gemini's end-of-speech
   detection more aggressive (HIGH sensitivity, 300 ms or 150 ms silence) all still drifted.
   Medians across 5 profiles stayed at 9 to 12 s (`results/bench_20261124_060008.json`).

3. **Ruling out each stage, one at a time:**

   | Suspect | Test | Verdict |
   |---|---|---|
   | Benchmark sends audio too slowly | measured sender pacing | 1.000x real time: ruled out |
   | Benchmark buffers audio | 1 s source queue cut to 40 ms | fixed a ~1 s measurement bias, drift remained |
   | Digital silence / Opus DTX | added -70 dBFS noise floor, DTX off | drift remained |
   | BVC noise cancellation too slow | profile with it disabled | drift remained |
   | Plugin send queue backs up | probe on queue lag | 0 ms backlog, 0.5 ms per send: ruled out |
   | Helen holds Gemini audio before playing | probe on first reply audio vs playout | under 10 ms: ruled out |
   | Gemini's server-side turn detection | local Silero VAD + manual activity signals | drift remained, plus 5 s `generate_reply` timeouts |

4. **Root cause.** Merged timelines showed the audio reaching Gemini in real time, but Gemini's
   *first input transcript* arriving 4.6 s, then 6.9 s, then 10.4 s after the user started
   speaking. The Live session falls further behind on the incoming stream with every exchange.
   The stock plugin streams the microphone continuously, silence included, and the backlog
   grows by roughly the length of each reply, so the session never catches up.

5. **Fix: speech-gated input** (`gated_realtime.py`). Audio is forwarded to Gemini only while
   the user is speaking (300 ms pre-roll so the first syllable isn't clipped, 500 ms hangover),
   then `audio_stream_end` is sent so the Live API flushes and closes the turn immediately.
   Gemini no longer has to process silence, so no backlog can build. Latency became flat
   across the conversation (2.4 to 3.1 s on every turn of a 6-question run).

   The gate's noise floor is the minimum frame energy over a 3 s window. Unit tests
   (`tests/test_speech_gate.py`) caught an early version that a steady fan could hold open
   permanently, which would have silently brought the backlog back.

## Final comparison (`results/bench_20261124_064627.json`)

| Profile | median | p90 | timeouts |
|---|---|---|---|
| baseline (stock plugin) | 12.0 s | 19.8 s | 5 / 16 |
| gated | 3.4 s | 4.5 s | 0 / 16 |
| **gated_fast** (default) | **3.1 s** | **3.4 s** | **0 / 16** |

The baseline figures are, if anything, flattering: its few fast round-2 turns came right after
timeouts and were likely late answers to earlier questions.

## Limitations

- Test speech is synthetic (one TTS voice, clean audio). Real microphones, accents and noisy rooms
  should also be checked; the gate thresholds may need tuning for very quiet speakers.
- 16 turns per profile is a small sample; the effect size (4x) is far larger than run-to-run noise.
- Newer Gemini Live models (`gemini-3.1-flash-live-preview`, `gemini-3.8-live`) could not be tested:
  the API key's quota does not cover them. `gemini-3.1` also does not support a model-initiated
  greeting through the LiveKit plugin.

## Reproduce

```bash
python Helen_code/agent.py start                       # terminal 1
python Helen_code/benchmarks/voice_bench.py --profiles baseline gated_fast --rounds 2
python Helen_code/benchmarks/report.py                 # writes RESULTS.md + latency_chart.svg
python Helen_code/tests/test_speech_gate.py
```
