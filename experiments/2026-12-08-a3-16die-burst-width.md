# Short-request interference on a 16-die Ascend A3 (2026-12-08)

## Setup

| Item | Value |
| --- | --- |
| Host | 217, one A3 node, 16 Ascend 910 dies exposed as 16 logical devices |
| Container | `sjs_sgl` on the host (`lmsysorg/sglang:cann9.2.0-a3-B050`) |
| SGLang | 0.5.24.dev1930+gf6726b4ca, branch `exp/dsv41-sync-3pr` at `042e788960` |
| Model | DeepSeek-V4.1-Flash-1017-w4a8, weights at `/home/weights`, served name `dsv4` |
| Parallelism | TP16, attention DP16, DP LM head |
| Backend | `dsv4` attention, `ascend_ops` MoE all-to-all (`fused_op` for both prefill and decode) |
| Speculative decoding | DSPARK, draft block size 5, 6 draft tokens, draft weights `modelslim` quantized |
| Scheduler | Chunked prefill 4,096, `prefill-decode-interval` 25, max prefill 131,072 |
| Capacity | `max-running-requests` 256, `max-total-tokens` 159,744, context 139,264, memory fraction 0.87 |
| Graph | Decode CUDA graph batch sizes 1, 2, 4, 6, 8, 10, 12, 14, 16 |

One long-lived server process served every capture. It had been up for about an
hour before the first capture, was already answering requests, and was not
restarted during the series. This configuration differs from the A5 experiments
in [width and length](2026-12-01-a5-burst-width-and-length.md) in three ways
that matter here: 16 dies instead of 8, 256 max running requests instead of 16,
and DSPARK speculative decoding enabled. Absolute values should not be compared
across the A3 and A5 documents.

## Protocol

Same client as the earlier experiments (`python lab.py capture`): 24 short
streaming requests every 400 ms with a 64-token output cap, a long-prompt burst
at 3,600 ms with an 8-token output cap, `control-first` ordering, 4 s cooldown
and a 180 s timeout. The first capture used `--warmup-workload` (one long and
one short request); every later capture used `--skip-warmup` against the same
warm server.

- **Width series:** 1, 2, 4 and 8 long requests, each `--long-repeats 320`.
  Two width-2 captures repeated the burst at the tool's default 2,400 ms so the
  README example protocol is covered as well.
- **Length series:** 2 long requests with `--long-repeats` 80, 160 and 320. The
  server reported 1,248, 2,449 and 4,851 prompt tokens respectively.
- **Order:** `control-first` for all but `w2e` and `r2400b`, which used
  `mixed-first` to separate order drift from burst effects.

The first-output window holds 15 matched short slots at or after the 3.6 s burst
(18 for the 2.4 s burst). Every capture completed 24/24 short requests in both
trials and all scheduled long requests.

## Results

Short-request latency is measured from the scheduled send time to the first
nonempty streamed fragment. `ctl` is the trial without the burst, `mix` the
trial with it.

