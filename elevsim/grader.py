"""Metrics and comparison tables (spec section 9).

    python -m elevsim.grader runs/*.json [--csv table.csv]
"""

from __future__ import annotations

import argparse
import csv
import glob
import sys
from typing import Dict, Iterable, List, Sequence


def percentile(values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile (same as numpy's default)."""
    if not values:
        return float("nan")
    xs = sorted(values)
    pos = (len(xs) - 1) * q / 100
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _summary(prefix: str, values: List[float]) -> Dict[str, float]:
    if not values:
        nan = float("nan")
        return {f"{prefix}_mean": nan, f"{prefix}_median": nan, f"{prefix}_p95": nan, f"{prefix}_max": nan}
    return {
        f"{prefix}_mean": sum(values) / len(values),
        f"{prefix}_median": percentile(values, 50),
        f"{prefix}_p95": percentile(values, 95),
        f"{prefix}_max": max(values),
    }


def compute_metrics(result, long_wait: int = 60) -> dict:
    passengers = result.passengers
    delivered = [p for p in passengers if p["alight"] is not None]
    waits = [p["board"] - p["t"] for p in delivered]
    rides = [p["alight"] - p["board"] for p in delivered]
    journeys = [p["alight"] - p["t"] for p in delivered]
    stats = result.elevator_stats

    m = {
        "algorithm": result.algorithm,
        "scenario": result.scenario.get("name"),
        "end_reason": result.end_reason,
        "passengers": len(passengers),
        "delivered": len(delivered),
        "undelivered": len(passengers) - len(delivered),
    }
    m.update(_summary("wait", waits))
    m.update(_summary("ride", rides))
    m.update(_summary("journey", journeys))
    m["long_wait_ratio"] = (sum(w > long_wait for w in waits) / len(waits)) if waits else float("nan")
    m["makespan"] = max((p["alight"] for p in delivered), default=0)
    m["floors_travelled"] = sum(s["floors_travelled"] for s in stats)
    m["stops"] = sum(s["stops"] for s in stats)
    m["reversals"] = sum(s["reversals"] for s in stats)
    return m


TABLE_COLUMNS = [
    ("algorithm", "algorithm"), ("scenario", "scenario"), ("end", "end_reason"),
    ("delivered", "delivered"), ("undeliv", "undelivered"),
    ("wait avg", "wait_mean"), ("wait p95", "wait_p95"), ("wait max", "wait_max"),
    ("journey avg", "journey_mean"), ("journey p95", "journey_p95"),
    ("long wait", "long_wait_ratio"), ("floors", "floors_travelled"), ("stops", "stops"),
    ("reversals", "reversals"),
]


def _fmt(v) -> str:
    if isinstance(v, float):
        if v != v:
            return "-"
        return f"{v:.3f}" if abs(v) < 1 else f"{v:.1f}"
    return str(v)


def format_table(rows: Iterable[dict]) -> str:
    rows = list(rows)
    header = [h for h, _ in TABLE_COLUMNS]
    body = [[_fmt(r.get(k)) for _, k in TABLE_COLUMNS] for r in rows]
    widths = [max(len(c) for c in col) for col in zip(header, *body)]
    lines = ["  ".join(h.ljust(w) for h, w in zip(header, widths)),
             "  ".join("-" * w for w in widths)]
    for row in body:
        lines.append("  ".join(c.rjust(w) if i >= 3 else c.ljust(w) for i, (c, w) in enumerate(zip(row, widths))))
    return "\n".join(lines)


def compare(results, long_wait: int = 60) -> str:
    """Comparison table for several RunResults."""
    return format_table(r.metrics(long_wait=long_wait) for r in results)


def write_csv(rows: List[dict], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None) -> int:
    from .result import RunResult

    ap = argparse.ArgumentParser(prog="python -m elevsim.grader", description="Compare saved run results.")
    ap.add_argument("files", nargs="+", help="result files (globs allowed)")
    ap.add_argument("--csv", help="also write all metrics to this CSV file")
    ap.add_argument("--long-wait", type=int, default=60, help="long-wait threshold in ticks (default 60)")
    args = ap.parse_args(argv)

    paths = [p for pattern in args.files for p in (sorted(glob.glob(pattern)) or [pattern])]
    rows = [RunResult.load(p).metrics(long_wait=args.long_wait) for p in paths]
    print(format_table(rows))
    if args.csv:
        write_csv(rows, args.csv)
        print(f"\nwrote {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
