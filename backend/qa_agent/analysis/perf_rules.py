"""Latency maths for the performance tester. Pure functions."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class LatencyStats:
    n: int
    min_ms: int
    median_ms: int
    p95_ms: int
    max_ms: int


def percentile(sorted_values: list[int], pct: float) -> int:
    """Nearest-rank percentile (honest for small samples: p95 of 5 is the slowest)."""
    rank = max(1, math.ceil(pct / 100 * len(sorted_values)))
    return sorted_values[rank - 1]


def latency_stats(samples_ms: list[int]) -> LatencyStats:
    ordered = sorted(samples_ms)
    return LatencyStats(
        n=len(ordered),
        min_ms=ordered[0],
        median_ms=percentile(ordered, 50),
        p95_ms=percentile(ordered, 95),
        max_ms=ordered[-1],
    )
