# Chunked prefill and decode scheduling on Ascend A5

These runs extend the [chunk-2048 experiment](2026-12-01-a5-chunk2048.md) with `--prefill-decode-interval 0` and `8`. The interval gives active decode batches more opportunities between prefill batches. It is a scheduler setting, so the experiment measures its effect on the end-to-end workload rather than assuming each short request sees eight uninterrupted steps.

Both machines used eight Ascend 950DT cards, DeepSeek-V4.1 Flash, TP8, attention DP8, EP8, `ascend_ops`, context length 8,192 and SGLang reference revision `23de16b280`. Speculative decoding and both graphs were disabled. Host A retained its local debug overlay. Host B used the reference checkout without that overlay. Compare interval settings on the same host. Treat cross-host runs as corroboration only. Configured chunks of 4,096 and 2,048 resolved to 512 and 256 tokens per DP rank respectively.

Each capture warmed a representative long request and a short request. Each trial then sent 24 short requests at 400 ms intervals with a 64-token output cap. The mixed trial inserted two roughly 4.85K-token requests at 3.6 seconds, each capped at 8 output tokens. Each configuration ran both trial orders. Latencies below are in seconds. Gap coverage counts paired short requests with usable streaming output in the two-second interval after burst submission.

| Host | Chunk | Interval | First trial | First-output P95 control / mixed | Decode-gap P95 control / mixed | Gap pairs |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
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

## Observations

- All ten new captures completed 24/24 short requests in each trial and 2/2 long requests in the mixed trial.
- On host A with chunk 4,096 and control first, raising the interval from 0 to 8 yielded essentially the same mixed decode-gap P95 in these captures (13.394 s and 13.424 s). Mixed first-output P95 increased from 24.625 s to 32.616 s. These metrics use different sample pools. Gap coverage fell from eight pairs to six.
- With interval 8 and control first, the smaller chunk increased mixed first-output P95 on both hosts (32.616 s to 48.370 s on A and 32.167 s to 48.780 s on B). Mixed decode-gap P95 stayed around 13 s. This is one capture per setting and order on each host.
- On each fresh server, the mixed-first capture had a mixed first-output P95 of 99–123 s and zero paired decode-gap samples despite the single-request warmups. The control-first captures ran second on those same servers, so trial order and first-burst effects are confounded. Verify this tail with a concurrent burst warmup and counterbalanced capture order before making a steady-state claim.
- Host B's first detached launch never became ready. Retrying with the attached Docker execution captured startup status and succeeded. The failed launch produced no benchmark data, and the logs did not establish the cause.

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
