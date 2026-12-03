# SLO incident replay

Two alert policies each opened two incidents on the same checkout workload. A one-minute threshold paged for a brief retry burst and missed a 42-minute degradation. A multi-window error-budget policy caught both sustained faults. The replay shows which requests counted and when a responder could first have seen each page.

**[Open the interactive replay](https://jintkim12.github.io/slo-incident-replay/)** · [Inspect the fixture](scenario.json) · [Read the alert engine](replay.py)

[![Interactive SLO incident replay showing the checkout dependency failure](preview.png)](https://jintkim12.github.io/slo-incident-replay/)

## Replay the decisions

Select **Degraded pool** in the console and switch policies. The one-minute rule stays clear while roughly one request in 24 fails. The sustained loss pushes both rolling windows over their budget-burn threshold. Then select **Exporter gap** and use the incident journal to see why the first incident stays open long after the service recovers.

| Injected condition | Injection | 1-minute rule | Multi-window rule |
|---|---:|---:|---:|
| Brief retry burst | 6 failures in 1 minute | Page after 3 min | No page |
| Checkout dependency failure | 12 failures/min for 14 min | Page after 3 min | Page after 4 min |
| Degraded instance pool | 1 failure/min for 42 min | No page | Page after 24 min |

The fixture defines the two sustained faults as actionable. Delay is elapsed time from the first injected fault to the alert’s decision deadline, including two minutes for telemetry arrival. The burst has already ended by the time its page would reach the responder. These figures describe this workload.

## What runs

1. **Capture.** A standard-library HTTP server binds to an ephemeral loopback port. A local client issues 5,880 real HTTP requests and reads each response’s status and request ID. The deterministic handler returns 204 or 503. The exporter assigns a virtual event clock spanning 245 minutes, simulates late arrivals and duplicate deliveries, and withholds three minutes of records. It writes the remaining observations as gzipped NDJSON.
2. **Reconstruction.** The offline engine sorts observations by arrival, validates IDs and status codes, and freezes half-open one-minute event buckets at minute end plus 120 seconds. It accepts arrivals exactly at the deadline. An arrival beyond that deadline counts as late, including a stale retransmission. A duplicate within the deadline counts once. Contradictory payloads under one ID fail validation.
3. **Evaluation.** Availability is the share of observed requests with a status under 500. For a 99.9% objective the error allowance is 0.1%. Burn rate is the rolling ratio of error requests to all requests divided by that allowance. Prefix sums aggregate request counts across time, preserving the weights of different traffic volumes. The dual policy pages when both the trailing 5-minute and 60-minute burn reach 14.4×. The comparison rule pages at 5% errors within one minute. Decisions use exact rational comparisons before formatting.
4. **Incident lifecycle.** The first firing decision opens an incident. Unknown coverage holds its current state, with one journal event on visibility loss and another on recovery. A known-clear evaluation closes the incident. The journal retains both event time and earliest decision time. A static browser console renders this same machine-readable output.

### Evidence and trade-offs

Of 6,061 exported rows, the engine accepted 5,748 unique requests, discarded 250 in-window duplicate rows and discarded 63 rows beyond their watermark. Of the accepted observations, 1,504 arrived behind a newer event by event time.

Three empty event minutes produce 62 unknown multi-window decisions because every minute in both windows must contain at least one observation. The first 59 minutes also have insufficient history. This conservative rule delays closing an incident. A partially missing minute can still qualify under that rule. An actual monitoring design would need an independent coverage signal or export counters to quantify partial loss.

The optional [coverage bounds CLI](coverage_bounds.py) uses an independent count of attempted requests in each minute. It computes minimum and maximum possible errors given the unobserved statuses, then classifies each decision as certainly clear, certainly firing or indeterminate. In the bundled fixture the generator independently fixes the denominator at 24 requests per minute. Supply a separately measured counter for other input.

The replay is an offline reference model. It sorts the whole capture in memory, retains IDs across the replay horizon, and treats server-side 5xx responses as errors. The simulated exporter omits real-world features such as request timeouts, latency objectives, collector retries with changed IDs, and distributed clock drift. No external traffic or production records are used.

## Reproduce

Python 3.11+ with its standard library is sufficient. Open `index.html` directly to use the prebuilt console offline.

```sh
python capture.py
python replay.py
python -m unittest discover -v
python coverage_bounds.py
```

To inspect the output as ordinary JSON, run `python replay.py --output replay.json`. The default `report.js` loads directly from disk so the demo works without a web server. Each input line contains a request `id`, integer event-time seconds `at` since the scenario start, integer arrival seconds `arrived`, and the HTTP `status`. Reads support plain NDJSON or gzip.

The test suite exercises deadline boundaries, duplicate and conflicting IDs, exact weighted thresholds, input-order independence, incident continuity, causality at the watermark, expected fault matches, loopback recapture reproducibility and coverage bounds. CI replays the fixture and compares its output with the committed browser data.
