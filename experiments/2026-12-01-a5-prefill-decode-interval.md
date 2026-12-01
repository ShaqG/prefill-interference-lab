# Chunked prefill and decode scheduling on Ascend A5

These runs extend the [chunk-2048 experiment](2026-12-01-a5-chunk2048.md) with `--prefill-decode-interval 0` and `8`.

## Question and result

Does increasing the decode scheduling interval reduce the pause experienced by short streaming requests when long prefills arrive? In this small sample, it did not: the mixed decode-gap P95 stayed near 13 seconds. A follow-up on host A repeated a complete concurrent burst before measurement and reproduced the result. The first burst on each fresh server was much slower than later bursts, so a single representative long and short warmup is insufficient for steady-state measurements.

The interval is a scheduler setting. This experiment measures its effect on the entire workload; it does not imply that each short request gets eight uninterrupted decode steps.

## Setup

| Item | Value |
| --- | --- |
| Hardware | Eight Ascend 950DT cards per host |
| Model | DeepSeek-V4.1 Flash |
| SGLang reference revision | `23de16b280` |
| Parallelism | TP8, attention DP8, EP8 |
| Attention / MoE backend | `dsv4` / `ascend_ops` |
| Context length | 8,192 |
| Graphs / speculative decoding | Disabled / disabled |
| Host A | Local debug overlay enabled |
| Host B | Reference checkout, no local overlay |
| Configured chunk 4,096 / 2,048 | Effective 512 / 256 tokens per DP rank |

Compare interval settings on the same host. Treat cross-host runs as corroboration only.

## Workload and metrics

Each capture warmed one representative long request and one short request. Each trial then sent 24 short requests, spaced 400 ms apart, with an output cap of 64 tokens. The mixed trial added two roughly 4.85K-token requests at 3.6 seconds, capped at 8 output tokens each. Each new configuration was captured in both trial orders.

- **First-output P95:** 95th percentile of short-request time to first streamed output, in seconds.
- **Decode-gap P95:** 95th percentile of the longest inter-token pause during the burst window, in seconds. Only paired short requests with usable output contribute.
- **Gap pairs:** Number of eligible paired short requests. `—` means no eligible pairs; it is not a zero-second gap.

## Measurements

All latency values are in seconds. The earlier chunk-2048, interval-0 row comes from a separate run and is included for context.

| Host | Chunk | Interval | First trial | First-output P95, C / M | Decode-gap P95, C / M | Gap pairs |
| :--- | ---: | ---: | :--- | ---: | ---: | ---: |
| A | 2,048 | 0 | Mixed (earlier run) | 10.586 / 24.309 | 0.486 / 13.366 | 8 |
| A | 2,048 | 8 | Mixed | 13.270 / 119.108 | — | 0 |
| A | 2,048 | 8 | Control | 12.976 / 48.370 | 0.506 / 13.184 | 6 |
| A | 4,096 | 0 | Mixed | 11.072 / 99.020 | — | 0 |
| A | 4,096 | 0 | Control | 11.065 / 24.625 | 0.497 / 13.394 | 8 |
| A | 4,096 | 8 | Mixed | 13.036 / 106.710 | — | 0 |
| A | 4,096 | 8 | Control | 13.441 / 32.616 | 0.530 / 13.424 | 6 |
| B | 4,096 | 8 | Mixed | 13.724 / 108.465 | — | 0 |
| B | 4,096 | 8 | Control | 12.830 / 32.167 | 0.503 / 13.326 | 6 |
| B | 2,048 | 8 | Mixed | 13.206 / 122.743 | — | 0 |
| B | 2,048 | 8 | Control | 13.129 / 48.780 | 0.523 / 13.476 | 6 |

## Interpretation and limits

- All ten new captures completed 24/24 short requests in each trial and 2/2 long requests in the mixed trial.
- On host A with chunk 4,096 and control first, raising the interval from 0 to 8 yielded essentially the same mixed decode-gap P95 in these captures (13.394 s and 13.424 s). Mixed first-output P95 increased from 24.625 s to 32.616 s. These metrics use different sample pools. Gap coverage fell from eight pairs to six.
- With interval 8 and control first, the smaller chunk increased mixed first-output P95 on both hosts (32.616 s to 48.370 s on A and 32.167 s to 48.780 s on B). Mixed decode-gap P95 stayed around 13 s. This is one capture per setting and order on each host.
- On each fresh server, the mixed-first capture had a mixed first-output P95 of 99–123 s and zero paired decode-gap samples despite the single-request warmups. The control-first captures ran second on those same servers, so trial order and first-burst effects are confounded. Verify this tail with a concurrent burst warmup and counterbalanced capture order before making a steady-state claim.
- Host B's first detached launch never became ready. Retrying with the attached Docker execution captured startup status and succeeded. The failed launch produced no benchmark data, and the logs did not establish the cause.

### Follow-up: repeat after a full concurrent burst

On host A, each fresh server first ran the same mixed-first capture as a full concurrent warmup. The next mixed-first capture on the same server skipped the single-request warmup and repeated the workload. All four captures completed 24/24 short requests in both arms and 2/2 long requests in the mixed arm. The settings matched the table above except for the interval. Raw `run.json` and `summary.json` files are on host A at `/mnt/share/sjs/prefill-interference-lab/runs/2026-12-01-feature-matrix/{warm-burst,post-burst}-4096-i{0,8}/`.

| Interval | Capture | First-output P95, C / M (s) | Decode-gap P95, M (s) | Gap pairs |
| ---: | :--- | ---: | ---: | ---: |
| 0 | First concurrent burst | 11.446 / 98.855 | — | 0 |
| 0 | After concurrent burst | 10.588 / 24.699 | 13.492 | 8 |
| 8 | First concurrent burst | 13.351 / 108.006 | — | 0 |
| 8 | After concurrent burst | 13.557 / 33.272 | 13.785 | 6 |

The repeated burst reduced mixed first-output P95 by about 74 s at interval 0 and 75 s at interval 8. In the post-burst samples, interval 8 still had higher mixed first-output P95 and essentially the same mixed decode-gap P95, with fewer eligible gap pairs. This is a replication of the observed pattern, not proof of a general scheduler regression.

These are individual captures, not repeated independent trials. Host A has a local debug overlay. The first-burst effect makes cross-order comparisons uncertain, and interval 0 always ran before interval 8 in this follow-up. Next experiments should vary configuration order across server starts, repeat each post-burst capture, and investigate startup compilation and cache behavior before attributing the first burst to one cause.

## Reproducing the workload

Run the following after the served model is ready. Use a different output directory on each run and repeat with `--order control-first`.

```bash
python lab.py capture --base-url http://127.0.0.1:31041/v1 --model dsv4 \
  --out runs/chunk4096-i8-mixed-first --shorts 24 --interval-ms 400 \
  --longs 2 --burst-at-ms 3600 --long-repeats 320 --max-tokens 64 \
  --long-max-tokens 8 --timeout 140 --cooldown 4 --warmup-workload \
  --order mixed-first --json-only
python lab.py inspect runs/chunk4096-i8-mixed-first/run.json
```

