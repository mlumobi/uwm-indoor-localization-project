"""Plot expected, raw, and Kalman-filtered XY for a stationary TDoA trial."""

import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RAW = "#2b74a8"
KALMAN = "#c75622"
EXPECTED = "#222b37"


def load_positions(session, tag_id, start, end):
    times = {}
    with (session / "events.jsonl").open(encoding="utf-8") as events:
        for line in events:
            record = json.loads(line)
            event = record["event"]
            if event["type"] == "blink" and event["tag"] == tag_id:
                times[event["tag_boot"], event["seq"]] = record["elapsed_s"]

    points = []
    with (session / "positions.csv").open(encoding="utf-8-sig", newline="") as positions:
        for row in csv.DictReader(positions):
            if int(row["tag_id"]) != tag_id:
                continue
            time = times.get((int(row["tag_boot"]), int(row["sequence"])))
            if time is not None and start <= time < end:
                xy = [float(row[key]) for key in ("raw_x_m", "raw_y_m", "x_m", "y_m")]
                points.append((time, *xy))
    return sorted(points)


def plot_positions(points, truth, start, end, output):
    times, raw_x, raw_y, kalman_x, kalman_y = zip(*points)
    fig = plt.figure(figsize=(11.5, 5.8), layout="constrained")
    panel = fig.add_gridspec(2, 2, width_ratios=(1.65, 1))
    x_plot = fig.add_subplot(panel[0, 0])
    y_plot = fig.add_subplot(panel[1, 0], sharex=x_plot)
    xy_plot = fig.add_subplot(panel[:, 1])

    for ax, raw, filtered, expected, axis in (
        (x_plot, raw_x, kalman_x, truth[0], "X"),
        (y_plot, raw_y, kalman_y, truth[1], "Y"),
    ):
        ax.plot(times, raw, color=RAW, alpha=0.55, lw=0.85, label="Raw")
        ax.plot(times, filtered, color=KALMAN, lw=1.3, label="Kalman")
        ax.axhline(expected, color=EXPECTED, lw=1.25, ls="--", label="Expected")
        ax.set(xlim=(start, end), ylabel=f"{axis} position (m)")
    x_plot.tick_params(labelbottom=False)
    x_plot.legend(loc="lower left", framealpha=0.95, ncol=3)
    y_plot.set_xlabel("Seconds since recording started")

    xy_plot.scatter(raw_x, raw_y, s=12, color=RAW, alpha=0.27, linewidths=0)
    xy_plot.scatter(kalman_x, kalman_y, s=13, color=KALMAN, alpha=0.48, linewidths=0)
    xy_plot.scatter(*truth, s=115, marker="*", color=EXPECTED, edgecolors="white",
                    linewidths=0.6, zorder=5)
    xy_plot.set(xlabel="X position (m)", ylabel="Y position (m)",
                title="XY position scatter\nStar marks expected position")
    xy_plot.set_aspect("equal", adjustable="datalim")
    xy_plot.margins(0.12)
    for ax in (x_plot, y_plot, xy_plot):
        ax.set_axisbelow(True)
        ax.grid(color="#dde4ed", linewidth=0.65)
        ax.spines[["top", "right"]].set_visible(False)

    fig.suptitle(
        f"URLive stationary TDoA measurement\n"
        f"Expected ({truth[0]:.2f}, {truth[1]:.2f}) m   |   {len(points)} paired fixes",
        fontsize=15, fontweight="semibold",
    )
    fig.savefig(output, dpi=240, facecolor="white")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--tag-id", type=int, required=True)
    parser.add_argument("--truth", type=float, nargs=2, metavar=("X", "Y"), required=True)
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--end", type=float, default=60)
    args = parser.parse_args()
    points = load_positions(args.session, args.tag_id, args.start, args.end)
    if not points:
        parser.error("No paired fixes for this tag and time window.")
    plot_positions(points, args.truth, args.start, args.end, args.output)
    print(f"Saved {args.output} with {len(points)} paired fixes.")


if __name__ == "__main__":
    main()
