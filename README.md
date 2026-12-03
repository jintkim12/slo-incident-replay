# Checkout on-call journal

The fixture starts dropping one request in 24 at 12:00 UTC and keeps doing it for 42 minutes. A rule that pages on 5% errors in a single minute never opens an incident. The multi-window rule first fires on the 12:21 event minute. Its page can be read at **12:24**, after the minute closes and the two-minute allowance for late telemetry expires.

[Open the journal at that decision](https://jintkim12.github.io/slo-incident-replay/) · [Fault schedule](scenario.json) · [Alert and incident logic](replay.py)

[![Checkout on-call journal at the 12:24 degraded-pool decision](preview.png)](https://jintkim12.github.io/slo-incident-replay/)

Switch to **1-minute rule** on the 12:21 sample. Its decision is clear. Then choose **Retry burst**. That rule does open an incident for the one-minute spike, three minutes after it starts. Each rule opened two incidents over the whole shift. Counting pages alone hides which faults a responder could have seen.

| Injected condition | 1-minute rule | Multi-window rule |
| --- | ---: | ---: |
| Six errors during a one-minute retry burst | Page after 3 min | No page |
| Twelve errors/min during a 14-minute dependency fault | Page after 3 min | Page after 4 min |
| One error/min during the 42-minute degraded pool | No page | Page after 24 min |

The workload defines the two sustained conditions as actionable. The journal lists decision times in UTC. Selecting an entry takes the chart back to its event minute. Both times are visible in the trace.

## Rebuilding a shift

A loopback HTTP service returns 204 or 503 for 5,880 real local requests. A simulated exporter gives them a virtual clock covering 245 minutes, with delayed arrivals, duplicate deliveries and three missing minutes. The replay reads the archived responses, sorts by arrival, and assigns them to half-open one-minute buckets. A bucket accepts arrivals through exactly two minutes after its end. A conflicting payload under one request ID fails validation. [Captured NDJSON, gzipped](fixtures/checkout.ndjson.gz)

Of 6,061 exported rows, 5,748 count toward the availability objective, 250 are in-window duplicates and 63 arrive past their deadlines. Of the accepted observations, 1,504 arrive behind a newer observation by event time. The error rate uses total bad requests divided by total requests in a window. The multi-window rule pages when both 5-minute and 60-minute rates burn the 99.9% SLO budget at 14.4× or faster.

Three empty event minutes create 62 unknown multi-window decisions. Each trailing window requires some observed traffic in every minute, and the first 59 minutes lack sufficient history. An open incident stays open through missing telemetry. A partially missing minute can still qualify. The [coverage bounds calculation](coverage_bounds.py) uses an independent count of attempted requests to determine when missing statuses could change the outcome. For this fixture that count is fixed at 24 per minute. Real input would need a separate volume counter.

## Reproduce

Python 3.11+ and its standard library are sufficient. Open `index.html` directly to use the prebuilt journal offline.

```sh
python capture.py
python replay.py
python -m unittest discover -v
python coverage_bounds.py
```

Run `python replay.py --output replay.json` for ordinary JSON. The browser reads the same results from `report.js`. Tests cover the deadline boundary, exact weighted thresholds, duplicate IDs, input order, incident continuity, the expected fault matches and reproducible loopback capture. The model counts server-side 5xx responses. Request timeouts, latency objectives, clock drift and production collector behavior lie outside this experiment.
