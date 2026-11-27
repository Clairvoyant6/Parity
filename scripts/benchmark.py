"""Measure local API latency with a disposable database and a generated 10,000 × 20 input."""
import argparse
import json
import math
import os
import platform
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
COLUMNS = [f"f{i}" for i in range(18)]
CONFIG = {"mode": "baseline", "outcome_column": "label", "positive_label": "1", "sensitive_columns": ["region"],
          "feature_columns": COLUMNS, "event_name": "Selected"}


def body():
    lines = [",".join(["label", "region", *COLUMNS])]
    for index in range(10_000):
        features = [str((index * (j + 3)) % 137) for j in range(18)]
        lines.append(",".join([str(index % 2), "East" if index % 4 < 2 else "West", *features]))
    return "\n".join(lines).encode()


def milliseconds(start):
    return round((time.perf_counter() - start) * 1000, 2)


def percentile(items, percent):
    ordered = sorted(items)
    return ordered[math.ceil(len(ordered) * percent) - 1] if ordered else None


def summarize(items):
    return {"n": len(items), "p50_ms": percentile(items, .5), "p95_ms": percentile(items, .95)}


def wait_for_server(client, process, timeout=30):
    start = time.perf_counter()
    while milliseconds(start) < timeout * 1000:
        if process.poll() is not None:
            raise RuntimeError("The local benchmark server exited.")
        try:
            client.get("/api/health").raise_for_status()
            return milliseconds(start)
        except httpx.HTTPError:
            time.sleep(.2)
    raise RuntimeError("The benchmark server did not become ready.")


def benchmark(client, trials, output):
    sample = body()
    file = {"file": ("workload.csv", sample, "text/csv")}

    def task(_index):
        start = time.perf_counter()
        submitted = client.post("/api/analysis-jobs", files=file, data={"configuration": json.dumps(CONFIG)},
                                headers={"Idempotency-Key": uuid4().hex}).raise_for_status().json()
        enqueue = milliseconds(start)
        statuses = []
        until = time.perf_counter() + 60
        while time.perf_counter() < until:
            stamp = time.perf_counter()
            job = client.get("/api/analysis-jobs/" + submitted["job_id"]).raise_for_status().json()
            statuses.append(milliseconds(stamp))
            if job["state"] == "succeeded":
                return {"enqueue_ms": enqueue, "wall_ms": milliseconds(start), "status_ms": statuses,
                        "analysis_id": job["analysis_id"], "stages": job.get("timings") or {}}
            if job["state"] in {"failed", "cancelled"}:
                raise RuntimeError(f"Benchmark job terminated unexpectedly: {job.get('error')}")
            time.sleep(.06)
        raise TimeoutError("Benchmark job did not finish.")

    cold = task(0)
    preview_data = b"label,region,notes\n" + (b"1,East," + b"x" * 1023 + b"\n") * 1017
    preview = []
    for _ in range(trials):
        start = time.perf_counter()
        client.post("/api/preview", files={"file": ("preview.csv", preview_data, "text/csv")}).raise_for_status()
        preview.append(milliseconds(start))
    measurements = {}
    for concurrency in (1, 3):
        health, results = [], []
        finished = Event()

        def heartbeat():
            while not finished.is_set():
                start = time.perf_counter()
                client.get("/api/health").raise_for_status()
                health.append(milliseconds(start))
                finished.wait(.05)

        with ThreadPoolExecutor(max_workers=concurrency + 1) as callers:
            monitor = callers.submit(heartbeat)
            try:
                for start in range(0, trials, concurrency):
                    results.extend(callers.map(task, range(start, min(trials, start + concurrency))))
            finally:
                finished.set()
            monitor.result()
        if len({item["analysis_id"] for item in results}) != trials:
            raise RuntimeError("Multiple jobs reused a final ID.")
        measurements[str(concurrency)] = {
            "health": summarize(health), "status": summarize([ms for result in results for ms in result["status_ms"]]),
            "enqueue": summarize([result["enqueue_ms"] for result in results]),
            "completion": summarize([result["wall_ms"] for result in results]),
            "queue": summarize([result["stages"]["queue_ms"] for result in results]),
            "peak_worker_memory_mib": max((result["stages"].get("peak_process_memory_kib") or 0) / 1024 for result in results),
        }

    golden_cfg = {"mode": "decisions", "outcome_column": "label", "prediction_column": "decision",
                  "positive_label": "1", "decision_positive_label": "1", "event_name": "Referred for review",
                  "event_direction": "adverse", "sensitive_columns": ["region"]}
    example = ROOT / "docs" / "examples" / "golden-decisions.csv"
    audit = client.post("/api/analyze", files={"file": (example.name, example.read_bytes(), "text/csv")},
                        data={"configuration": json.dumps(golden_cfg)}).raise_for_status().json()
    for format in ("pdf", "json"):
        report = client.get(f"/api/analyses/{audit['analysis_id']}/report?format={format}").raise_for_status()
        (output / f"golden-audit.{format}").write_bytes(report.content)
    return {"input_bytes": len(sample), "preview_bytes": len(preview_data), "preview": summarize(preview),
            "cold_job_wall_ms": cold["wall_ms"], "concurrent_submissions": measurements}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=30)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be positive")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="parity-benchmark-", ignore_cleanup_errors=True) as tmp:
        with socket.socket() as candidate:
            candidate.bind(("127.0.0.1", 0))
            port = candidate.getsockname()[1]
        env = {**os.environ, "DATABASE_URL": f"sqlite:///{Path(tmp) / 'bench.db'}",
               "PARITY_ENABLE_GROQ": "false", "PARITY_ENABLE_SHAP": "false", "PYTHONDONTWRITEBYTECODE": "1"}
        command = [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"]
        with (output / "server.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(command, cwd=ROOT / "backend", env=env, stdout=log, stderr=log)
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=15, trust_env=False) as client:
                    startup = wait_for_server(client, process, timeout=60)
                    evidence = benchmark(client, args.trials, output)
                    identity = {"platform": platform.platform(), "machine": platform.machine(), "processor": platform.processor(),
                                "logical_cpus": os.cpu_count(), "python": platform.python_version(), "server_cold_ms": startup}
                    data = json.dumps({"machine": identity, **evidence}, indent=2)
                    (output / "benchmark.json").write_text(data + "\n", encoding="utf-8")
                    print(data)
            finally:
                if os.name == "nt" and process.poll() is None:
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
                elif process.poll() is None:
                    process.terminate()
                process.wait(timeout=20)


if __name__ == "__main__":
    main()
