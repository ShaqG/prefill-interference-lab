# A5 experiment log

The reports below are live DeepSeek-V4.1 Flash measurements on Ascend A5 machines. Each report states its server revision, workload, sample coverage and limits. Results from different images or revisions are not directly interchangeable.

| Date | Experiment | Main observation | Status |
| --- | --- | --- | --- |
| 2026-12-01 | [Chunked prefill, 2,048](2026-12-01-a5-chunk2048.md) | Long prefills coincided with large client-observed streaming gaps. | Measured |
| 2026-12-01 | [Decode scheduling interval](2026-12-01-a5-prefill-decode-interval.md) | Interval 8 did not reduce the roughly 13 s mixed decode-gap P95 in these captures. The first concurrent burst was much slower. | Measured |
| 2026-12-01 | [Burst width and prompt length](2026-12-01-a5-burst-width-and-length.md) | A two-prompt repeat changed sharply within one server lifetime, exposing a strong run-order effect. | Measured |
| 2026-12-03 | [Fresh-server length order](2026-12-03-a5-fresh-server-length-order.md) | On a different image and revision, the earlier low-stall length ordering did not reproduce. | Measured |
| 2026-12-11 | [Controlled follow-up protocol](2026-12-11-controlled-follow-up.md) | Counterbalance prompt length across fresh server starts and record per-slot paired penalties. | Pending; no new hardware data |

## Reading the numbers

`First-output P95` and `decode-gap P95` describe different short-request samples. A missing decode-gap value means there were no eligible paired streams, not a zero pause. The reports use client-observed SSE fragments, which are not device-side token timings. Check completion counts and paired-sample coverage before comparing rows.

The raw capture paths are listed in the individual reports. They remain on the test hosts; the repository contains the summarized findings and commands needed to repeat each workload.

