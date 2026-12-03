"""Reconstruct sealed event-time buckets and compare two alert policies offline."""
import argparse
from collections import Counter
from fractions import Fraction
import gzip
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def bucketize(rows, minutes, grace):
    if minutes < 1 or grace < 0:
        raise ValueError("minutes must be positive and grace nonnegative")
    buckets = [{"total": 0, "errors": 0} for _ in range(minutes)]
    counts = Counter(rows=0, accepted=0, duplicates=0, late=0, reordered=0)
    payloads, accepted = {}, set()
    latest_event = -1
    for record in rows:
        key, at, arrived, status = (record[k] for k in ("id", "at", "arrived", "status"))
        if (not isinstance(key, str) or not key or any(type(v) is not int for v in (at, arrived, status))
                or not 0 <= at < minutes * 60 or arrived < at or not 100 <= status <= 599):
            raise ValueError(f"invalid telemetry record for {key!r}")
        if key in payloads and payloads[key] != (at, status):
            raise ValueError(f"request ID has conflicting event data: {key}")
        payloads[key] = (at, status)
        minute = at // 60
        counts["rows"] += 1
        if arrived > (minute + 1) * 60 + grace:
            counts["late"] += 1
        elif key in accepted:
            counts["duplicates"] += 1
        else:
            counts["reordered"] += int(at < latest_event)
            latest_event = max(latest_event, at)
            accepted.add(key)
            counts["accepted"] += 1
            buckets[minute]["total"] += 1
            buckets[minute]["errors"] += int(status >= 500)
    return buckets, dict(counts)


def frames(buckets, scenario):
    totals, errors, empty = [0], [0], [0]
    for bucket in buckets:
        totals.append(totals[-1] + bucket["total"])
        errors.append(errors[-1] + bucket["errors"])
        empty.append(empty[-1] + int(bucket["total"] == 0))
    budget = 1 - Fraction(str(scenario["slo"]))
    fast, slow = scenario["short_window"], scenario["long_window"]
    threshold = Fraction(str(scenario["burn_threshold"]))
    baseline = Fraction(str(scenario["baseline_error_threshold"]))
    if not (0 < budget < 1 and 0 < fast <= slow and threshold > 0 and 0 < baseline <= 1):
        raise ValueError("invalid SLO or window configuration")

    def rate(end, window):
        start = end - window
        if start < 0 or empty[end] > empty[start]:
            return None
        return Fraction(errors[end] - errors[start], totals[end] - totals[start])

    result = []
    for end in range(1, len(totals)):
        raw, short, long = (rate(end, window) for window in (1, fast, slow))
        if end < slow:
            dual = "warmup"
        elif short is None or long is None:
            dual = "unknown"
        else:
            dual = "firing" if min(short, long) >= threshold * budget else "clear"
        simple = "unknown" if raw is None else "firing" if raw >= baseline else "clear"
        result.append({
            "minute": end - 1, **buckets[end - 1],
            "short": None if short is None else round(float(short / budget), 2),
            "long": None if long is None else round(float(long / budget), 2),
            "dual": dual, "baseline": simple,
        })
    return result


def lifecycle(timeline, policy, grace):
    events, active, next_id, blind = [], None, 0, False
    for frame in timeline:
        status, minute = frame[policy], frame["minute"]
        if active is None and status == "firing":
            next_id += 1
            active = next_id
            changes = ["opened"]
        elif active is None:
            changes = []
        elif status == "unknown" and not blind:
            changes, blind = ["visibility_lost"], True
        elif status in ("clear", "firing"):
            changes = ["visibility_restored"] if blind else []
            blind = False
            if status == "clear":
                changes.append("resolved")
        else:
            changes = []
        for action in changes:
            events.append({"action": action, "minute": minute, "incident": active,
                           "observed_second": (minute + 1) * 60 + grace})
        if "resolved" in changes:
            active = None
        frame[policy + "_id"] = active
    return events


def run(rows, scenario):
    ordered = sorted(rows, key=lambda row: (row["arrived"], row["at"], row["id"]))
    buckets, counts = bucketize(ordered, scenario["minutes"], scenario["grace_seconds"])
    timeline = frames(buckets, scenario)
    events, comparison = {}, {}
    for policy in ("dual", "baseline"):
        events[policy] = lifecycle(timeline, policy, scenario["grace_seconds"])
        opens = [event for event in events[policy] if event["action"] == "opened"]
        matches = []
        for fault in scenario["faults"]:
            event = next((e for e in opens if fault["start"] <= e["minute"] < fault["stop"]), None)
            matches.append({"fault": fault["id"], "opened": event is not None,
                            "delay_seconds": None if event is None else event["observed_second"] - fault["start"] * 60})
        comparison[policy] = {"pages": len(opens), "matches": matches}
    return {"scenario": scenario, "ingestion": counts, "missing_minutes": sum(b["total"] == 0 for b in buckets),
            "timeline": timeline, "events": events, "comparison": comparison}


def load_rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as source:
        for line in source:
            if line.strip():
                yield json.loads(line)


def encode_report(report, javascript):
    if javascript:
        return "window.REPLAY = " + json.dumps(report, separators=(",", ":")) + ";\n"
    return json.dumps(report, indent=2) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "fixtures/checkout.ndjson.gz")
    parser.add_argument("--scenario", type=Path, default=ROOT / "scenario.json")
    parser.add_argument("--output", type=Path, default=ROOT / "report.js")
    args = parser.parse_args()
    report = run(load_rows(args.input), json.loads(args.scenario.read_text()))
    args.output.write_bytes(encode_report(report, args.output.suffix == ".js").encode())
    print(json.dumps({"ingestion": report["ingestion"], "comparison": report["comparison"]}, indent=2))
