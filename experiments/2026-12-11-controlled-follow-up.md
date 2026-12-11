# Controlled follow-up for A5 prefill interference

**Status: pending hardware run. No new latency measurements were collected on 2026-12-11.** SSH connections to both previously used ports on `60.204.77.147` timed out before login, so card availability and server state could not be checked. This document records the next experiment without presenting a plan as data.

## Question

The [single-server run](2026-12-01-a5-burst-width-and-length.md) shifted from a roughly 13 s mixed decode gap to a roughly 3 s gap at the same two-prompt, 4.85K-token setting. The [fresh-server check](2026-12-03-a5-fresh-server-length-order.md) remained in the high-stall phase and did not reproduce the prompt-length trend. Is the shift associated with the order of prompt lengths, cumulative concurrent bursts, or a change in software and server state?

## Design

Use the same image, SGLang commit, launch flags and model weights for all starts in one comparison. Record those identifiers before each run. Run at least two fresh server starts, reversing the length order:

| Start | Full concurrent warmup | Measured sequence (`--long-repeats`) | Purpose |
| --- | --- | --- | --- |
| A | Two long prompts, 320 repeats | 320 → 80 → 160 → 320 | Baseline drift and short-to-long transition |
| B | Two long prompts, 320 repeats | 320 → 160 → 80 → 320 | Reverse length order while bracketing with the same baseline |

If both hosts are free, run the orders on separate hosts and then swap orders across fresh starts. Host effects must be kept separate in the report. If only one host is free, run the starts sequentially after fully releasing the first server's NPU processes. Never stop another user's processes or the persistent `sjs_sgl` container.

Use 24 short requests at 400 ms intervals, 64 output tokens, two long requests submitted at 3.6 s, eight output tokens per long request, context length 8,192, and the same chunk and interval settings across starts. Run each measured capture with `--order control-first --skip-warmup --cooldown 4 --timeout 180 --json-only`. The initial full concurrent warmup is a complete capture and must be saved separately, even if its first burst is slow or yields no decode-gap pairs.

## Preflight and stopping rules

1. Confirm all eight target NPUs are unoccupied, the chosen container is running, and port `31041` is not already serving another workload.
2. Save the image digest or tag, SGLang commit, local overlays, launch flags, driver version, host ID, and start time. Verify `/v1/models` before capture.
3. Record each long request's server-reported `prompt_tokens`. Do not compare a row if the actual token counts do not match its intended length class.
4. Keep every `run.json` and `summary.json`, including timeouts. Mark a row incomplete if any of its 24 short requests or two long requests fail.
5. Compare decode-gap P95 only when each capture has eligible paired streams. Report the pair count and per-slot mixed-minus-control penalties alongside P95. With about eight gap pairs, one extreme request can dominate P95.
6. Stop only the server process launched by this experiment. Verify all target cards are released and leave the container running.

## Analysis to publish after the run

For each start, tabulate the four measured captures in execution order: control and mixed first-output P50/P95, control and mixed decode-gap P50/P95, completion counts, paired gap count, actual prompt-token range, and the two 320-repeat baseline measurements. Plot per-slot paired penalties if they clarify whether a phase shift affected many requests or a single tail. State whether the baseline shift repeats before drawing a prompt-length conclusion.

One capture at a ready endpoint can use:

```bash
python lab.py capture --base-url http://127.0.0.1:31041/v1 --model dsv4 \
  --out runs/START/LENGTH --shorts 24 --interval-ms 400 --longs 2 \
  --burst-at-ms 3600 --long-repeats 160 --max-tokens 64 \
  --long-max-tokens 8 --timeout 180 --cooldown 4 \
  --order control-first --skip-warmup --json-only
python lab.py inspect runs/START/LENGTH/run.json \
  --json runs/START/LENGTH/summary.json
```

Change only `--long-repeats` and the output path between measured captures. Save the full concurrent warmup first. The command deliberately leaves server launch to the host-specific script so model, image and driver details can be recorded accurately.

