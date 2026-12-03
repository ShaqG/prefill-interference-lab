# Fresh-server check: long-prompt length effect on Ascend A5

## Question and main finding

Does the prompt-length ordering seen in the [previous A5 experiment](2026-12-01-a5-burst-width-and-length.md) reproduce on a different server? That experiment reported mixed decode-gap P95 of 1.041 s, 1.556–1.598 s and 2.882–2.937 s for roughly 1.25K, 2.45K and 4.85K input-token long requests, but only after the same server had shifted out of an earlier high-stall phase.

On a fresh server (22023), five captures never left the high-stall phase. Mixed first-output P95 was 25.14–25.82 s and mixed decode-gap P95 was 13.36–13.59 s across the same length range. **No prompt-length effect was observed**, which supports the earlier interpretation that the phase shift was a property of server/run state rather than the workload. This is a consistency check, not a causal explanation.

## Setup

| Item | Value |
| --- | --- |
| Host | 22023 (a5-02), eight Ascend 950DT cards, all idle before launch |
| Model | DeepSeek-V4.1 Flash, weights at `/mnt/share/weight/DeepSeek-V4.1-Flash-1017` |
| Container | `yy_pd_release_20261215` |
| Image | `sglang cann9.2.0-950-B061` |
| SGLang version | 0.5.21, git `348531cb23` |
| Parallelism | TP8, attention DP8, EP8 |
| Backend | `dsv4` attention, `ascend_ops` MoE |
| Scheduler | Chunked prefill 4,096 configured; `prefill-decode-interval` 0 |
| Other launch settings | Context 8,192; max running requests 16; memory fraction 0.82; max prefill 8,192; prefill and decode graphs disabled; no speculative decoding |

This image and revision differ from the 2026-12-01 experiment (`23de16b280` plus a local overlay), so absolute values should not be compared across the two documents. The comparison here is the *shape* of the length response within one server start.

One server process served all captures and was stopped afterward. The eight cards were released to idle.

## Workload and metrics

Every capture sent 24 short streaming requests at 400 ms spacing with a 64-token output cap, in a control trial and a mixed trial. The mixed trial added two long requests at 3.6 s, each with an 8-token output cap. Long requests used `--long-repeats` 80, 160 or 320, which produced roughly 1.25K, 2.45K and 4.85K input tokens respectively. Individual prompts differ by a few tokens because the generated messages contain varying request IDs.

The first two capture attempts produced no `run.json`: the full concurrent warmup and the first 320-repeat capture both timed out before the server accepted requests. The next capture succeeded and is reported below but excluded from the length comparison, because its control trial still shows warmup residue (first-output P95 85.09 s and no decode-gap pairs). All later captures skipped single-request warmup, ran control first, and used a 4 s cooldown.

- **First-output P95:** short-request time to first nonempty streamed output, in seconds. Each row has 15 eligible short slots in the burst-aligned first-output window.
- **Decode-gap P95:** longest client-observed inter-fragment pause overlapping the two-second burst window, in seconds. Each clean row has eight paired eligible short slots.

## Results in execution order

| # | Capture | Long repeats | Input tokens per long request | First-output P95, control / mixed (s) | Decode-gap P95, control / mixed (s) | Gap pairs |
| ---: | :--- | ---: | :--- | ---: | ---: | ---: |
| 1 | `len160-195655` (excluded, warmup residue) | 160 | 2,447–2,448 | 85.094 / 25.675 | — | 0 |
| 2 | `len80-200212` | 80 | 1,250–1,254 | 11.479 / 25.818 | 0.502 / 13.471 | 8 |
| 3 | `len80-200345` | 80 | 1,250–1,252 | 11.060 / 25.142 | 0.499 / 13.587 | 8 |
| 4 | `len160-200517` | 160 | 2,448–2,451 | 11.034 / 25.253 | 0.497 / 13.355 | 8 |
| 5 | `len320-200648` | 320 | 4,846–4,848 | 11.575 / 25.315 | 0.512 / 13.470 | 8 |

Every clean row completed **24/24 short requests in each trial** and **2/2 long requests** in the mixed trial. All measurements are client-observed. SSE fragments can contain multiple tokens, so decode gap is not a per-token device timing.

## Interpretation

Rows 2–5 are flat. Quadrupling the long-request input length from about 1.25K to 4.85K tokens changed mixed first-output P95 by 0.67 s (25.14–25.82 s) and mixed decode-gap P95 by 0.23 s (13.36–13.59 s), with no monotonic order. Control trials were equally stable at 11.03–11.58 s and 0.497–0.512 s.

The fresh server stayed in the high-stall regime for the whole sequence. It never entered the low-stall phase in which the 2026-12-01 captures showed 12.06–12.18 s first-output P95 and a length-ordered 1.04 / 1.56–1.60 / 2.89–2.94 s decode gap. That earlier ordering therefore should not be treated as a prompt-length result until it is reproduced with a deliberate phase control. The present data are consistent with server state, compilation or cache warmth being the dominant factor, but do not identify it.

A follow-up run on the same host did reach the low-stall phase, but only after a burst with four simultaneous long requests ([width-phase experiment](2026-12-03-a5-width-phase-reproducibility.md)). The present sequence used at most two long requests per capture and never left the high-stall phase, so the missing width-4 burst is the likely reason this run saw no shift.

Limits: one server start and five captures; length order was not counterbalanced across restarts; the first clean capture still followed failed warmups; and the software revision differs from the earlier experiment. A stronger test is several fresh server starts with the length order alternated per start.

## Reproduction and raw data

Raw captures (`run.json`, `summary.json`) are on host 22023 under `/mnt/share/sjs/prefill-interference-lab/runs/2026-12-03-length-order/`, together with `serve_20261203.sh`, `run_20261203.sh`, `server.log` and `run.log`. No prompts, response text or credentials are stored in the capture JSON.

For a ready endpoint using the same model name and launch settings, one capture is:

```bash
python lab.py capture --base-url http://127.0.0.1:31041/v1 --model dsv4 \
  --out runs/len80 --shorts 24 --interval-ms 400 --longs 2 \
  --burst-at-ms 3600 --long-repeats 80 --max-tokens 64 \
  --long-max-tokens 8 --timeout 180 --cooldown 4 \
  --order control-first --json-only
python lab.py inspect runs/len80/run.json --json runs/len80/summary.json
```

Warm the full concurrent workload on a fresh server before counting a capture, verify the server-reported prompt tokens, and alternate `--long-repeats` order across server restarts rather than within one process.
