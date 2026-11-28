"""Render a self-contained report from a capture."""

from html import escape
import math
from statistics import median


def milliseconds(value):
    return "—" if value is None else f"{value:,.0f} ms"


def latency(request):
    first = request["first_output_ms"]
    return None if first is None else first - request["started_ms"]


def summarize(requests):
    values = sorted(latency(request) for request in requests if request["status"] == "ok")
    return {
        "total": len(requests),
        "complete": len(values),
        "with_output": sum(latency(request) is not None for request in requests),
        "median": median(values) if values else None,
        "p95": values[math.ceil(0.95 * len(values)) - 1] if values else None,
    }


def metric(title, control, mixed):
    difference = "—"
    if control is not None and mixed is not None:
        difference = f"{mixed - control:+,.0f} ms"
    return f"""
      <div class="card"><h3>{title}</h3>
        <strong>{difference}</strong><div class="comparison">{milliseconds(control)} → {milliseconds(mixed)}</div>
      </div>"""


def track(request, extent):
    start = request["started_ms"]
    first = request["first_output_ms"]
    end = request["ended_ms"]
    text = request["first_text_ms"]
    percent = lambda value: f"{100 * value / extent:.3f}%"
    waiting = end if first is None else first
    hint = escape(f"{request['kind']} · {request['status']} · sent {milliseconds(start)} · "
                  f"first output {milliseconds(first)} · first text {milliseconds(text)} · end {milliseconds(end)}", quote=True)
    row_class = request["kind"] + (" failed" if request["status"] != "ok" else "")
    stream = ""
    if first is not None:
        stream = f'<span class="stream" style="left:{percent(first)};width:{percent(end - first)}"></span>'
    marker = "" if text is None else f'<span class="text-marker" style="left:{percent(text)}"></span>'
    return f"""
        <div class="row {row_class}" title="{hint}">
          <span class="id">{escape(request['id'])}</span>
          <div class="track"><span class="wait" style="left:{percent(start)};width:{percent(waiting - start)}"></span>{stream}{marker}</div>
          <span class="row-time">{milliseconds(latency(request))}{' *' if request['status'] != 'ok' else ''}</span>
        </div>"""


def trial_panel(requests, title, subtitle, extent):
    rows = "".join(track(request, extent) for request in sorted(requests, key=lambda item: (item["kind"] != "short", item["id"])))
    ticks = "".join(f'<span>{extent * fraction / 1000:.1f}s</span>' for fraction in (0, 0.25, 0.5, 0.75, 1))
    return f"""
      <section class="panel">
        <h3>{title}</h3><p>{subtitle}</p>
        <div class="axis" aria-hidden="true">{ticks}</div>
        {rows}
      </section>"""


def detail_table(trials):
    rows = []
    for trial, requests in trials.items():
        for request in requests:
            tokens = " / ".join("—" if request[key] is None else str(request[key])
                                for key in ("prompt_tokens", "completion_tokens"))
            values = [trial, request["id"], request["status"], milliseconds(request["scheduled_ms"]),
                      milliseconds(request["started_ms"]), milliseconds(latency(request)),
                      milliseconds(request["first_text_ms"]), milliseconds(request["ended_ms"]), tokens]
            rows.append("<tr>" + "".join(f"<td>{escape(value)}</td>" for value in values) + "</tr>")
    return "".join(rows)


