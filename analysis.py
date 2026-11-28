"""Pair request slots and summarize first-output delay and streaming stalls."""

import math

from report import latency


def start_of_burst(run):
    sends = [r["started_ms"] for r in run["trials"]["mixed"] if r["kind"] == "long"]
    return min(sends, default=run["burst_at_ms"])


def decode_gap(request, burst_ms, window_ms):
    events = request.get("text_events_ms") or []
    if request["status"] != "ok" or len(events) < 2 or not events[0] < burst_ms < events[-1]:
        return None
    limit = burst_ms + window_ms
    return max(end - start for start, end in zip(events, events[1:])
               if end > burst_ms and start < limit)


def short_requests(run, arm):
    return {r["scheduled_ms"]: r for r in run["trials"][arm] if r["kind"] == "short"}


def measure_pairs(run, window_ms):
    control, mixed = (short_requests(run, arm) for arm in ("control", "mixed"))
    burst_ms = start_of_burst(run)
    first_output, during_decode = {}, {}
    common = sorted(control.keys() & mixed.keys())
    for slot in common:
        left, right = control[slot], mixed[slot]
        if slot >= run["burst_at_ms"] and left["status"] == right["status"] == "ok":
            first_output[slot] = latency(left), latency(right)
        gaps = decode_gap(left, burst_ms, window_ms), decode_gap(right, burst_ms, window_ms)
        if None not in gaps:
            during_decode[slot] = gaps
    coverage = {
        "aligned_short_slots": len(common),
        "first_output_window_slots": sum(slot >= run["burst_at_ms"] for slot in common),
        "completed_short": {"control": sum(r["status"] == "ok" for r in control.values()),
                            "mixed": sum(r["status"] == "ok" for r in mixed.values())},
        "completed_long": sum(r["status"] == "ok" for r in run["trials"]["mixed"] if r["kind"] == "long"),
        "scheduled_long": sum(r["kind"] == "long" for r in run["trials"]["mixed"]),
    }
    return {"first_output": first_output, "decode_gap": during_decode}, coverage


def percentile95(values):
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None


def summarize_pairs(pairs):
    return {"samples": len(pairs),
            "control_p95_ms": percentile95(left for left, _ in pairs.values()),
            "mixed_p95_ms": percentile95(right for _, right in pairs.values()),
            "paired_delta_p95_ms": percentile95(right - left for left, right in pairs.values())}


def inspect_run(run, window_ms):
    pairs, coverage = measure_pairs(run, window_ms)
    return {"label": run.get("label"), "source": run["source"], "decode_window_ms": window_ms,
            "observed_burst_ms": start_of_burst(run), "coverage": coverage,
            "metrics": {name: summarize_pairs(values) for name, values in pairs.items()}}


def workload(run):
    settings = run["settings"]
    keys = ("shorts", "interval_ms", "longs", "long_repeats", "max_tokens", "timeout", "cooldown", "no_usage", "warmup")
    return (run["source"], run["model"], run["burst_at_ms"],
            settings.get("long_max_tokens", settings.get("max_tokens")),
            tuple(settings.get(key) for key in keys),
            tuple(sorted(short_requests(run, "control"))))


def compare_runs(baseline, candidate, window_ms, budgets, minimum_pairs):
    if workload(baseline) != workload(candidate):
        raise ValueError("captures use different workloads, model names, or data sources")
    left, left_coverage = measure_pairs(baseline, window_ms)
    right, right_coverage = measure_pairs(candidate, window_ms)
    result = {"decode_window_ms": window_ms, "metrics": {},
              "coverage": {"baseline": left_coverage, "candidate": right_coverage}}
    unusable, regressed = False, False
    for metric in left:
        common = sorted(left[metric].keys() & right[metric].keys())
        before = summarize_pairs({slot: left[metric][slot] for slot in common})
        after = summarize_pairs({slot: right[metric][slot] for slot in common})
        change = after["paired_delta_p95_ms"] - before["paired_delta_p95_ms"] if common else None
        budget = budgets.get(metric)
        verdict = "ungated"
        if budget is not None:
            if (len(common) < minimum_pairs or
                    any(c["completed_long"] != c["scheduled_long"] for c in (left_coverage, right_coverage)) or
                    any(any(n != c["aligned_short_slots"] for n in c["completed_short"].values())
                        for c in (left_coverage, right_coverage))):
                verdict, unusable = "insufficient_coverage", True
            elif change > budget:
                verdict, regressed = "regressed", True
            else:
                verdict = "passed"
        result["metrics"][metric] = {"matched_slots": len(common), "baseline": before, "candidate": after,
                                     "change_ms": change, "budget_ms": budget, "verdict": verdict}
    return result, 2 if unusable else int(regressed)


def printed_ms(value):
    return "-" if value is None else f"{value:.1f}"


def print_inspection(result):
    coverage = result["coverage"]
    print(f"{result['source']} capture | burst sent at {result['observed_burst_ms']:.1f} ms")
    complete = coverage["completed_short"]
    print(f"Short requests completed: control {complete['control']} / mixed {complete['mixed']} "
          f"(out of {coverage['aligned_short_slots']} slots each)")
    print(f"Long requests completed: {coverage['completed_long']}/{coverage['scheduled_long']}")
    print(f"{'Metric':<20} {'Pairs':>5} {'Control P95':>12} {'Mixed P95':>12} {'Paired delta P95':>17}  ms")
    for name, row in result["metrics"].items():
        print(f"{name:<20} {row['samples']:>5} {printed_ms(row['control_p95_ms']):>12} "
              f"{printed_ms(row['mixed_p95_ms']):>12} {printed_ms(row['paired_delta_p95_ms']):>17}")


def print_comparison(result):
    print(f"{'Metric':<20} {'Pairs':>5} {'Baseline':>10} {'Candidate':>10} {'Change':>10}  Verdict")
    for name, row in result["metrics"].items():
        before = printed_ms(row["baseline"]["paired_delta_p95_ms"])
        after = printed_ms(row["candidate"]["paired_delta_p95_ms"])
        print(f"{name:<20} {row['matched_slots']:>5} {before:>10} {after:>10} "
              f"{printed_ms(row['change_ms']):>10}  {row['verdict']}")
    print("All values are milliseconds. Baseline and candidate are P95 of the paired mixed-minus-control deltas.")
