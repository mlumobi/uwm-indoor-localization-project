from samples import DIRECTORY, load_link
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator

time, raw = load_link("twr-log.csv", boot_id=10522)

def replay(time, raw, motion_threshold, smooth_q):
    raw_r, fast_q, smooth_r = 0.0025, 0.0009, 0.0007
    outputs = []
    last_time = -np.inf
    pending = 0
    tracking = False
    for now, measured in zip(time, raw):
        dt = now - last_time
        last_time = now
        if dt >= 3:
            fast = smooth = measured
            fast_var, smooth_var = raw_r, smooth_r
            tracking, pending = False, 0
            outputs.append(smooth)
            continue
        if not tracking:
            innovation = measured - smooth
            direction = int(innovation >= motion_threshold) - int(innovation <= -motion_threshold)
            confirmed = direction != 0 and direction == pending
            pending = direction
            if direction != 0 and not confirmed:
                fast_var += fast_q * dt
                smooth_var += smooth_q * dt
                outputs.append(smooth)
                continue
            tracking = confirmed
        fast_var += fast_q * dt
        gain = fast_var / (fast_var + raw_r)
        fast += gain * (measured - fast)
        fast_var *= 1 - gain
        if tracking:
            smooth, smooth_var = fast, smooth_r
            tracking = abs(measured - fast) >= 0.06
            pending = 0
        else:
            smooth_var += smooth_q * dt
            gain = smooth_var / (smooth_var + smooth_r)
            smooth += gain * (fast - smooth)
            smooth_var *= 1 - gain
        outputs.append(smooth)
    return np.asarray(outputs)

current = replay(time, raw, 0.12, 0.000012)
candidate = replay(time, raw, 0.08, 0.0000012)
origin = 125
elapsed = time - origin
windows = [(125, 185, 0.60), (192, 245, 1.20), (285, 320, 0.60)]
colors = {"raw": "#64748b", "current": "#2256a3", "candidate": "#af4b13", "truth": "#147a61"}

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.labelcolor": "#243347",
                     "xtick.color": "#40516a", "ytick.color": "#40516a"})
fig = plt.figure(figsize=(11, 7.1), facecolor="white")
grid = fig.add_gridspec(2, 2, height_ratios=[2, 1], hspace=0.62, wspace=0.26,
                       left=0.09, right=0.96, bottom=0.13, top=0.80)
main = fig.add_subplot(grid[0, :])
near_first = fig.add_subplot(grid[1, 0])
near_last = fig.add_subplot(grid[1, 1], sharey=near_first)

def draw(ax, x_min, x_max):
    for j, (left, right, distance) in enumerate(windows):
        ax.axvspan(left - origin, right - origin, color="#e8f4ef", zorder=0)
        ax.hlines(distance, left - origin, right - origin, color=colors["truth"],
                  linestyles="--", linewidth=2, zorder=5,
                  label="Tape-measured distance" if j == 0 else None)
    ax.plot(elapsed, raw, "o-", color=colors["raw"], linewidth=0.8, markersize=2.6,
            alpha=0.70, label="Raw TWR", zorder=2)
    ax.plot(elapsed, current, color=colors["current"], linewidth=1.6,
            label="Current Kalman (replay)", zorder=3)
    ax.plot(elapsed, candidate, color=colors["candidate"], linewidth=1.6,
            label="Candidate Kalman (replay)", zorder=4)
    ax.set_xlim(x_min, x_max)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#d8e0eb", linewidth=0.7)
    ax.set_xlabel("Elapsed time (s)")

draw(main, 0, 195)
main.set_ylim(0.32, 2.13)
main.xaxis.set_major_locator(MultipleLocator(20))
main.yaxis.set_major_locator(MultipleLocator(0.4))
main.set_ylabel("Distance (m)")
for midpoint, label in [(30, "0.60 m hold"), (93.5, "1.20 m hold"), (177.5, "0.60 m hold")]:
    main.text(midpoint, 2.06, label, ha="center", va="top", color=colors["truth"], fontsize=9)

draw(near_first, 0, 60)
draw(near_last, 160, 195)
near_first.set_ylim(0.41, 0.62)
near_first.yaxis.set_major_locator(MultipleLocator(0.05))
near_first.set_ylabel("Distance (m)")
near_first.set_title("First 0.60 m hold", loc="left", fontsize=11, fontweight="bold")
near_last.set_title("Return to 0.60 m", loc="left", fontsize=11, fontweight="bold")

fig.text(0.09, 0.935, "URLIVE single-link ranging experiment", fontsize=20,
         color="#172438", weight="bold")
fig.text(0.09, 0.892, "Tag 1008  |  Anchor 8888  |  Sample interval: 1.03 s (median)", color="#40516a")
handles, labels = main.get_legend_handles_labels()
order = [1, 2, 3, 0]
fig.legend([handles[i] for i in order], [labels[i] for i in order], ncol=4,
           loc="upper left", bbox_to_anchor=(0.082, 0.873), frameon=False)
fig.text(0.09, 0.035, "Shaded intervals show the stationary windows used for comparison. Movement was not independently tracked.",
         color="#40516a", fontsize=9)
fig.savefig(DIRECTORY / "figures" / "URLIVE_TWR_Experiment.png", dpi=210, facecolor="white")

def report(label, mask, truth, series):
    print(f"{label}: {np.count_nonzero(mask)} samples, expected {truth:.2f} m")
    for name, values in series:
        selected = values[mask]
        error = np.abs(selected - truth)
        print(f"  {name}: median {np.median(selected):.4f} m, "
              f"SD {np.std(selected, ddof=1):.4f} m, MAE {np.mean(error):.4f} m, "
              f"over 20 cm {np.count_nonzero(error > 0.20)}")


first_run = [("raw", raw), ("current", current), ("candidate", candidate)]
for index, (lower, upper, truth) in enumerate(windows, start=1):
    report(f"Experiment 1 hold {index}", (time >= lower) & (time < upper), truth, first_run)

time, raw = load_link("twr-log 2.csv", boot_id=11140)
second_run = [
    ("raw", raw),
    ("current", replay(time, raw, 0.12, 0.000012)),
    ("candidate", replay(time, raw, 0.08, 0.0000012)),
]
report("Experiment 2 repeat", time >= time[-1] - 60, 1.20, second_run)
