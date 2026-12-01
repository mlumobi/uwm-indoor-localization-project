"""Summarize five stationary URLive hardware recordings as CSV."""
import argparse
import csv
import json
import math
import sys
from pathlib import Path
from statistics import mean

START_S = 2
DURATION_S = 60
STREAMS = {"raw": ("raw_x_m", "raw_y_m"), "filtered": ("x_m", "y_m")}


def read_capture(directory, tag_id):
    end = START_S + DURATION_S
    received = set()
    elapsed = -1
    with (directory / "events.jsonl").open(encoding="utf-8") as events:
        for line in events:
            entry = json.loads(line)
            elapsed = entry["elapsed_s"]
            if START_S <= elapsed < end:
                event = entry["event"]
                if event["type"] == "blink" and event["tag"] == tag_id:
                    received.add((event["tag_boot"], event["seq"]))
    if elapsed < end + 2:
        raise ValueError(f"{directory}: record for about 65 seconds with live events throughout")
    if len({boot for boot, _ in received}) > 1:
        raise ValueError(f"{directory}: tag restarted in the measurement window")

    samples = {stream: {} for stream in STREAMS}
    with (directory / "positions.csv").open(encoding="utf-8-sig", newline="") as positions:
        reader = csv.DictReader(positions)
        required = {"tag_id", "tag_boot", "sequence", "raw_x_m", "raw_y_m", "x_m", "y_m"}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError(f"{directory}: expected the current dashboard positions.csv columns")
        for row in reader:
            if int(row["tag_id"]) != tag_id:
                continue
            key = int(row["tag_boot"]), int(row["sequence"])
            if key not in received:
                continue
            for stream, (x_col, y_col) in STREAMS.items():
                if row[x_col] and row[y_col]:
                    point = float(row[x_col]), float(row[y_col])
                    if all(map(math.isfinite, point)):
                        samples[stream][key] = point
    return samples, len(received)


def errors(points, truth):
    if not points:
        return [], [], []
    center = tuple(map(mean, zip(*points)))
    scatter = [100 * math.dist(point, center) for point in points]
    radial_error = [100 * math.dist(point, truth) for point in points]
    bias = [100 * math.dist(center, truth)] * len(points)
    return scatter, bias, radial_error


def report(site, stream, data, seconds, received, attempted):
    radial_error = data[2]
    valid = len(radial_error)
    rms = [f"{math.sqrt(mean(v * v for v in values)):.2f}" if values else "" for values in data]
    p95 = f"{sorted(radial_error)[math.ceil(.95 * valid) - 1]:.2f}" if valid else ""
    return [site, stream, *rms, p95, f"{valid / seconds:.2f}",
            f"{100 * valid / attempted:.2f}" if attempted else "",
            valid, received, attempted]


def analyze(manifest_path):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    runs = manifest["runs"]
    if len(runs) != 5 or len({run["site"] for run in runs}) != 5:
        raise ValueError("Enter five runs with distinct site names.")
    pooled = {stream: ([], [], []) for stream in STREAMS}
    attempt_counts = []
    total_received = 0
    rows = []
    reference_layout = None
    seen_sessions = set()
    for run in runs:
        directory = (manifest_path.parent / run["session"]).resolve()
        if directory in seen_sessions:
            raise ValueError("Use a separate dashboard recording for each site.")
        seen_sessions.add(directory)
        layout = json.loads((directory / "layout.json").read_text(encoding="utf-8-sig"))
        if len(layout["anchors"]) != 3 or (reference_layout is not None and layout != reference_layout):
            raise ValueError("Use the same surveyed three-anchor layout for all five recordings.")
        reference_layout = layout
        truth = float(run["true_x_m"]), float(run["true_y_m"])
        if not all(map(math.isfinite, truth)):
            raise ValueError("Ground-truth coordinates must be finite.")
        samples, received = read_capture(directory, int(manifest["tag_id"]))
        attempted = run.get("attempted_blinks")
        if attempted is not None and (type(attempted) is not int or attempted < max(1, received)):
            raise ValueError(f"{run['site']}: transmitter count must be positive and at least {received}")
        attempt_counts.append(attempted)
        total_received += received
        for stream in STREAMS:
            data = errors(list(samples[stream].values()), truth)
            rows.append(report(run["site"], stream, data, DURATION_S, received, attempted))
            for aggregate, values in zip(pooled[stream], data):
                aggregate.extend(values)

    attempted = sum(attempt_counts) if None not in attempt_counts else None
    for stream, data in pooled.items():
        rows.append(report("all", stream, data, DURATION_S * len(runs), total_received, attempted))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        rows = analyze(args.manifest)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Cannot analyze experiment: {error}\n")
    writer = csv.writer(sys.stdout)
    writer.writerow(("site", "stream", "precision_cm", "bias_cm", "rmse_cm", "p95_cm",
                     "update_hz", "success_pct", "valid_fixes", "received_blinks", "attempted_blinks"))
    writer.writerows(rows)


if __name__ == "__main__":
    main()
