# A5 width scaling and the width-4 phase trigger (2026-12-03)

## Setup

Two A5 hosts behind `60.204.77.147` were used. Both are 8 x Ascend 950DT with the
release container `yy_pd_release_20261215`
(`lmsysorg/sglang:cann9.2.0-950-B061`, sglang 0.5.21, git `348531cb23`) and share
`/mnt/share/weight/DeepSeek-V4.1-Flash-1017`:

| SSH port | Host | Role |
| --- | --- | --- |
| 22023 | a5-01 | primary host for the first sequence |
| 22022 | a5-02 | clean replica of the same sequence |

Server arguments (per series, fresh process):

```
tp8, attn-dp8, ep8, dp-lm-head, dsv4 attention, ascend_ops MoE ep8
context-length 8192, max-running-requests 16, mem-fraction-static 0.82
chunked-prefill-size 4096, max-prefill-tokens 8192, prefill-decode-interval 0
disable prefill/decode graph, port 31041
```

Unlike the earlier runs, the server was launched without a `timeout` wrapper.
The 45-minute wrapper used before was removed after a host was taken over by
another job; one such takeover sent SIGTERM to the server mid-sequence.

## Protocol

Same client as previous experiments (`lab.py capture`): 24 short requests every
400 ms, A burst at 3600 ms, long requests use 64 short tokens and 8 output
tokens, `control-first` ordering, 4 s cooldown.

Sequence on each host, all captures with 320 long repeats (~4.85k prompt tokens):

```
warmup   (mixed-first, --warmup-workload)
A-w1     (1 long)
A-w2     (2 longs)
A-w4     (4 longs)
A-w2b    (2 longs, repeat)
A-w2c    (2 longs, repeat)
A-w1b    (1 long, repeat)
```

`warmup` is a full concurrent mixed burst. The first capture after a restart is
excluded when the warmup itself timed out or when its control trial was still
recovering from startup (FO > 80 s).

## Results

### 22023 (a5-01)

| capture | width | FO P95 control | FO P95 mixed | gap P95 control | gap P95 mixed |
| --- | --- | --- | --- | --- | --- |
| warmup | 2 | 10.93 s | 100.25 s | - | - |
| A-w1 | 1 | 10.86 s | 24.24 s | 0.49 s | **13.56 s** |
| A-w2 | 2 | 10.98 s | 24.51 s | 0.49 s | **13.76 s** |
| A-w4 | 4 | 10.39 s | 25.99 s | 0.48 s | **14.39 s** |
| A-w2b | 2 | 10.62 s | 11.54 s | 0.48 s | **2.77 s** |
| A-w2c | 2 | 10.57 s | 11.42 s | 0.54 s | **2.74 s** |
| A-w1b | 1 | 10.38 s | 10.99 s | 0.47 s | **2.63 s** |

Short requests were 24/24 and long requests were n/n in every non-warmup
capture; first-output pairs 15, decode-gap pairs 8.

### 22022 (a5-02)

| capture | width | FO P95 control | FO P95 mixed | gap P95 control | gap P95 mixed |
| --- | --- | --- | --- | --- | --- |
| warmup | 2 | - | - | - | - |
| A-w1 | 1 | - | - | - | - |
| A-w2 | 2 | 84.44 s | 25.55 s | - | - |
| A-w4 | 4 | 10.87 s | 26.73 s | 0.49 s | **14.49 s** |
| A-w2b | 2 | 10.82 s | 11.80 s | 0.49 s | **2.72 s** |
| A-w2c | 2 | 10.92 s | 11.72 s | 0.50 s | **2.74 s** |
| A-w1b | 1 | - | - | - | - |

On 22022 the initial `warmup` and `A-w1` captures timed out during client
warmup, and the `A-w2` control trial still carried startup residue (84 s), so
those three are excluded. `A-w1b` returned 0/24 completions: the server hit a
watchdog timeout at 21:30:40 while another user's job started on the same host.

## Observations

1. **The low-stall phase reproduced on both hosts, and only after the width-4
   burst.** On 22023 the gap drops from 14.39 s at `A-w4` to 2.77 s 60 s later.
   On 22022 the same drop happens 40 s after its own width-4 capture. The
   length-only sequence in
   [the fresh-server experiment](2026-12-03-a5-fresh-server-length-order.md)
   never included a width-4 burst and never left the high-stall phase, even
   after five captures. This points at the four simultaneous ~4.85k-token
   prefills as the trigger, not at prompt length or elapsed time alone.
2. **Phase magnitude is roughly 5x.** Mixed decode gap is 13.6-14.5 s in the
   high phase and 2.6-2.8 s in the low phase; mixed first output moves from
   24.2-26.7 s to 11.0-11.8 s. Control (no burst) stays at 10.4-11.0 s FO and
   0.47-0.54 s gap, so the stall is contention-induced, not a global slowdown.
3. **Width has only a small effect inside a phase.** In the high phase the
   mixed gap grows from 13.56 s (w1) to 13.76 s (w2) and 14.39 s (w4), i.e.
   +0.83 s for 4x the long work. In the low phase w2 sits at 2.72-2.77 s versus
   2.63 s for w1.
4. **The low phase persists.** On 22023 it held for three consecutive captures
   (`A-w2b`, `A-w2c`, `A-w1b`) over roughly four minutes, so it is a server
   state, not a one-capture artifact.
5. **The earlier "length ordering" result is explained.** The 2026-12-01 run
   shifted phase right after its width-4 capture and the 2026-12-03 length-only
   run never did; the apparent length ordering was a side effect of run order.

## Still open

`chunked-prefill-size 2048` and `prefill-decode-interval 8` were prepared with
the same sequence (warmup, w1, w2, w4, w2b, w2c, w1b) but could not be
completed: 22023 was taken over by another user's `bench_model.py` job at
20:50, and 22022 by another `sglang.launch_server` job at 21:30. Both jobs hold
the full eight-card HBM, and the runner does not touch other users' processes.
The scripts and data directories are left in place for a rerun when a host is
free.

## Data

- 22023: `/mnt/share/sjs/prefill-interference-lab/runs/2026-12-03-width-chunk-interval/`
- 22022: `/mnt/share/sjs/prefill-interference-lab/runs/2026-12-03-width-chunk-interval-22022/`

Rerun command (per series A/B/C):

```
BASE=/mnt/share/sjs/prefill-interference-lab/runs/2026-12-03-width-chunk-interval-22022 \
  bash "$BASE/series.sh" A
```