| capture | long requests | long repeats | short P50 ctl/mix (s) | short P95 ctl/mix (s) | paired delta P95 (s) | gap P95 ctl/mix (ms) | first long output (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `a` (warmup) | 2 | 320 | 1.02 / 0.97 | 1.78 / 1.70 | 0.08 | 58 / 58 | 15.8 |
| `w1` | 1 | 320 | 1.00 / 1.02 | 1.71 / 1.66 | 0.41 | 60 / 58 | 15.7 |
| `w2b` | 2 | 320 | 0.95 / 0.88 | 1.75 / 1.64 | 0.36 | 58 / 58 | 14.8 |
| `w4` | 4 | 320 | 0.76 / 1.10 | 1.53 / 6.59 | 5.90 | 60 / 58 | 14.9 |
| `w8` | 8 | 320 | 0.98 / 1.43 | 1.77 / 6.28 | 5.81 | 57 / 58 | 13.0 |
| `w2c` | 2 | 320 | 0.92 / 1.01 | 1.72 / 1.73 | 1.28 | 58 / 57 | 15.7 |
| `len80` | 2 | 80 | 1.06 / 0.91 | 1.81 / 1.68 | -0.03 | 58 / 78 | 10.6 |
| `len160` | 2 | 160 | 0.85 / 0.86 | 1.56 / 1.63 | 0.46 | 57 / 57 | 12.5 |
| `len320b` | 2 | 320 | 0.94 / 0.85 | 1.63 / 1.64 | 0.28 | 57 / 58 | 15.0 |
| `w2d` | 2 | 320 | 0.94 / 0.96 | 1.68 / 1.66 | 1.32 | 71 / 58 | 15.7 |
| `w2e` (`mixed-first`) | 2 | 320 | 0.98 / 0.99 | 1.62 / 1.64 | 0.02 | 57 / 58 | 15.9 |
| `w1b` | 1 | 320 | 1.01 / 0.95 | 1.75 / 1.66 | 1.24 | 89 / 57 | 15.5 |
| `w2f` | 2 | 320 | 0.99 / 0.96 | 1.73 / 1.68 | 1.38 | 57 / 58 | 15.7 |
| `r2400` | 2 | 320 | 0.90 / 1.06 | 1.70 / 7.35 | 6.45 | 56 / 58 | 15.3 |
| `r2400b` (`mixed-first`) | 2 | 320 | 0.96 / 1.10 | 1.76 / 7.55 | 6.69 | 57 / 57 | 15.5 |

Rows are listed in execution order. `gap P95` is the client-observed P95 of the
longest inter-fragment pause overlapping the first 2 s after the burst; only 3-4
slots per capture carry answer text on both sides of the burst, so it is a
coarse metric here.

## Observations

1. **The median ignores the burst; the tail does not.** Two long prompts moved
   the short-request P50 by at most 0.16 s (all width-2 captures: 0.85-1.10 s
   with and without the burst). The P95 stayed at 1.62-1.76 s in all nine
   width-2 captures at 3.6 s; the multi-second tail (6.28-7.55 s) appeared only
   at width 4 and 8, and in both captures whose burst moved to 2.4 s. In those
   runs the delayed slots are 2-3 specific slots 4.8-6.8 s *after* the burst,
   not the slots that arrived while the burst was being submitted.

2. **The delay is queueing behind the long prefill, not a general slowdown.**
   In `r2400` the two long requests were sent at 2,400 ms and reached their first
   output at 15.26 s. Short slots due at 8,400 and 8,800 ms sat until 15.75 s,
   i.e. they were released when the long prefill finished. Their control
   counterparts answered in 0.5-1.6 s. Every other slot in that trial kept its
   usual 0.3-1.5 s.

3. **Long prompts are served only after the short batch drains.** First output
   for the long requests was 10.6 s (1.25k prompt), 12.5 s (2.45k) and
   14.8-15.9 s (4.85k) after they were sent, and it barely changed between the
   2.4 s and 3.6 s burst positions. That is roughly +1 s of wait per +1k prompt
   tokens - a queue position behind 24 streaming short requests, not prefill
   compute (4.85k tokens of prefill is a fraction of a second on 16 dies).

4. **Width 4 and 8 follow the same pattern, scaled up.** `w4` and `w8` both put
   5.8-5.9 s on 2-3 late slots (`w8` also 4.3 s on one more) while leaving P50
   at 0.76-1.43 s. Doubling the burst from 4 to 8 requests did not add delay,
   which again points at a scheduling race rather than at aggregate prefill
   cost.

5. **No decode-stall phase.** The client-observed inter-fragment gap stayed at
   56-89 ms in every capture, both trials, all widths and lengths. The A5
   signature - about 0.49 s in the control trial versus 13.4-14.5 s under a
   4.85k burst - does not reproduce here. With DSPARK emitting about 6 tokens per
   verify step, that 57 ms is the step cadence, so this metric cannot resolve
   sub-step stalls on this server.

6. **Trial order moves the baseline more than the burst does at width 1-2.** In
   the `control-first` captures the second (mixed) trial is typically 40-230 ms
   faster per slot; the two `mixed-first` captures show the opposite sign
   (+45 to +105 ms per slot for the mixed trial that ran first). Order drift is
   therefore comparable to the paired delta of a two-request burst, and a
   single-order capture should not be read as a burst effect below about 0.3 s.

7. **No prompt-length effect at width 2.** Mixed P95 was 1.68, 1.63 and 1.64 s
   for 1.25k, 2.45k and 4.85k prompts, with paired deltas of -0.03, 0.46 and
   0.28 s - inside the capture-to-capture spread.

## Still open

- Whether a given late slot waits behind the long prefill looks like a
  per-iteration scheduler race on this server: the same width-2 workload gives
  0.02 s and 6.69 s paired deltas in different captures, with identical
  ordering and warmup. Confirming it needs scheduler-side logs or more repeats
  than the nine captured here.
- The long-request wait (10.6-15.9 s) is the largest effect measured and was not
  the target of this experiment. It is consistent with a 4,096-token chunked
  prefill sharing iteration budget with 24 decode streams and
  `prefill-decode-interval` 25, but that was not isolated here.
- One server start, no restart, lengths not counterbalanced across restarts.

The follow-up run in [queue depth and burst position](2026-12-08-a3-queue-depth.md)
repeats the 2,400 ms case four more times, measures the 1.4 s single-slot
measurement floor, and shows that the long wait is anchored to the short stream
rather than to the burst instant.

## Data

Raw captures are on host 217 inside container `sjs_sgl`:

```
/home/sjs/prefill-interference-lab/runs/2026-12-08-a3-<capture>/
```

Each directory holds `run.json` (timestamps, statuses, token counts) and
`summary.json` (`lab.py inspect` output). Prompt bodies, answer text, endpoint
URLs and credentials are not stored in the captures.

## Reproduction

With the server above listening on `127.0.0.1:35842`:

```sh
python lab.py capture --base-url http://127.0.0.1:35842/v1 --model dsv4 \
  --out runs/2026-12-08-a3-w2 \
  --shorts 24 --interval-ms 400 --burst-at-ms 3600 \
  --longs 2 --long-repeats 320 --max-tokens 64 --long-max-tokens 8 \
  --timeout 180 --cooldown 4 --order control-first --skip-warmup --json-only
python lab.py inspect runs/2026-12-08-a3-w2/run.json \
  --json runs/2026-12-08-a3-w2/summary.json
```

Change `--longs` to 1, 4 or 8 for the width series, or `--long-repeats` to 80 or
160 for the length series. Keep the server warm; the first capture of a fresh
process should use `--warmup-workload` instead of `--skip-warmup`.
