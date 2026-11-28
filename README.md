# Prefill Interference Lab

[简体中文](README.zh-CN.md) · [Simulated sample data](examples/demo/run.json)

**How long does a short request wait when two long prompts arrive?** A small, dependency-free tool for testing this on a streaming SGLang endpoint. It submits the same short-request schedule twice, adds a long-prompt burst to one trial, and generates aligned per-request timelines and latency summaries.

## Measured example

In one warmed run, both trials sent 24 short requests at the same rate. The mixed trial added two prompts of roughly 4,850 input tokens each. All requests finished. The table summarizes time to first output for the 18 matched short requests per trial scheduled at or after the burst.

| Workload | P50 (median) | P95 |
| --- | ---: | ---: |
| Short requests only | 0.71 s | 3.34 s |
| Short requests + two long prompts | 4.19 s | 6.76 s |

P50 is the median time to first output. About half the measured requests get their first output by that time. P95 is the 95th percentile. In this paired experiment, each group has 18 samples, so nearest-rank P95 is the largest observed value.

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

The output contains request timings, statuses, and any usage counts provided by the server. Prompt bodies, response content, endpoint URLs, and credentials are omitted.

```sh
python lab.py capture --help
python -m unittest -v
```
