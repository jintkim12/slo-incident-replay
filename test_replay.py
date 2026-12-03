import json
from itertools import chain
from pathlib import Path
import random
import tempfile
import unittest

from capture import write_capture
from replay import ROOT, bucketize, encode_report, frames, lifecycle, load_rows, run

SCENARIO = json.loads((ROOT / "scenario.json").read_text())


def row(key="r", at=5, arrived=7, status=204):
    return dict(id=key, at=at, arrived=arrived, status=status)


class IngestionTests(unittest.TestCase):
    def test_half_open_window_and_inclusive_seal(self):
        buckets, audit = bucketize([row("a", 59, 180, 503), row("b", 59, 181), row("c", 60, 240)], 2, 120)
        self.assertEqual(buckets, [dict(total=1, errors=1), dict(total=1, errors=0)])
        self.assertEqual(audit["late"], 1)

    def test_retransmission_changes_neither_volume_nor_errors(self):
        buckets, audit = bucketize([row(status=503), row(arrived=9, status=503)], 1, 120)
        self.assertEqual(buckets[0], {"total": 1, "errors": 1})
        self.assertEqual(audit["duplicates"], 1)

    def test_expired_retransmission_counts_only_as_late(self):
        _, counts = bucketize([row(), row(arrived=181)], 1, 120)
        self.assertEqual((counts["late"], counts["duplicates"]), (1, 0))

    def test_conflicting_id_fails_even_after_sealing(self):
        with self.assertRaisesRegex(ValueError, "conflicting"):
            bucketize([row(), row(arrived=999, status=503)], 1, 120)

    def test_invalid_capture_fields_fail(self):
        for bad in [dict(at=-1), dict(at=60, arrived=60), dict(arrived=0), dict(status=600),
                    dict(status=302.2), dict(status=True), dict(id="")]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bucketize([{**row(), **bad}], 1, 120)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.config = {**SCENARIO, "slo": .9, "short_window": 1, "long_window": 2,
                       "burn_threshold": 1, "baseline_error_threshold": .1}

    def test_volume_weighted_exact_threshold(self):
        data = [dict(total=9, errors=0), dict(total=1, errors=1)]
        result = frames(data, self.config)
        self.assertEqual(result[0]["dual"], "warmup")
        self.assertEqual((result[1]["dual"], result[1]["long"]), ("firing", 1))
        data[0]["total"] = 99
        result = frames(data, self.config)
        self.assertEqual(result[1]["dual"], "clear")

    def test_empty_window_is_unknown_until_gap_ages_out(self):
        data = [dict(total=1, errors=0), dict(total=0, errors=0), dict(total=1, errors=1), dict(total=1, errors=1)]
        result = frames(data, self.config)
        self.assertEqual([f["dual"] for f in result], ["warmup", "unknown", "unknown", "firing"])
        self.assertIsNone(result[2]["long"])
        self.assertEqual(result[2]["short"], 10)

    def test_incident_lifecycle_holds_across_gap(self):
        data = [{"minute": i, "dual": state} for i, state in
                enumerate(["firing", "unknown", "unknown", "firing", "clear", "firing"])]
        journal = lifecycle(data, "dual", 90)
        self.assertEqual([e["action"] for e in journal],
                         ["opened", "visibility_lost", "visibility_restored", "resolved", "opened"])
        self.assertEqual([f["dual_id"] for f in data], [1, 1, 1, 1, None, 2])
        self.assertEqual(journal[0]["observed_second"], 150)


class FixtureTests(unittest.TestCase):
    def test_checked_in_trace_matches_replay_and_truth(self):
        report = run(load_rows(ROOT / "fixtures/checkout.ndjson.gz"), SCENARIO)
        self.assertEqual(encode_report(report, True).encode(), (ROOT / "report.js").read_bytes())
        counts = report["ingestion"]
        self.assertEqual(counts["rows"], counts["accepted"] + counts["duplicates"] + counts["late"])
        self.assertEqual(report["missing_minutes"], 3)
        self.assertEqual(sum(r["dual"] == "unknown" for r in report["timeline"]), 62)
        for key, expected in [("dual", [None, 240, 1440]), ("baseline", [180, 180, None])]:
            self.assertEqual(report["comparison"][key]["pages"], 2)
            self.assertEqual([x["delay_seconds"] for x in report["comparison"][key]["matches"]], expected)

    def test_shuffled_files_reconstruct_identical_decisions(self):
        records = list(load_rows(ROOT / "fixtures/checkout.ndjson.gz"))
        original = run(records, SCENARIO)
        random.Random(95).shuffle(records)
        self.assertEqual(run(records, SCENARIO), original)

    def test_loopback_capture_matches_checked_in_records(self):
        with tempfile.TemporaryDirectory() as folder:
            actual = Path(folder) / "capture.gz"
            write_capture(SCENARIO, actual)
            self.assertEqual(list(load_rows(actual)), list(load_rows(ROOT / "fixtures/checkout.ndjson.gz")))

    def test_any_future_arrivals_cannot_change_past_decision(self):
        rows = list(load_rows(ROOT / "fixtures/checkout.ndjson.gz"))
        cutoff = 97
        deadline = (cutoff + 1) * 60 + SCENARIO["grace_seconds"]
        early = [r for r in rows if r["arrived"] <= deadline]
        late = [r for r in rows if r["arrived"] > deadline]
        truncated = run(early, SCENARIO)["timeline"][:cutoff + 1]
        self.assertEqual(truncated, run(chain(early, late), SCENARIO)["timeline"][:cutoff + 1])


if __name__ == "__main__":
    unittest.main()
