#!/usr/bin/env python3
"""Compare streaming short requests with and without a long-prompt burst."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from analysis import compare_runs, inspect_run, print_comparison, print_inspection
from report import make_report


SHORT_PROMPT = "Continue a numbered list of everyday objects. Give each item a short description."
LONG_LINE = "A field engineer recorded the inlet temperature and compared it with the previous reading.\n"


def now_ms(origin):
    return round((time.monotonic() - origin) * 1000, 3)


def sse_events(stream):
    lines = []
    for raw_line in stream:
        line = raw_line.decode("utf-8").rstrip("\r\n")
        if not line:
            if lines:
                yield "\n".join(lines)
                lines.clear()
        elif line == "data" or line.startswith("data:"):
            lines.append(line[5:].removeprefix(" "))


def request_record(request_id, kind, scheduled_ms, started_ms):
    return {
        "id": request_id,
        "kind": kind,
        "scheduled_ms": scheduled_ms,
        "started_ms": started_ms,
        "first_output_ms": None,
        "first_text_ms": None,
        "text_events_ms": [],
        "ended_ms": None,
        "status": "incomplete_stream",
        "prompt_tokens": None,
        "completion_tokens": None,
    }


def capture_request(endpoint, model, key, timeout, origin, request_id, kind,
                    scheduled_ms, prompt, max_tokens, include_usage):
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    if include_usage:
        payload["stream_options"] = {"include_usage": True}
    headers = {"Accept": "text/event-stream", "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = Request(endpoint, json.dumps(payload).encode("utf-8"), headers)

    time.sleep(max(0, origin + scheduled_ms / 1000 - time.monotonic()))
    record = request_record(request_id, kind, scheduled_ms, now_ms(origin))
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.headers.get_content_type() != "text/event-stream":
                record["status"] = "unexpected_content_type"
                return record
            for event in sse_events(response):
                timestamp = now_ms(origin)
                if event == "[DONE]":
                    record["status"] = "ok" if record["first_output_ms"] is not None else "no_output"
                    break
                chunk = json.loads(event)
                if not isinstance(chunk, dict):
                    record["status"] = "invalid_stream"
                    break
                if chunk.get("error"):
                    record["status"] = "stream_error"
                    break
                usage = chunk.get("usage") or {}
                for field in ("prompt_tokens", "completion_tokens"):
                    value = usage.get(field)
                    if type(value) is int:
                        record[field] = value
                event_has_text = False
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta") or {}
                    content = delta.get("content")
                    reasoning = delta.get("reasoning_content")
                    has_text = isinstance(content, str) and bool(content)
                    has_reasoning = isinstance(reasoning, str) and bool(reasoning)
                    event_has_text |= has_text
                    if (has_text or has_reasoning) and record["first_output_ms"] is None:
                        record["first_output_ms"] = timestamp
                    if has_text and record["first_text_ms"] is None:
                        record["first_text_ms"] = timestamp
                if event_has_text:
                    record["text_events_ms"].append(timestamp)
    except HTTPError as exc:
        record["status"] = f"http_{exc.code}"
        exc.close()
    except TimeoutError:
        record["status"] = "timeout"
    except URLError as exc:
        record["status"] = "timeout" if isinstance(exc.reason, TimeoutError) else "connection_error"
    except (ValueError, AttributeError, TypeError):
        record["status"] = "invalid_stream"
    except (OSError, HTTPException):
        record["status"] = "connection_error"
    finally:
        record["ended_ms"] = now_ms(origin)
    return record


def prompt_for(kind, long_repeats):
    # Start with a fresh marker to reduce cross-trial prefix cache reuse.
    prefix = f"Run ID {uuid4().hex}\n"
    if kind == "long":
        return prefix + "Read these field notes, then answer.\n" + LONG_LINE * long_repeats + SHORT_PROMPT
    return prefix + SHORT_PROMPT


def run_trial(args, endpoint, key, trial):
    schedule = [(f"S{i + 1:02}", "short", i * args.interval_ms) for i in range(args.shorts)]
    if trial == "mixed":
        schedule.extend((f"L{i + 1:02}", "long", args.burst_at_ms) for i in range(args.longs))
    schedule.sort(key=lambda item: item[2])
    origin = time.monotonic() + 0.25
    with ThreadPoolExecutor(max_workers=len(schedule)) as executor:
        futures = []
        for request_id, kind, due in schedule:
            limit = args.long_max_tokens if kind == "long" else args.max_tokens
            futures.append(executor.submit(
                capture_request, endpoint, args.model, key, args.timeout, origin,
                request_id, kind, due, prompt_for(kind, args.long_repeats), limit, not args.no_usage,
            ))
        return [future.result() for future in futures]


def capture(args):
    url = urlsplit(args.base_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.fragment or url.query:
        raise SystemExit("--base-url must be an HTTP(S) URL without credentials, query, or fragment")
    if not 0 < args.burst_at_ms <= (args.shorts - 1) * args.interval_ms:
        raise SystemExit("--burst-at-ms must be after the first short request and no later than the last")
    endpoint = urlunsplit((url.scheme, url.netloc, url.path.rstrip("/") + "/chat/completions", "", ""))
    key = os.environ.get("PREFILL_LAB_API_KEY")
    args.long_max_tokens = args.long_max_tokens or args.max_tokens
    warmup_mode = "skip" if args.skip_warmup else ("workload" if args.warmup_workload else "short")
    warmups = {"skip": (), "short": (("short", 1),),
               "workload": (("long", args.long_max_tokens), ("short", args.max_tokens))}
    for kind, limit in warmups[warmup_mode]:
        print(f"Warming {kind} request...", flush=True)
        warmup = capture_request(endpoint, args.model, key, args.timeout, time.monotonic(), "W", kind, 0,
                                 prompt_for(kind, args.long_repeats), limit, not args.no_usage)
        if warmup["status"] != "ok":
            raise SystemExit(f"{kind} warmup failed ({warmup['status']}). Check the endpoint, model, and API key.")
    order = ["control", "mixed"] if args.order == "control-first" else ["mixed", "control"]
    trials = {}
    for trial in order:
        if trials:
            time.sleep(args.cooldown)
        print(f"Capturing {trial} trial…", flush=True)
        trials[trial] = run_trial(args, endpoint, key, trial)
    return {
        "source": "live", "model": args.model, "label": args.label, "order": order, "burst_at_ms": args.burst_at_ms,
        "settings": {name: getattr(args, name) for name in (
            "shorts", "interval_ms", "longs", "long_repeats", "max_tokens", "long_max_tokens",
            "timeout", "cooldown", "no_usage",
        )} | {"warmup": warmup_mode},
        "trials": trials,
    }


def demo(stall_ms=380):
    burst_at = 2400
    trials = {}
    for trial in ("control", "mixed"):
        records = []
        for i in range(16):
            due = 400 * i
            delay = 145 + (i * 11) % 53
            if trial == "mixed" and 6 <= i <= 11:
                delay += (620, 890, 760, 515, 300, 180)[i - 6]
            record = request_record(f"S{i + 1:02}", "short", due, due + i % 5)
            first = record["started_ms"] + delay
            events = [first + 140 + step * 80 for step in range(6)]
            pause = stall_ms if trial == "mixed" and events[0] < burst_at < events[-1] else 0
            record.update(first_output_ms=first, first_text_ms=events[0], ended_ms=first + 620 + pause,
                          text_events_ms=[event + pause if event > burst_at else event for event in events], status="ok")
            records.append(record)
        if trial == "mixed":
            for i in range(2):
                record = request_record(f"L{i + 1:02}", "long", burst_at, burst_at + 3 + i)
                first = 3130 + 350 * i
                record.update(first_output_ms=first, first_text_ms=first + 240, ended_ms=first + 1150, status="ok")
                records.append(record)
        trials[trial] = records
    return {"source": "demo", "model": "Synthetic data", "order": ["control", "mixed"],
            "burst_at_ms": burst_at, "settings": {"shorts": 16, "interval_ms": 400, "longs": 2}, "trials": trials}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def write_run(run, out, json_only=False):
    out.mkdir(parents=True, exist_ok=True)
    path = out / "run.json"
    write_json(path, run)
    if json_only:
        print(path.resolve())
        return
    (out / "report.html").write_text(make_report(run), encoding="utf-8")
    print(out.resolve() / "report.html")


def positive_int(text):
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


def nonnegative_float(text):
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("must be finite and nonnegative")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo_parser = commands.add_parser("demo", help="generate an offline example")
    demo_parser.add_argument("--out", type=Path, default=Path("runs/demo"))
    demo_parser.add_argument("--stall-ms", type=nonnegative_float, default=380, help="simulated answer-stream stall")
    demo_parser.add_argument("--json-only", action="store_true")
    render_parser = commands.add_parser("render", help="rebuild the HTML report from a saved capture")
    render_parser.add_argument("input", type=Path, help="path to run.json")
    render_parser.add_argument("--out", type=Path, default=Path("runs/report.html"))
    capture_parser = commands.add_parser("capture", help="run the control and mixed trials")
    capture_parser.add_argument("--base-url", required=True, help="API base URL, including /v1")
    capture_parser.add_argument("--model", required=True)
    capture_parser.add_argument("--label", help="optional label for the server configuration")
    capture_parser.add_argument("--out", type=Path, default=Path("runs/capture"))
    capture_parser.add_argument("--shorts", type=positive_int, default=16)
    capture_parser.add_argument("--interval-ms", type=positive_int, default=400)
    capture_parser.add_argument("--longs", type=positive_int, default=2)
    capture_parser.add_argument("--burst-at-ms", type=positive_int, default=2400)
    capture_parser.add_argument("--long-repeats", type=positive_int, default=400)
    capture_parser.add_argument("--max-tokens", type=positive_int, default=64)
    capture_parser.add_argument("--long-max-tokens", type=positive_int, help="output cap for the burst requests")
    capture_parser.add_argument("--timeout", type=positive_int, default=60, help="socket timeout, in seconds")
    capture_parser.add_argument("--cooldown", type=nonnegative_float, default=3, help="seconds between trials")
    capture_parser.add_argument("--order", choices=("control-first", "mixed-first"), default="control-first")
    warmup = capture_parser.add_mutually_exclusive_group()
    warmup.add_argument("--skip-warmup", action="store_true")
    warmup.add_argument("--warmup-workload", action="store_true", help="warm a representative long and short request")
    capture_parser.add_argument("--no-usage", action="store_true", help="omit stream_options for older servers")
    capture_parser.add_argument("--json-only", action="store_true", help="write run.json without the HTML report")
    stats_parser = commands.add_parser("inspect", help="summarize a capture without a browser")
    stats_parser.add_argument("input", type=Path)
    diff_parser = commands.add_parser("compare", help="compare burst penalties for the same workload")
    diff_parser.add_argument("baseline", type=Path)
    diff_parser.add_argument("candidate", type=Path)
    diff_parser.add_argument("--max-extra-ttfo-ms", type=nonnegative_float)
    diff_parser.add_argument("--max-extra-stall-ms", type=nonnegative_float)
    diff_parser.add_argument("--min-pairs", type=positive_int, default=1)
    for command in (stats_parser, diff_parser):
        command.add_argument("--window-ms", type=positive_int, default=2000, help="decode window after the burst was sent")
        command.add_argument("--json", type=Path, help="save the result as JSON")
    args = parser.parse_args()
    if args.command == "render":
        run = json.loads(args.input.read_text(encoding="utf-8"))
        html = make_report(run)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(html, encoding="utf-8")
        print(args.out.resolve())
        return 0
    if args.command in ("inspect", "compare"):
        try:
            if args.command == "inspect":
                result = inspect_run(json.loads(args.input.read_text(encoding="utf-8")), args.window_ms)
                print_inspection(result)
                status = 0
            else:
                baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
                candidate = json.loads(args.candidate.read_text(encoding="utf-8"))
                budgets = {"first_output": args.max_extra_ttfo_ms, "decode_gap": args.max_extra_stall_ms}
                result, status = compare_runs(baseline, candidate, args.window_ms, budgets, args.min_pairs)
                print_comparison(result)
            if args.json:
                write_json(args.json, result)
            return status
        except (OSError, KeyError, ValueError, TypeError) as error:
            parser.error(str(error))
    write_run(demo(args.stall_ms) if args.command == "demo" else capture(args), args.out, args.json_only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
