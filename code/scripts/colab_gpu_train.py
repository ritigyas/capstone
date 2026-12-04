"""Run Prithvi training in Google Colab and save verifiable GPU-use evidence.

Example (from the repository's ``code`` directory):
    python scripts/colab_gpu_train.py --epochs 10

The script starts the existing trainer on CUDA, samples ``nvidia-smi`` while it
runs, and writes a JSON report, CSV utilization log, console log, and Markdown
summary under ``outputs/colab_gpu_runs/<run_id>/``.  These files document the
actual runtime assigned to the notebook; they do not claim a Colab subscription
tier, which is only visible in the Google account/billing interface.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import platform
import subprocess
import sys
import threading
import time
from pathlib import Path

import torch


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def nvidia_smi(fields: str) -> list[str]:
    """Return CSV lines from nvidia-smi, or an empty list when unavailable."""
    command = [
        "nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def gpu_metadata() -> dict:
    metadata = {
        "torch_version": torch.__version__,
        "torch_cuda_version": torch.version.cuda,
        "cuda_available": torch.cuda.is_available(),
    }
    if torch.cuda.is_available():
        metadata.update({
            "gpu_name": torch.cuda.get_device_name(0),
            "gpu_count": torch.cuda.device_count(),
            "compute_capability": list(torch.cuda.get_device_capability(0)),
            "total_memory_bytes": torch.cuda.get_device_properties(0).total_memory,
        })
    rows = nvidia_smi("name,driver_version,memory.total")
    if rows:
        metadata["nvidia_smi"] = rows
    return metadata


def sample_gpu(stop_event: threading.Event, rows: list[dict], interval_s: float) -> None:
    fields = "timestamp,name,utilization.gpu,utilization.memory,memory.used,memory.total,power.draw"
    while not stop_event.is_set():
        for line in nvidia_smi(fields):
            values = [value.strip() for value in line.split(",")]
            if len(values) == 7:
                rows.append(dict(zip((
                    "timestamp", "gpu_name", "gpu_utilization_percent",
                    "memory_utilization_percent", "memory_used_mib",
                    "memory_total_mib", "power_draw_w",
                ), values)))
        stop_event.wait(interval_s)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Colab CUDA training launcher with GPU-use evidence")
    parser.add_argument("--config", default="configs/prithvi_sen2_flood.yaml")
    parser.add_argument("--epochs", type=int, default=None, help="Optional short-run or training override")
    parser.add_argument("--lr", type=float, default=None)
    parser.add_argument("--resume", default=None)
    parser.add_argument("--sample-data", action="store_true")
    parser.add_argument("--sample-interval", type=float, default=10.0,
                        help="Seconds between nvidia-smi samples")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not torch.cuda.is_available():
        print("No CUDA GPU is visible. In Colab choose Runtime > Change runtime type > GPU, then reconnect.")
        return 2

    run_id = dt.datetime.now().strftime("%Y%m%dT%H%M%SZ")
    run_dir = PROJECT_ROOT / "outputs" / "colab_gpu_runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    report = {
        "run_id": run_id,
        "started_at_utc": utc_now(),
        "host": platform.node(),
        "platform": platform.platform(),
        "python_version": sys.version,
        "gpu": gpu_metadata(),
        "command": None,
        "exit_code": None,
        "ended_at_utc": None,
        "evidence_note": (
            "This report records the GPU made available to this runtime and sampled "
            "utilization during training. It cannot verify the user's Colab plan."
        ),
    }

    command = [sys.executable, "scripts/train_prithvi.py", "--config", args.config, "--device", "cuda"]
    if args.epochs is not None:
        command += ["--epochs", str(args.epochs)]
    if args.lr is not None:
        command += ["--lr", str(args.lr)]
    if args.resume:
        command += ["--resume", args.resume]
    if args.sample_data:
        command.append("--sample_data")
    report["command"] = command

    samples: list[dict] = []
    stop_event = threading.Event()
    sampler = threading.Thread(target=sample_gpu, args=(stop_event, samples, args.sample_interval), daemon=True)
    sampler.start()

    log_path = run_dir / "training_console.log"
    print("GPU:", report["gpu"].get("gpu_name", "unknown"))
    print("Evidence folder:", run_dir)
    try:
        with log_path.open("w", encoding="utf-8") as log_file:
            process = subprocess.Popen(
                command, cwd=PROJECT_ROOT, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, bufsize=1,
            )
            assert process.stdout is not None
            for line in process.stdout:
                print(line, end="")
                log_file.write(line)
            report["exit_code"] = process.wait()
    finally:
        stop_event.set()
        sampler.join(timeout=args.sample_interval + 2)
        report["ended_at_utc"] = utc_now()

    sample_path = run_dir / "gpu_utilization.csv"
    columns = ["timestamp", "gpu_name", "gpu_utilization_percent", "memory_utilization_percent",
               "memory_used_mib", "memory_total_mib", "power_draw_w"]
    with sample_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(samples)

    numeric_utilization = [float(row["gpu_utilization_percent"]) for row in samples if row["gpu_utilization_percent"] not in {"N/A", "[N/A]"}]
    numeric_memory = [float(row["memory_used_mib"]) for row in samples if row["memory_used_mib"] not in {"N/A", "[N/A]"}]
    report["sampling"] = {
        "sample_count": len(samples),
        "max_gpu_utilization_percent": max(numeric_utilization, default=None),
        "average_gpu_utilization_percent": round(sum(numeric_utilization) / len(numeric_utilization), 2) if numeric_utilization else None,
        "peak_memory_used_mib": max(numeric_memory, default=None),
    }

    report_path = run_dir / "gpu_training_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    summary = (
        "# Google Colab GPU Training Evidence\n\n"
        f"- Run ID: `{run_id}`\n"
        f"- GPU detected by PyTorch: `{report['gpu'].get('gpu_name', 'unknown')}`\n"
        f"- CUDA available: `{report['gpu']['cuda_available']}`\n"
        f"- Started (UTC): `{report['started_at_utc']}`\n"
        f"- Ended (UTC): `{report['ended_at_utc']}`\n"
        f"- Training exit code: `{report['exit_code']}`\n"
        f"- GPU samples: `{report['sampling']['sample_count']}`\n"
        f"- Peak GPU utilization: `{report['sampling']['max_gpu_utilization_percent']}`%\n"
        f"- Peak GPU memory: `{report['sampling']['peak_memory_used_mib']}` MiB\n\n"
        "The accompanying `gpu_utilization.csv`, `gpu_training_report.json`, and "
        "`training_console.log` are generated from this actual run. The Colab plan "
        "tier should be documented separately with an account/billing screenshot.\n"
    )
    (run_dir / "README.md").write_text(summary, encoding="utf-8")
    print(f"\nSaved evidence report: {report_path}")
    return int(report["exit_code"] or 0)


if __name__ == "__main__":
    raise SystemExit(main())
