"""Analyze time-stamped service metrics and export Tableau-ready monitoring data."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

LIMITS = {"cpu_pct": 80, "memory_pct": 85, "latency_ms": 250, "error_pct": 5}
COLUMNS = ["timestamp", "service", *LIMITS]


def run(source, destination):
    destination.mkdir(parents=True, exist_ok=True)
    raw = pd.read_csv(source)
    missing = set(COLUMNS) - set(raw.columns)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")
    frame = raw[COLUMNS].copy()
    frame["timestamp"] = pd.to_datetime(frame.timestamp, errors="coerce", utc=True)
    frame["service"] = frame.service.astype("string").str.strip().replace("", pd.NA)
    for metric in LIMITS:
        frame[metric] = pd.to_numeric(frame[metric], errors="coerce")
    valid = frame.notna().all(axis=1) & frame.latency_ms.ge(0)
    for metric in ["cpu_pct", "memory_pct", "error_pct"]:
        valid &= frame[metric].between(0, 100)
    data = frame.loc[valid].drop_duplicates(["timestamp", "service"]).sort_values("timestamp").copy()
    if data.empty:
        raise ValueError("No valid readings")
    for metric, threshold in LIMITS.items():
        data[f"{metric}_breach"] = data[metric].ge(threshold)
    flags = [f"{metric}_breach" for metric in LIMITS]
    data["breach_count"] = data[flags].sum(axis=1)
    data["status"] = data.breach_count.map(lambda count: "Critical" if count >= 2 else "Warning" if count else "Normal")
    data["hour"] = data.timestamp.dt.floor("h")
    data.to_csv(destination / "tableau_readings.csv", index=False)
    alerts = data[data.breach_count > 0]
    alerts.to_csv(destination / "alerts.csv", index=False)
    hourly = data.groupby(["hour", "service"], as_index=False).agg(
        readings=("timestamp", "count"), cpu_avg=("cpu_pct", "mean"), memory_avg=("memory_pct", "mean"), latency_avg=("latency_ms", "mean"), error_avg=("error_pct", "mean"), breaches=("breach_count", "sum"))
    hourly.to_csv(destination / "hourly_metrics.csv", index=False)
    summary = {"input_rows": len(raw), "valid_readings": len(data), "discarded_rows": len(raw) - len(data), "alert_readings": len(alerts), "critical_readings": int(data.status.eq("Critical").sum()), "thresholds": LIMITS}
    (destination / "summary.json").write_text(json.dumps(summary, indent=2))
    fig, axes = plt.subplots(2, 2, figsize=(12, 7))
    for ax, (metric, limit) in zip(axes.flat, LIMITS.items()):
        for service, group in data.groupby("service"):
            ax.plot(group.timestamp, group[metric], marker="o", label=service)
        ax.axhline(limit, color="#c24b4b", linestyle="--", label="Alert threshold")
        ax.set_title(metric.replace("_", " ").upper())
        ax.tick_params(axis="x", rotation=25, labelsize=8)
    axes[0, 0].legend(fontsize=8)
    fig.suptitle("Service health monitoring | Synthetic readings")
    fig.tight_layout()
    fig.savefig(destination / "monitoring_dashboard.png", dpi=140)
    plt.close(fig)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/metrics.csv"))
    parser.add_argument("--output", type=Path, default=Path("outputs"))
    args = parser.parse_args()
    print(json.dumps(run(args.input, args.output), indent=2))
