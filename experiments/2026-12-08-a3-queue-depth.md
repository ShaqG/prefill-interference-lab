# Queue depth and burst position on the A3 node (2026-12-08)

Follow-up to [the A3 width and length run](2026-12-08-a3-16die-burst-width.md). That
run showed that a two-request burst usually leaves short-request latency
untouched, and that when it does bite, the affected short requests are released
when the long prefill finishes 11-16 s after the burst. Three things were left
unexplained: the size of the measurement floor, how often the tail actually hits,
and what the long request is waiting for.

## Setup

Same host, container, image and launch command as the previous document:

| Item | Value |
| --- | --- |
| Host | 217, one A3 node, 16 Ascend 910 dies exposed as 16 logical devices |
| Container | `sjs_sgl` (`lmsysorg/sglang:cann9.2.0-a3-B050`) |
| SGLang | 0.5.24.dev1930+gf6726b4ca, branch `exp/dsv41-sync-3pr` at `042e788960` |
| Model | DeepSeek-V4.1-Flash-1017-w4a8, served name `dsv4` |
| Parallelism | TP16, attention DP16, DP LM head |
| Backend | `dsv4` attention, `ascend_ops` MoE all-to-all (`fused_op` on prefill and decode) |
| Speculative decoding | DSPARK, draft block size 5, 6 draft tokens |
| Scheduler | Chunked prefill 4,096, `prefill-decode-interval` 25, max prefill 131,072 |
| Capacity | `max-running-requests` 256, `max-total-tokens` 159,744, context 139,264, memory fraction 0.87 |
| Graph | Decode CUDA graph batch sizes 1, 2, 4, 6, 8, 10, 12, 14, 16 |

An unrelated benchmark job on the host restarted the server twice during this
series. Captures were taken opportunistically, only when the process was at
least five minutes old, answered three consecutive `/v1/models` requests and a
one-token chat completion, and had no benchmark process running. A capture was
kept only if both trials completed every short request, both long requests
returned, and the server PID was the same before and after. The launch command
was identical in the two windows where it was checked (PIDs 2226032 and
2335404). One capture (`q2-r1`) was taken about 24 minutes earlier on an earlier
process; its run settings and results match the four later repeats.

## Protocol

All captures use `python lab.py capture` with 400 ms between short requests,
64-token output cap, 8-token cap on burst requests, `control-first` ordering,
4 s cooldown and `--skip-warmup` against a server that had just answered a
one-short, one-long warmup. The first-output window contains every short slot
scheduled at or after the burst: 18 slots at 24 shorts, 6 at 12 shorts and 42
at 48 shorts.

1. **Measurement floor.** Three captures with two burst requests of
   `--long-repeats 1` (28 prompt tokens, a burst that costs essentially no
   prefill) at 2,400 ms. Any paired delta here is client, network and scheduler
   noise rather than burst interference.
2. **Hit rate.** Four captures with 24 shorts at 2,400 ms and two
   `--long-repeats 320` prompts (4,851 tokens), alongside the two captures of
   the previous document with the same 24 shorts and burst prompts.
3. **Queue depth.** 12 and 48 short requests, burst fixed at 2,400 ms with two
   4,851-token prompts.
4. **Burst position.** 24 short requests with the burst at 1,200, 4,800 and
   7,200 ms, two 4,851-token prompts.

## Predictions

Recorded before the captures were read:

- **P1:** If the long prompt waits for a free slot behind the streaming short
  requests, its first-output time should grow with the number of concurrent
  short streams (12 < 24 < 48).
- **P2:** The short-request tail should appear more often and on more slots as
  concurrency rises, if the tail is a queueing race rather than a property of
  the burst itself.
- **P3:** If the long request is admitted at a fixed share of prefill budget
  instead of waiting for the short batch to drain, its first-output time should
  be roughly constant in absolute time across burst positions; if it waits for
  the short batch to drain, moving the burst earlier should let it finish
  earlier.

P3 as written has the two signatures swapped; the correction is noted in
Observation 5.

## Results

