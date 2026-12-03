"""Capture real loopback responses; assign virtual timestamps for a fast replay."""
import argparse
import gzip
import http.client
import io
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parent


def write_capture(scenario, destination):
    per_minute = scenario["requests_per_minute"]
    faults = scenario["faults"]
    gap = scenario["exporter_gap"]

    class Checkout(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            sequence = int(self.headers["X-Sequence"])
            minute, offset = divmod(sequence, per_minute)
            failed = any(f["start"] <= minute < f["stop"] and offset < f["failures_per_minute"]
                         for f in faults)
            self.send_response(503 if failed else 204)
            self.send_header("Content-Length", "0")
            self.send_header("X-Request-Id", f"checkout-{sequence:06}")
            self.end_headers()

        def log_message(self, *args):
            pass

    rows = []
    with HTTPServer(("127.0.0.1", 0), Checkout) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        connection = http.client.HTTPConnection(*server.server_address, timeout=5)
        try:
            for sequence in range(scenario["minutes"] * per_minute):
                minute, offset = divmod(sequence, per_minute)
                connection.request("GET", "/checkout", headers={"X-Sequence": str(sequence)})
                response = connection.getresponse()
                response.read()
                if gap["start"] <= minute < gap["stop"]:
                    continue
                second = 60 * minute + 60 * offset // per_minute
                delay = 245 if sequence % 97 == 0 else 75 if sequence % 19 == 0 else sequence % 11
                row = {"id": response.getheader("X-Request-Id"), "at": second,
                       "arrived": second + delay, "status": response.status}
                rows.append(row)
                if sequence % 23 == 0:
                    rows.append({**row, "arrived": row["arrived"] + 4})
        finally:
            connection.close()
            server.shutdown()
            worker.join()
    rows.sort(key=lambda row: (row["arrived"], row["at"], row["id"]))
    with destination.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
        with io.TextIOWrapper(gz, encoding="utf-8", newline="\n") as out:
            for row in rows:
                out.write(json.dumps(row, separators=(",", ":")) + "\n")
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "fixtures/checkout.ndjson.gz")
    args = parser.parse_args()
    print(f"{write_capture(json.loads((ROOT / 'scenario.json').read_text()), args.output)} exported rows")
