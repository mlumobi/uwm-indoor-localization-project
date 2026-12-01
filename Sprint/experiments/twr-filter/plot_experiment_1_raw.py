from samples import DIRECTORY, load_link
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

uptime, raw = load_link("twr-log.csv", boot_id=10522)
origin = 125.0
elapsed = uptime - origin
shown = (elapsed >= 0) & (elapsed <= 195)
stationary = [(0, 60, 0.60), (67, 120, 1.20), (160, 195, 0.60)]
raw_color = "#245ca6"
truth_color = "#b74722"

fig, ax = plt.subplots(figsize=(10.4, 5.0), layout="constrained", facecolor="white")
fig.suptitle("URLIVE TWR experiment 1", x=0.08, ha="left", fontsize=20,
             weight="bold", color="#17263b")
ax.set_title("Tag 1008 to Anchor 8888  |  0.60 m to 1.20 m and back",
             loc="left", fontsize=10, color="#41556d", pad=11)
ax.plot(elapsed[shown], raw[shown], color=raw_color, marker="o", markersize=3,
        linewidth=1.1, label="Raw TWR distance", zorder=3)
for index, (left, right, expected) in enumerate(stationary):
    ax.hlines(expected, left, right, color=truth_color, linestyles="--",
              linewidth=2, label="Expected (tape measure)" if index == 0 else None,
              zorder=4)
    ax.text((left + right) / 2, expected + 0.045, f"{expected:.2f} m",
            color=truth_color, ha="center", va="bottom", fontsize=10,
            bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.85, "pad": 1})
ax.set(xlabel="Elapsed time (s)", ylabel="Distance (m)", xlim=(-2, 197),
       ylim=(0.32, 2.12), xticks=range(0, 196, 20),
       yticks=np.arange(0.4, 2.01, 0.2))
ax.set_axisbelow(True)
ax.grid(axis="y", color="#dbe4ee", linewidth=0.8)
ax.spines[["top", "right"]].set_visible(False)
ax.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="#dbe4ee")
fig.supxlabel("Expected distance is shown only for the identified stationary intervals.",
              color="#41556d", fontsize=9)
output = DIRECTORY / "figures" / "URLIVE_Experiment_1_Raw_vs_Expected.png"
fig.savefig(output, dpi=200)
with Image.open(output) as image:
    image.verify()
assert shown.sum() > 150
assert all(np.any((elapsed[shown] >= left) & (elapsed[shown] <= right))
           for left, right, _ in stationary)
print(output)
