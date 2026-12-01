#!/usr/bin/env python3
"""Summarize one Lab 06 trial from client JSONL and 1 s engine stats.

"Good" means the request completed and its first token met the class SLO
(short <= 1.0 s, long <= 5.0 s). Phases use each request's scheduled send time.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

SLO_TTFT_S = {"short": 1.0, "long": 5.0}
BURST_AT_S, BURST_END_S, DURATION_S = 20.0, 35.0, 90.0
PHASES = {
    "before": (0.0, BURST_AT_S),
    "burst": (BURST_AT_S, BURST_END_S),
    "after": (BURST_END_S, DURATION_S),
}
WINDOW_S = 5.0


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(p / 100 * len(ordered)))], 3)


def good(r: dict) -> bool:
    return (
        r["outcome"] == "ok"
        and r["ttft_s"] is not None
        and r["ttft_s"] <= SLO_TTFT_S[r["kind"]]
    )


def describe(rows: list[dict]) -> dict:
    n = len(rows)
    outcomes: dict[str, int] = {}
    for r in rows:
        outcomes[r["outcome"]] = outcomes.get(r["outcome"], 0) + 1
    ttfts = [r["ttft_s"] for r in rows if r["ttft_s"] is not None]
    return {
        "requests": n,
        "good": sum(good(r) for r in rows),
        "good_pct": round(100 * sum(good(r) for r in rows) / n, 2) if n else None,
        "outcomes": dict(sorted(outcomes.items())),
        "ttft_p50_s": pct(ttfts, 50),
        "ttft_p99_s": pct(ttfts, 99),
    }


def recovery(short: list[dict]) -> float | None:
    """Seconds after the burst until a 5 s window of short requests is >= 90% good."""
    t = BURST_END_S
    while t + WINDOW_S <= DURATION_S:
        window = [r for r in short if t <= r["sched_s"] < t + WINDOW_S]
        if window and sum(good(r) for r in window) / len(window) >= 0.9:
            return round(t - BURST_END_S, 1)
        t += 1.0
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", required=True)
    ap.add_argument("--run", type=int, required=True)
    ap.add_argument("--client", type=Path, required=True)
    ap.add_argument("--stats", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    lines = [json.loads(x) for x in args.client.read_text().splitlines() if x.strip()]
    header, rows = lines[0], lines[1:]
    if len(rows) != header["requests"]:
        raise SystemExit(f"client logged {len(rows)} of {header['requests']} requests")
    stats = [json.loads(x) for x in args.stats.read_text().splitlines() if x.strip()]
    engine = [s["engine"] for s in stats if s.get("engine")]
    last = engine[-1]

    by_kind = {k: [r for r in rows if r["kind"] == k] for k in ("short", "long")}
    phases = {
        name: {
            k: describe([r for r in by_kind[k] if lo <= r["sched_s"] < hi])
            for k in by_kind
        }
        for name, (lo, hi) in PHASES.items()
    }
    generated = last["tokens_delivered_total"] + last["tokens_wasted_total"]
    summary = {
        "policy": args.policy,
        "run": args.run,
        "seed": header["seed"],
        "requests": len(rows),
        "long_requests": header["long"],
        "max_late_send_s": max(r["late_s"] for r in rows),
        "overall": {k: describe(v) for k, v in by_kind.items()},
        "phases": phases,
        "short_recovery_s_after_burst": recovery(by_kind["short"]),
        "engine": {
            "admitted": last["admitted_total"],
            "rejected_429": last["rejected_429_total"],
            "completed": last["completed_total"],
            "dropped_in_queue": last["dropped_in_queue_total"],
            "cancelled_running": last["cancelled_running_total"],
            "tokens_delivered": last["tokens_delivered_total"],
            "tokens_wasted": last["tokens_wasted_total"],
            "wasted_pct": round(100 * last["tokens_wasted_total"] / generated, 2)
            if generated
            else None,
            "max_queued": max(s["queued"] for s in engine),
            "max_predicted_wait_s": max(s["predicted_wait_s"] for s in engine),
            "stats_samples": len(engine),
        },
    }
    args.out.write_text(json.dumps(summary, indent=2) + "\n")
    o, e = summary["overall"], summary["engine"]
    print(
        f"[lab06] {args.policy} run{args.run}: short good {o['short']['good_pct']}% "
        f"(ttft p50 {o['short']['ttft_p50_s']}s p99 {o['short']['ttft_p99_s']}s), "
        f"long good {o['long']['good_pct']}%, "
        f"recovery {summary['short_recovery_s_after_burst']}s, "
        f"429={e['rejected_429']} wasted={e['wasted_pct']}% max_queue={e['max_queued']}"
    )


if __name__ == "__main__":
    main()
