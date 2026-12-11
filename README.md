# Prefill Interference Lab

[简体中文](README.zh-CN.md) · [Simulated sample data](examples/demo/run.json)

**Live A5 experiments:** [results and follow-up protocol](experiments/README.md).

**How long does a short request wait when two long prompts arrive?** A small, dependency-free tool for testing this on a streaming SGLang endpoint. It submits the same short-request schedule twice, adds a long-prompt burst to one trial, and generates aligned per-request timelines and latency summaries.

## Measured example

In one warmed run on a 16-die Ascend A3 node (SGLang 0.5.24, DeepSeek-V4.1-Flash, 256 max running requests, speculative decoding on), both trials sent 24 short requests at the same rate. The mixed trial added two prompts of roughly 4,850 input tokens each. All requests finished. The table summarizes time to first output for the 18 matched short requests per trial scheduled at or after the burst.

| Workload | P50 (median) | P95 |
| --- | ---: | ---: |
| Short requests only | 0.90 s | 1.70 s |
| Short requests + two long prompts | 1.06 s | 7.35 s |

P50 is the median time to first output. About half the measured requests get their first output by that time. P95 is the 95th percentile. In this paired experiment, each group has 18 samples, so nearest-rank P95 is the largest observed value. Most short requests were unaffected; the two that move P95 to 7.35 s were sent just before the long prompts finished prefilling and waited behind them, which is also why the median hardly changes. The full width and length series is in [the A3 experiment](experiments/2026-12-08-a3-16die-burst-width.md).

## Open a report

Clone or download the repository and use Python 3.10 or newer. Generate a fresh simulated example or rebuild a report from a JSON capture.

```sh
python lab.py demo
python lab.py render examples/demo/run.json --out runs/example.html
```

Open `runs/demo/report.html` or `runs/example.html` in a browser. The reports are self-contained. The dashed line marks the burst, the colored spans show waiting and streaming, and the white tick marks the first nonempty answer text. Time to first output counts nonempty reasoning or answer fragments. It skips role-only, empty, and usage events.

## Capture your own run

Point the tool at a running SGLang service. Set `--model` to its served model name from `/v1/models`. Set `PREFILL_LAB_API_KEY` in your environment if the endpoint requires authentication.

```sh
python lab.py capture --base-url http://127.0.0.1:30000/v1 --model YOUR_SERVED_MODEL
```

Run a representative short and long warmup on the server before measuring steady-state behavior. Repeat with `--order mixed-first` to check for trial order effects. `--long-repeats` controls how many times the synthetic input line is repeated. The actual prompt token count comes from the server when it returns usage. Use `--no-usage` for endpoints that reject `stream_options`.

The summary compares matched short requests scheduled at or after the burst. It includes only completed streams in P50 and P95 and reports completion counts separately. Client latency includes network time, queueing, prefill, and response delivery. P95 uses the nearest rank and is sensitive to sample size.

## Check for decode stalls

Try the terminal output offline with `python lab.py demo --json-only` and `python lab.py inspect runs/demo/run.json`.

Let short requests keep streaming when the long prompts arrive. Give the short requests enough output tokens and cap the burst requests' output. For example:

```sh
python lab.py capture --base-url http://127.0.0.1:30000/v1 --model YOUR_SERVED_MODEL \
  --max-tokens 64 --long-max-tokens 1 --long-repeats 320 --warmup-workload \
  --label baseline --json-only --out runs/baseline
python lab.py inspect runs/baseline/run.json --json runs/baseline-summary.json
```

`inspect` reports first-output latency and streaming gaps on the terminal. It matches short requests by scheduled send slot. The decode sample contains only slots with visible answer fragments on both sides of the burst in both trials. For each such request it measures the longest gap between answer fragments that overlaps the first 2 seconds after the first long request was sent. Use `--window-ms` to change the window. These are client-observed streaming gaps. An SSE fragment can contain multiple tokens or part of a token.

Change one server setting, such as `--chunked-prefill-size`, then capture the same workload in `runs/candidate`. Select budgets that make sense for your server:

```sh
python lab.py compare runs/baseline/run.json runs/candidate/run.json \
  --max-extra-ttfo-ms 100 --max-extra-stall-ms 150 --min-pairs 3 --json runs/compare.json
```

For each metric, the comparison uses slots present in both captures and computes the P95 of the per-slot mixed-minus-control penalties. `Change` is how much that P95 increased under the candidate. A budget violation exits with status 1. Incomplete captures or too few matched samples for a requested gate exit with status 2. Use repeated trials with alternating order for hardware comparisons. Old captures can still be inspected for first-output latency.

Captures store the timestamps of nonempty answer fragments, request statuses, and any usage counts provided by the server. Prompt bodies, response content, endpoint URLs, and credentials are omitted.

```sh
python lab.py capture --help
python -m unittest -v
```
