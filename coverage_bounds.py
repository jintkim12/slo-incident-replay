"""Bound the burn-rate decision when an independent request counter is available."""

import argparse
from collections import Counter
from fractions import Fraction
import json
from pathlib import Path

from replay import ROOT, bucketize, load_rows


def bounded_decisions(buckets, attempted, short_window, long_window, slo, burn):
    """Resolve a page only if every possible assignment of missing statuses agrees."""
    threshold = (1 - Fraction(str(slo))) * Fraction(str(burn))
    if len(attempted) != len(buckets) or not 0 < short_window <= long_window or not 0 < threshold <= 1:
        raise ValueError("invalid windows, threshold or request-counter length")
    total, errors, missing = [0], [0], [0]
    for i, (bucket, count) in enumerate(zip(buckets, attempted)):
        if (type(count) is not int or type(bucket["errors"]) is not int or type(bucket["total"]) is not int
                or not 0 <= bucket["errors"] <= bucket["total"] <= count):
            raise ValueError(f"impossible request counts at minute {i}")
        total.append(total[-1] + count)
        errors.append(errors[-1] + bucket["errors"])
        missing.append(missing[-1] + count - bucket["total"])

    def bounds(end, width):
        start = end - width
        volume = total[end] - total[start]
        observed_errors = errors[end] - errors[start]
        unknown_statuses = missing[end] - missing[start]
        return volume, observed_errors, observed_errors + unknown_statuses

    result = []
    for end in range(1, len(total)):
        if end < long_window:
            result.append("warmup")
            continue
        ranges = [bounds(end, width) for width in (short_window, long_window)]
        if any(volume and high < volume * threshold for volume, _, high in ranges):
            result.append("clear")
        elif all(volume and low >= volume * threshold for volume, low, _ in ranges):
            result.append("firing")
        else:
            result.append("indeterminate")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "fixtures/checkout.ndjson.gz")
    parser.add_argument("--scenario", type=Path, default=ROOT / "scenario.json")
    parser.add_argument("--counts", type=Path, help="Independent JSON array of attempted requests per event minute.")
    parser.add_argument("--output", type=Path, help="Optional JSON report containing every decision.")
    args = parser.parse_args()
    scenario = json.loads(args.scenario.read_text(encoding="utf-8"))
    if args.counts:
        counts = json.loads(args.counts.read_text(encoding="utf-8"))
        source = "supplied independent request counts"
    elif args.input.resolve() == (ROOT / "fixtures/checkout.ndjson.gz").resolve() and args.scenario.resolve() == (ROOT / "scenario.json").resolve():
        counts = [scenario["requests_per_minute"]] * scenario["minutes"]
        source = "fixed attempted volume of the bundled loopback workload"
    else:
        parser.error("--counts is required for external data")
    rows = sorted(load_rows(args.input), key=lambda row: (row["arrived"], row["at"], row["id"]))
    buckets, _ = bucketize(rows, scenario["minutes"], scenario["grace_seconds"])
    decisions = bounded_decisions(buckets, counts, scenario["short_window"], scenario["long_window"],
                                  scenario["slo"], scenario["burn_threshold"])
    result = {"counter_source": source, "totals": dict(Counter(decisions)), "decisions": decisions}
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: result[key] for key in ("counter_source", "totals")}, indent=2))


if __name__ == "__main__":
    main()