Short-request latency is measured from the scheduled send time to the first
nonempty streamed fragment. `ctl` is the trial without the burst, `mix` the
trial with it. `long TTFO` is time from the burst send to the first output of
the two long requests. `> 3 s` counts paired short slots whose mixed-trial
first output was more than 3 s later than its control counterpart.

| capture | shorts | burst (s) | long TTFO (s) | short P50 ctl/mix (s) | short P95 ctl/mix (s) | paired delta P95 (s) | > 3 s | completed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `q2-null1` | 24 | 2.4 | 3.15 | 0.86 / 0.91 | 1.66 / 1.71 | 0.25 | 0 | 24/24, 2/2 |
| `q2-null2` | 24 | 2.4 | 3.01 | 0.85 / 0.86 | 1.65 / 1.66 | 1.41 | 0 | 24/24, 2/2 |
| `q2-null3` | 24 | 2.4 | 3.09 | 0.90 / 0.94 | 1.63 / 1.66 | 1.28 | 0 | 24/24, 2/2 |
| `q2-r1` | 24 | 2.4 | 14.55 | 0.95 / 0.97 | 1.67 / 6.63 | 6.03 | 2 | 24/24, 2/2 |
| `q2-r2` | 24 | 2.4 | 14.66 | 0.92 / 0.90 | 1.59 / 6.74 | 6.20 | 2 | 24/24, 2/2 |
| `q2-r3` | 24 | 2.4 | 14.88 | 1.02 / 1.01 | 1.73 / 6.96 | 6.44 | 2 | 24/24, 2/2 |
| `q2-r4` | 24 | 2.4 | 15.01 | 0.92 / 1.00 | 1.66 / 7.08 | 6.63 | 2 | 24/24, 2/2 |
| `q2-n12` | 12 | 2.4 | 10.48 | 0.97 / 0.71 | 1.77 / 1.51 | 0.20 | 0 | 12/12, 2/2 |
| `q2-b1200` | 24 | 1.2 | 14.73 | 1.01 / 1.07 | 1.74 / 7.61 | 6.02 | 2 | 24/24, 2/2 |
| `q2-b4800` | 24 | 4.8 | 15.56 | 0.94 / 0.95 | 1.63 / 1.51 | 0.19 | 0 | 24/24, 2/2 |
| `q2-b7200` | 24 | 7.2 | 16.00 | 1.05 / 1.07 | 1.74 / 1.60 | 1.26 | 0 | 24/24, 2/2 |
| `q2-n48` | 48 | 2.4 | 52.53 | 1.18 / 5.31 | 20.70 / 10.93 | 6.94 | 20 | 48/48, 2/2 |

Rows are grouped by protocol and listed in execution order within each group.
For `q2-n48` the paired delta reaches 51.3 s on one slot, so its P95 delta
(6.94 s) understates the tail.

## Observations

1. **The floor is about 1.4 s on a single slot.** With a 28-token burst the
   paired P50 delta was -43, -10 and +142 ms. The P95 delta was 0.25, 1.28 and
   1.41 s, and in the last two it came from one slot each (2,800 and 4,400 ms)
   that answered 1.3-1.4 s later than its control. A single-slot delay below
   about 1.5 s is therefore indistinguishable from noise in one capture, and the
   earlier 1.2-1.4 s tails were inside the floor.

2. **At 2,400 ms the tail is fully reproducible, and it needs an early burst.**
   All four repeats put two slots above 3 s, with paired delta P95 6.03-6.63 s
   and mixed P95 6.63-7.08 s while P50 stayed at 0.90-1.01 s. The two 2,400 ms
   captures of the previous document did the same, so the effect is six of six
   at that position. None of the nine 3,600 ms width-2 captures in that document
   showed it; there the multi-second tail appeared only at width 4 and 8.
   Two of the four new repeats also delayed the slots due at 4,400 and 7,200 ms
   by 1.2 s, which is at the floor.

3. **The delayed slots are the last of the stream.** In `r1`-`r4` and `b1200`
   the slots that lose seconds are those due at 8,400 and 8,800 ms (and in
   `b1200`, 7,200 and 7,600 ms). They first produce output at 13.4-15.6 s,
   within about 1.2 s of the long first output at 14.55-15.01 s. The remaining
   slots in the same trials moved by at most 1.2 s, at the floor.