STYLE = """
  :root {color-scheme:dark;--bg:#10141c;--panel:#181f2b;--edge:#303b50;--text:#edf4ff;
    --muted:#a9b8ce;--wait:#6b9cff;--stream:#2dd9b4;--burst:#f6bb69}
  * {box-sizing:border-box}
  body {margin:0;background:var(--bg);color:var(--text);font:16px/1.55 system-ui,sans-serif}
  main {width:min(1280px,100%);margin:auto;padding:clamp(16px,4vw,50px)}
  header {border-bottom:1px solid var(--edge);padding-bottom:22px;margin-bottom:24px}
  h1,h2,h3,p {margin:0}
  h1 {font-size:clamp(2rem,5vw,4rem);letter-spacing:-.055em;line-height:1.05;margin:9px 0 12px}
  h2 {font-size:1.35rem}
  h3 {font-size:1rem}
  p {color:var(--muted);max-width:76ch}
  .source {color:var(--burst);font-weight:700;font-size:.85rem}
  .cards,.panels {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin:12px 0}
  .card,.panel,details {border:1px solid var(--edge);background:var(--panel);border-radius:12px;padding:16px}
  .card strong {display:block;font-size:2rem;line-height:1.25;letter-spacing:-.04em}
  .comparison,.row-time,.axis,.id,td {font-variant-numeric:tabular-nums}
  .comparison,.legend,.coverage,.axis,.row-time {color:var(--muted);font-size:.82rem}
  .coverage {margin-bottom:22px}
  .legend {display:flex;flex-wrap:wrap;gap:4px 16px;margin-top:6px}
  .legend span::before {content:'';display:inline-block;width:.65em;height:.65em;border-radius:2px;
    background:var(--mark);margin-right:6px}
  .panel p {font-size:.86rem;margin:2px 0 14px}
  .row,.axis {display:grid;grid-template-columns:2rem minmax(0,1fr) 5rem;gap:8px;align-items:center}
  .row {min-height:24px}
  .axis {display:flex;justify-content:space-between;margin:0 calc(5rem + 8px) 4px calc(2rem + 8px)}
  .id,.row-time {font-size:.75rem;white-space:nowrap}
  .row-time {text-align:right}
  .track {height:14px;position:relative;border-radius:3px;background:#222d3e}
  .track::before {position:absolute;content:'';inset:0;background:repeating-linear-gradient(to right,
    transparent 0 calc(25% - 1px),#3b4861 calc(25% - 1px) 25%)}
  .track::after {position:absolute;content:'';inset:0 auto 0 var(--burst-pos);border-left:1px dashed var(--burst);opacity:.85}
  .track span {position:absolute;height:8px;top:3px;min-width:1px;border-radius:2px}
  .track .wait {background:var(--wait)}
  .track .stream {background:var(--stream)}
  .track .text-marker {background:white;width:2px;height:12px;top:1px;z-index:1}
  .long .wait {background:var(--burst)}
  .long .id,.failed .row-time {color:var(--burst)}
  .note {margin:14px 0 18px;font-size:.88rem}
  summary {cursor:pointer;font-weight:700}
  .scroll {overflow:auto;margin-top:12px}
  table {border-collapse:collapse;width:100%;font-size:.8rem;white-space:nowrap}
  caption {text-align:left;color:var(--muted);margin-bottom:6px}
  th,td {padding:6px 10px;text-align:left;border-bottom:1px solid var(--edge)}
  @media(max-width:850px) {.panels {grid-template-columns:1fr}}
  @media(max-width:430px) {.panel,.card,details {padding:10px}.row,.axis {gap:4px}.axis {margin-left:calc(2rem + 4px);margin-right:calc(5rem + 4px)}}
"""


def make_report(run):
    burst = run["burst_at_ms"]
    trials = run["trials"]
    totals = {}
    for trial in ("control", "mixed"):
        window = [request for request in trials[trial] if request["kind"] == "short" and request["scheduled_ms"] >= burst]
        totals[trial] = summarize(window)
    control, mixed = totals["control"], totals["mixed"]
    final_time = max(request["ended_ms"] for requests in trials.values() for request in requests)
    extent = 1000 * math.ceil(max(burst, final_time) / 1000)
    source = "Simulated example" if run["source"] == "demo" else f"Live endpoint · {escape(run['model'])}"
    order = " first, then ".join(escape(trial) for trial in run["order"])
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Prefill Interference Lab</title><style>{STYLE}</style></head>
<body><main style="--burst-pos:{100 * burst / extent:.3f}%">
  <header><div class="source">{source}</div><h1>Prefill Interference Lab</h1>
    <p>How long do short requests wait when long prompts arrive on the same inference server?</p></header>
  <h2>Short requests scheduled from {burst / 1000:g}s onward</h2>
  <div class="cards">
    {metric('Median time to first output', control['median'], mixed['median'])}
    {metric('P95 time to first output', control['p95'], mixed['p95'])}
  </div>
  <p class="coverage">Control: {control['complete']}/{control['total']} completed, {control['with_output']} yielded output.
    Mixed: {mixed['complete']}/{mixed['total']} completed, {mixed['with_output']} yielded output.
    Trial order: {order}.</p>
  <h2>Request timeline</h2><div class="legend" aria-label="Timeline legend">
    <span style="--mark:var(--wait)">Waiting for first output</span><span style="--mark:var(--stream)">Streaming</span>
    <span style="--mark:white">First answer text</span><span style="--mark:var(--burst)">Long prompt / burst time</span>
  </div>
  <div class="panels">
    {trial_panel(trials['control'], 'Control', 'Short requests at fixed intervals.', extent)}
    {trial_panel(trials['mixed'], 'Mixed', 'Same short-request schedule with a long-prompt burst.', extent)}
  </div>
  <p class="note">Time to first output is measured at the client and includes the first reasoning or answer fragment.
    The summary uses completed streams. P95 uses the nearest rank and is sensitive to small samples.
    Asterisks mark requests that did not complete successfully.</p>
  <details><summary>Request details</summary><div class="scroll"><table>
    <caption>Times are relative to each trial start. First output is elapsed time since send.</caption>
    <thead><tr><th>Trial</th><th>ID</th><th>Status</th><th>Scheduled</th><th>Sent</th><th>First output</th>
    <th>First answer text</th><th>End</th><th>Input / output tokens</th></tr></thead>
    <tbody>{detail_table(trials)}</tbody>
  </table></div></details>
</main></body></html>
"""
