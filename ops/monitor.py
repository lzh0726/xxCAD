"""Probe the local service once, or continuously report health transitions."""

import argparse
from datetime import datetime, timezone
import json
import os
import time
import urllib.request


def probe(url, max_p95, max_queue, previous):
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=3):
            pass
        with urllib.request.urlopen(f"{url}/api/metrics", timeout=3) as response:
            metrics = json.load(response)
        alerts = []
        if metrics["p95_ms"] > max_p95:
            alerts.append("high_latency")
        if metrics["queue_depth"] > max_queue:
            alerts.append("queue_backlog")
        if metrics["errors"] > previous.get("errors", 0):
            alerts.append("errors")
        if metrics["failed"] > previous.get("failed", metrics["failed"]):
            alerts.append("failed")
        values = {k: metrics[k] for k in ("p95_ms", "queue_depth", "errors", "failed")}
        return alerts, values
    except (OSError, ValueError, KeyError, TypeError):
        return ["service_unavailable"], {}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:" + os.getenv("CAD_PORT", "8765"))
    parser.add_argument("--interval", type=int, default=0, help="Seconds between probes. 0 runs once.")
    parser.add_argument("--max-p95", type=float, default=250)
    parser.add_argument("--max-queue", type=int, default=20)
    args = parser.parse_args()
    last, previous = None, {}
    while True:
        alerts, values = probe(args.url.rstrip("/"), args.max_p95, args.max_queue, previous)
        if alerts != last:
            print(json.dumps({"time": datetime.now(timezone.utc).isoformat(),
                              "alerts": alerts, **values}), flush=True)
        if args.interval <= 0:
            raise SystemExit(int(bool(alerts)))
        last, previous = alerts, values or previous
        time.sleep(args.interval)
