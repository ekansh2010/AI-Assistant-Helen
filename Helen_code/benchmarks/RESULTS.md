# Helen voice latency benchmark

Run: `bench_20261124_064627.json` (2026-11-24 06:46), 8 spoken questions x 2 rounds per profile.

**Metric:** time from the end of the user's speech to the first audible frame of Helen's reply, measured by a client bot in a real LiveKit room (includes network, end-of-turn detection, model time-to-first-audio and tool calls).

![latency chart](latency_chart.svg)

| Profile | Settings | n | p50 (ms) | p90 (ms) | mean (ms) | plain-question p50 | tool-question p50 | timeouts | p50 vs baseline |
|---|---|---|---|---|---|---|---|---|---|
| baseline | Gemini defaults (what Helen shipped with) | 11 | 11998 | 19826 | 12165 | 8712 | 18456 | 5 |  |
| gated | speech-gated input + audio_stream_end flush | 16 | 3420 | 4502 | 3631 | 3000 | 4243 | 0 | -71% |
| gated_fast | gated + no_thinking + fast end-of-speech detection (Helen's default) | 16 | 3138 | 3430 | 3002 | 2820 | 3212 | 0 | -74% |

Reproduce: start the agent (`python Helen_code/agent.py start`), then run `python Helen_code/benchmarks/voice_bench.py --profiles baseline gated_fast --rounds 2` and `python Helen_code/benchmarks/report.py`.
