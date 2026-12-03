# Long-prompt burst width and length on Ascend A5

## Question and main finding

How do the number and length of simultaneous long prompts affect short streaming requests? Nine sequential captures on one server revealed a large **run-order effect**. With the same two-long-prompt workload, mixed first-output P95 fell from 25.089 s to 12.126 s and mixed decode-gap P95 from 13.469 s to 2.882 s after the four-prompt capture. The cause is not established. Consequently, the early burst-width observations cannot isolate the effect of width.

Within the later, lower-stall phase, two-prompt bursts of approximately 1.25K, 2.45K and 4.85K input tokens per request produced mixed decode-gap P95 values of 1.041, 1.556–1.598 and 2.882–2.937 s respectively. This is a useful prompt-length signal on this machine and workload, but it is not a replicated cross-server result.

## Setup

| Item | Value |
| --- | --- |
| Host | 22022, eight Ascend 950DT cards, all free before launch |
| Model | DeepSeek-V4.1 Flash |
| SGLang reference revision | `23de16b280` |
| Local code | Existing debug overlay enabled |
| Parallelism | TP8, attention DP8, EP8 |
| Backend | `dsv4` attention, `ascend_ops` MoE |
| Scheduler | Chunked prefill 4,096 configured, 512 per attention-DP rank; `prefill-decode-interval` 0 |
| Other launch settings | Context 8,192; prefill and decode graphs disabled; no speculative decoding |
| Server lifetime | One server process for all nine captures; no restart between rows |

The service ran inside the existing `sjs_sgl` container. The experiment stopped only its own server process afterward and left the container running.

## Workload and metrics

Every capture sent 24 short streaming requests at 400 ms spacing, with a 64-token output cap, in a control trial and a mixed trial. The mixed trial added the listed number of long requests at 3.6 s, each with an 8-token output cap. The first capture warmed one short and one long request, then ran mixed first. It served as a full concurrent warmup. All subsequent captures skipped single-request warmup and ran control first. The same server remained loaded across the sequence.

- **First-output P95:** short-request time to first nonempty streamed output, in seconds. Each row has 15 eligible short slots in the burst-aligned first-output window.
- **Decode-gap P95:** longest client-observed inter-fragment pause overlapping the two-second burst window, in seconds. Each measured row has eight paired eligible short slots; the first capture has none.
- **Prompt tokens:** server-reported input token counts. Individual prompts differ by a few tokens because the generated messages contain varying request IDs.

## Results in execution order

| # | Capture | Long requests | Input tokens per long request | First-output P95, control / mixed (s) | Decode-gap P95, control / mixed (s) | Gap pairs |
| ---: | :--- | ---: | :--- | ---: | ---: | ---: |
| 1 | Concurrent warmup | 2 | 4,847–4,848 | 11.032 / 98.699 | — | 0 |
| 2 | Width 1 | 1 | 4,850 | 11.201 / 24.605 | 0.502 / 13.331 | 8 |
| 3 | Width 2, first | 2 | 4,848–4,851 | 11.335 / 25.089 | 0.499 / 13.469 | 8 |
| 4 | Width 4 | 4 | 4,847–4,852 | 11.161 / 26.738 | 0.503 / 14.641 | 8 |
| 5 | Width 2, repeat | 2 | 4,849–4,851 | 10.948 / 12.126 | 0.499 / 2.882 | 8 |
| 6 | Length 160 repeats | 2 | 2,448–2,450 | 11.387 / 12.153 | 0.556 / 1.556 | 8 |
| 7 | Length 80 repeats | 2 | 1,249–1,251 | 11.118 / 12.060 | 0.572 / 1.041 | 8 |
| 8 | Length 160 repeats, repeat | 2 | 2,445–2,450 | 10.939 / 12.182 | 0.542 / 1.598 | 8 |
| 9 | Length 320 repeats, return | 2 | 4,849–4,851 | 10.990 / 12.134 | 0.505 / 2.937 | 8 |

Every row completed **24/24 short requests in each trial** and **all scheduled long requests** in the mixed trial. All measurements are client-observed. SSE fragments can contain multiple tokens, so decode gap is not a per-token device timing.

## Interpretation

The first full concurrent burst reproduced the high first-burst tail seen in the [scheduling experiment](2026-12-01-a5-prefill-decode-interval.md). A representative single-request warmup did not remove it.

Rows 2–4 show modest increases as burst width rises from one to four, but row 5 repeats the two-request setting and is dramatically faster. The width sequence was not counterbalanced, and the server was not reset. Those rows **do not establish** a width effect. Possibilities include compilation, cache state or other server state; the captures do not distinguish them.

Rows 5–9 were collected after the shift. The repeated 160-repeat measurements are close, and returning to 320 repeats produced a similar decode gap to row 5. In this phase, longer prompts correspond to larger observed stalls. A second server start with randomized length order is needed to establish reproducibility.

A later run on a fresh server (22023, 2026-12-03) did not reproduce the phase shift or the length ordering: five captures stayed at roughly 25.1–25.8 s mixed first-output P95 and 13.4–13.6 s mixed decode gap regardless of prompt length. See the [fresh-server length-order experiment](2026-12-03-a5-fresh-server-length-order.md).

A deliberate replay of the width sequence on two fresh servers (22023 and 22022) shifted phase immediately after the width-4 burst both times, without any change in prompt length. That supports treating row 4 → row 5 as a width-4 trigger rather than a length or warmup effect. See the [width-phase experiment](2026-12-03-a5-width-phase-reproducibility.md).

## Reproduction and raw data

The server-reported prompt counts and all request timing events are saved on host 22022 under `/mnt/share/sjs/prefill-interference-lab/runs/2026-12-01-burst-width/`. Each capture has a `run.json` and `summary.json`. The directory also contains `run.sh`, `length.sh`, logs and the final `len320-post/run.json` capture. No prompts, response text or credentials are stored in the capture JSON.

For a ready SGLang endpoint using the same model name and launch settings, this recreates the width-2 workload:

```bash
python lab.py capture --base-url http://127.0.0.1:31041/v1 --model dsv4 \
  --out runs/width2 --shorts 24 --interval-ms 400 --longs 2 \
  --burst-at-ms 3600 --long-repeats 320 --max-tokens 64 \
  --long-max-tokens 8 --timeout 180 --cooldown 4 \
  --order control-first --json-only
python lab.py inspect runs/width2/run.json
```

To test length, use `--long-repeats 80`, `160` and `320`; verify actual prompt token counts in the returned JSON. Warm the full concurrent workload before comparing settings, and alternate the setting order on a fresh server.