4. **Queue depth moves both waits, until the server saturates.** 12 shorts left
   no slot above 1 s (largest paired delta 0.20 s) and the long requests
   answered at 10.48 s, 8.1 s after the burst. At 24 shorts the long wait was
   14.55-15.01 s and two slots lost 4.6-6.6 s. At 48 shorts the control trial
   was already queue-bound (P50 1.18 s, P95 20.70 s), the mixed trial degraded to
   P50 5.31 s and P95 10.93 s, 32 of 42 slots were above 1 s and 20 above 3 s
   (worst slot 51.3 s), and the long requests answered at 52.5 s. The 48-request
   tier therefore measures capacity exhaustion more than burst interference; the
   paired P50 delta there (+2.79 s) should not be read as a clean burst effect.

5. **The long wait is anchored to the short stream, not to the burst instant.**
   With 24 shorts the long first output was 14.73 s (burst 1.2 s), 14.55-15.01 s
   (2.4 s), 15.56 s (4.8 s) and 16.00 s (7.2 s): a 1.45 s spread while the burst
   moved 6 s. In the 24-short captures without a tail (`null1`-`null3`,
   `b4800`, `b7200`) the last short request completed at 11.45-11.77 s, so first
   output came 2.8-4.5 s after the nominal drain of the short stream. That is
   the signature of waiting for the short batch to drain (a fixed absolute
   point), not of a fixed share of prefill budget (which would move completion
   with the burst). P3 as recorded predicted the opposite mapping; read the
   other way round, the data support drain-waiting, with the caveat that the
   1.45 s spread is the same order as trial-to-trial noise and that in the
   early-burst captures the long prefill itself perturbs the drain.

6. **Burst position changes whether a slot gets stuck, not how long the long
   request waits.** At 1,200 ms the tail was the worst of the series (mixed P95
   7.61 s, two slots above 3 s, one more at 1.08 s). At 4,800 ms no slot was
   above 1 s (largest paired delta 0.19 s, mixed P95 1.51 s). At 7,200 ms one
   slot, the one due at the burst instant, was 1.26 s late and P95 was 1.60 s.
   At 3,600 ms the width-2 captures of the previous document showed no tail
   either. A burst that arrives more than about 3 s after the stream starts does
   not produce the multi-second tail, while the long request's own first output
   still lands at 15.6-16.0 s.

## Still open

- The scheduler rule that produces the tail is still not identified. The two
  robust facts are that the affected slots are the last of the stream and that
  they are released within about a second of the long first output, which fits a
  race for a prefill batch rather than continuous budget sharing.
- The 48-request tier needs a quieter server, or a longer interval between
  shorts, before its numbers say anything about the burst.
- Three server processes in one series, one capture (`q2-r1`) on a process that
  could not be checked for an identical command line.

## Data

Raw captures are on host 217 inside container `sjs_sgl`:

```
/home/sjs/prefill-interference-lab/runs/2026-12-08-a3-q2-<capture>/
```

Each directory holds `run.json` (timestamps, statuses, token counts) and
`summary.json` (`lab.py inspect` output). Prompt bodies, answer text, endpoint
URLs and credentials are not stored in the captures.

## Reproduction

With the server above listening on `127.0.0.1:35842`:

```sh
python lab.py capture --base-url http://127.0.0.1:35842/v1 --model dsv4 \
  --out runs/2026-12-08-a3-q2-n24 --shorts 24 --interval-ms 400 \
  --burst-at-ms 2400 --longs 2 --long-repeats 320 \
  --max-tokens 64 --long-max-tokens 8 --timeout 180 --cooldown 4 \
  --order control-first --skip-warmup --json-only
```

Change `--shorts` to 12 or 48 for the depth series, `--burst-at-ms` to 1200,
4800 or 7200 for the position series, and `--long-repeats` to 1 for the floor.
Keep the server warm; the first capture of a fresh process should use
`--warmup-workload` instead of `--skip-warmup`.
