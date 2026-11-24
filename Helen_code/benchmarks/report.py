"""
Builds benchmarks/RESULTS.md and benchmarks/latency_chart.svg from a voice_bench results file.

Usage:
    python Helen_code/benchmarks/report.py                # latest results/bench_*.json
    python Helen_code/benchmarks/report.py results/bench_20261124_053000.json
"""
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

DESCRIPTIONS = {
    "baseline": "Gemini defaults (what Helen shipped with)",
    "no_thinking": "thinking_budget=0",
    "fast_vad": "end-of-speech sensitivity HIGH, 300 ms silence window",
    "fast": "no_thinking + fast_vad",
    "turbo": "no_thinking + HIGH sensitivity, 150 ms silence window",
    "gated": "speech-gated input + audio_stream_end flush",
    "gated_fast": "gated + no_thinking + fast end-of-speech detection (Helen's default)",
}


def svg_chart(runs, path):
    w, h, left, top, bottom = 640, 300, 110, 30, 40
    bar_h, gap = 14, 18
    vmax = max((r["all"].get("p90", 0) for r in runs), default=1) or 1
    scale = (w - left - 60) / vmax
    rows = []
    y = top
    for r in runs:
        p50, p90 = r["all"].get("p50", 0), r["all"].get("p90", 0)
        rows.append(f'<text x="{left - 8}" y="{y + bar_h}" text-anchor="end" class="l">{r["profile"]}</text>')
        rows.append(f'<rect x="{left}" y="{y}" width="{p50 * scale:.1f}" height="{bar_h}" class="p50"/>')
        rows.append(f'<text x="{left + p50 * scale + 4:.1f}" y="{y + bar_h - 3}" class="v">{p50} ms</text>')
        rows.append(f'<rect x="{left}" y="{y + bar_h + 2}" width="{p90 * scale:.1f}" height="{bar_h // 2}" class="p90"/>')
        rows.append(f'<text x="{left + p90 * scale + 4:.1f}" y="{y + bar_h + 9}" class="s">p90 {p90}</text>')
        y += bar_h * 2 + gap
    h = y + bottom - gap
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" font-family="system-ui, sans-serif">
<style>
  .l {{ font-size: 13px; fill: #333; }} .v {{ font-size: 12px; fill: #111; font-weight: 600; }}
  .s {{ font-size: 10px; fill: #666; }} .p50 {{ fill: #4f7df3; }} .p90 {{ fill: #b9c9f7; }}
  .t {{ font-size: 14px; font-weight: 600; fill: #111; }}
</style>
<rect width="100%" height="100%" fill="white"/>
<text x="{left}" y="18" class="t">Helen response latency (speech end to first audio), lower is better</text>
{chr(10).join(rows)}
<text x="{left}" y="{h - 12}" class="s">Dark bar: median (p50). Light bar: p90. Measured end-to-end by a LiveKit client bot.</text>
</svg>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(svg)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else max(glob.glob(os.path.join(HERE, "results", "bench_*.json")), key=os.path.getmtime)
    data = json.load(open(path, encoding="utf-8"))
    runs = data["runs"]
    base = next((r for r in runs if r["profile"] == "baseline"), None)

    lines = [
        "# Helen voice latency benchmark",
        "",
        f"Run: `{os.path.basename(path)}` ({time.strftime('%Y-%m-%d %H:%M', time.localtime(data['timestamp']))}), "
        f"{len(data['questions'])} spoken questions x {data['rounds']} rounds per profile.",
        "",
        "**Metric:** time from the end of the user's speech to the first audible frame of Helen's reply, "
        "measured by a client bot in a real LiveKit room (includes network, end-of-turn detection, "
        "model time-to-first-audio and tool calls).",
        "",
        "![latency chart](latency_chart.svg)",
        "",
        "| Profile | Settings | n | p50 (ms) | p90 (ms) | mean (ms) | plain-question p50 | tool-question p50 | timeouts | p50 vs baseline |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in runs:
        a, p, t = r["all"], r["plain"], r["tool"]
        delta = ""
        if base and base is not r and a.get("p50") and base["all"].get("p50"):
            delta = f"{(a['p50'] - base['all']['p50']) / base['all']['p50'] * 100:+.0f}%"
        lines.append(
            f"| {r['profile']} | {DESCRIPTIONS.get(r['profile'], '')} | {a.get('n', 0)} | {a.get('p50', '-')} | "
            f"{a.get('p90', '-')} | {a.get('mean', '-')} | {p.get('p50', '-')} | {t.get('p50', '-')} | "
            f"{r['timeouts']} | {delta} |"
        )
    lines += [
        "",
        "Reproduce: start the agent (`python Helen_code/agent.py start`), then run "
        "`python Helen_code/benchmarks/voice_bench.py --profiles baseline gated_fast --rounds 2` "
        "and `python Helen_code/benchmarks/report.py`.",
    ]
    with open(os.path.join(HERE, "RESULTS.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    svg_chart(runs, os.path.join(HERE, "latency_chart.svg"))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
