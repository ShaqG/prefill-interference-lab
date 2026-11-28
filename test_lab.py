from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import json
import subprocess
import sys
import time
import unittest

import lab
from analysis import compare_runs, decode_gap, inspect_run
from report import summarize


class ChatEndpoint(BaseHTTPRequestHandler):
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/v1/chat/completions" or not payload.get("stream"):
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(b': heartbeat\n\ndata: {"choices":[{"delta":{"role":"assistant"}}]}\n\n')
        self.wfile.flush()
        time.sleep(0.01)
        self.wfile.write(b'data: {"choices":[{"delta":{"reasoning_content":"private trace"}}]}\n\n')
        self.wfile.flush()
        time.sleep(0.01)
        self.wfile.write(b'data: {"choices":[{"delta":{"content":"private answer"}}]}\n\n')
        self.wfile.write(b'data: {"choices":[],"usage":{"prompt_tokens":19,"completion_tokens":8}}\n\n')
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


class LabTests(unittest.TestCase):
    def test_sse_ignores_comment_and_collects_data_lines(self):
        events = lab.sse_events([b": ping\r\n", b"data: one\r\n", b"data: two\r\n", b"\r\n"])
        self.assertEqual(list(events), ["one\ntwo"])

    def test_failed_stream_excluded_from_percentiles(self):
        complete = {"status": "ok", "started_ms": 100, "first_output_ms": 140}
        failed = {"status": "timeout", "started_ms": 100, "first_output_ms": 500}
        self.assertEqual(summarize([complete, failed]), {
            "total": 2, "complete": 1, "with_output": 2, "median": 40, "p95": 40,
        })
        self.assertIsNone(summarize([failed])["p95"])

    def test_capture_cli_and_reports(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), ChatEndpoint) as server, TemporaryDirectory() as directory:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            out = Path(directory)
            try:
                result = subprocess.run([
                    sys.executable, str(Path(lab.__file__)), "capture",
                    "--base-url", f"http://127.0.0.1:{server.server_port}/v1", "--model", "mock",
                    "--shorts", "3", "--interval-ms", "30", "--burst-at-ms", "30", "--longs", "1",
                    "--long-repeats", "2", "--cooldown", "0", "--out", str(out),
                ], capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            finally:
                server.shutdown()
                worker.join()
            raw = (out / "run.json").read_text(encoding="utf-8")
            run = json.loads(raw)
            report = (out / "report.html").read_text(encoding="utf-8")
            self.assertEqual([len(run["trials"][name]) for name in ("control", "mixed")], [3, 4])
            for requests in run["trials"].values():
                self.assertEqual([record["scheduled_ms"] for record in requests if record["kind"] == "short"], [0, 30, 60])
                for record in requests:
                    self.assertEqual(record["status"], "ok")
                    self.assertEqual(record["completion_tokens"], 8)
                    self.assertLess(record["first_output_ms"], record["first_text_ms"])
                    self.assertEqual(record["text_events_ms"], [record["first_text_ms"]])
            self.assertNotIn("private", raw + report)
            self.assertNotIn("127.0.0.1", raw + report)
            self.assertIn("Live endpoint · mock", report)

    def test_decode_gap_uses_output_on_both_sides_and_ignores_late_stalls(self):
        request = {"status": "ok", "text_events_ms": [4, 8, 20, 25, 70, 150]}
        self.assertEqual(decode_gap(request, 10, 10), 12)
        self.assertEqual(decode_gap(request, 10, 20), 45)
        self.assertIsNone(decode_gap(request, 4, 10))
        self.assertIsNone(decode_gap({**request, "status": "timeout"}, 10, 20))

    def test_compare_stall_gate_and_coverage(self):
        baseline, candidate = lab.demo(100), lab.demo(400)
        budgets = {"decode_gap": 200}
        result, code = compare_runs(baseline, candidate, 2000, budgets, 1)
        self.assertEqual(code, 1)
        self.assertEqual(result["metrics"]["decode_gap"]["change_ms"], 300)
        _, code = compare_runs(baseline, candidate, 2000, {"decode_gap": 300}, 1)
        self.assertEqual(code, 0)
        candidate["trials"]["mixed"][0]["status"] = "timeout"
        result, code = compare_runs(baseline, candidate, 2000, budgets, 1)
        self.assertEqual(code, 2)
        self.assertEqual(result["metrics"]["decode_gap"]["verdict"], "insufficient_coverage")

    def test_legacy_captures_keep_first_output_analysis(self):
        run = lab.demo()
        for requests in run["trials"].values():
            for request in requests:
                request.pop("text_events_ms")
        result = inspect_run(run, 2000)
        self.assertEqual(result["metrics"]["first_output"]["samples"], 10)
        self.assertEqual(result["metrics"]["decode_gap"]["samples"], 0)
        _, code = compare_runs(run, run, 2000, {"decode_gap": 100}, 1)
        self.assertEqual(code, 2)

    def test_compare_rejects_different_workload(self):
        baseline, candidate = lab.demo(), lab.demo()
        candidate["settings"]["longs"] = 3
        with self.assertRaisesRegex(ValueError, "different workloads"):
            compare_runs(baseline, candidate, 2000, {}, 1)


if __name__ == "__main__":
    unittest.main()
