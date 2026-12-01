"""Generate a seeded stationary-tag illustration with URLive's production solver."""
import csv
import math
import random
import sys
from pathlib import Path
from statistics import mean

OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(OUT.parents[2] / "computer"))
from tdoa_solver import Layout, METERS_PER_TICK, PositionKalman, TICK_HZ, TICK_MODULUS, solve_position

anchors = {1003: (0, 0, 2.1), 1002: (8, 0, 2.1), 1005: (0, 6, 2.1)}
layout = Layout((0, 0, 8, 6), 0.8, 1003, anchors)
sites = [(1, 1), (5, 1), (1, 4), (2.5, 2), (3.5, 2.5)]
rng = random.Random(20261201)
summary = []


def metrics(points, truth):
    cx, cy = map(mean, zip(*points))
    errors = [math.dist(p, truth) * 100 for p in points]
    scatter = [100 * math.dist(p, (cx, cy)) for p in points]
    return scatter, errors, 100 * math.dist((cx, cy), truth)


def summarize(site, stream, scatter, errors, biases, seconds, attempts):
    rms = lambda values: math.sqrt(mean(v * v for v in values))
    summary.append([site, stream, rms(scatter), rms(biases), rms(errors),
                    sorted(errors)[math.ceil(.95 * len(errors)) - 1],
                    len(errors) / seconds, 100 * len(errors) / attempts])


pooled = {stream: ([], [], []) for stream in ("raw", "filtered")}
with (OUT / "illustrative-attempts.csv").open("w", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow("site,attempt,elapsed_s,true_x_m,true_y_m,raw_x_m,raw_y_m,x_m,y_m,status".split(","))
    for site, truth in enumerate(sites, 1):
        samples = {stream: [] for stream in pooled}
        tracker = None
        for seq in range(300):
            t = seq / 5
            row = [site, seq + 1, t, *truth]
            if rng.random() < .04:
                writer.writerow(row + [""] * 4 + ["simulated loss"])
                continue
            arrivals = {a: round((math.dist((*truth, layout.height), p) + offset
                                  + rng.gauss(0, .08)) / METERS_PER_TICK)
                        for (a, p), offset in zip(anchors.items(), (0, .05, -.03))}
            try:
                raw = solve_position(layout, arrivals)[:2]
            except ValueError as error:
                writer.writerow(row + [""] * 4 + [str(error)])
                continue
            ticks = round(t * TICK_HZ) % TICK_MODULUS
            tracker = (tracker.update(ticks, *raw, layout.bounds) if tracker
                       else PositionKalman.start(ticks, *raw))
            filtered = tracker.x.position, tracker.y.position
            writer.writerow(row + [*raw, *filtered, "valid"])
            samples["raw"].append(raw)
            samples["filtered"].append(filtered)
        for stream, points in samples.items():
            scatter, errors, bias = metrics(points, truth)
            biases = [bias] * len(points)
            summarize(site, stream, scatter, errors, biases, 60, 300)
            for target, values in zip(pooled[stream], (scatter, errors, biases)):
                target.extend(values)

for stream, values in pooled.items():
    summarize("all", stream, *values, 300, 1500)
with (OUT / "illustrative-summary.csv").open("w", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow("site,stream,precision_cm,bias_cm,rmse_cm,p95_cm,rate_hz,success_pct".split(","))
    writer.writerows(summary)
