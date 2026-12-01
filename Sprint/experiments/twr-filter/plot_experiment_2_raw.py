from samples import DIRECTORY, load_link
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

uptime, raw = load_link("twr-log 2.csv", boot_id=11140)
recent = uptime >= uptime[-1] - 60
uptime, raw = uptime[recent], raw[recent]
seconds = uptime - uptime[0]
fig, ax = plt.subplots(figsize=(9, 4.7), layout="constrained", facecolor="white")
fig.suptitle("URLIVE TWR repeat test at 1.20 m", x=0.10, ha="left",
             fontsize=19, weight="bold", color="#17263b")
ax.set_title("Tag 1008 to Anchor 8888  |  59 samples over ~60 s",
             loc="left", fontsize=10, color="#41556d", pad=12)
ax.plot(seconds, raw, color="#245ca6", marker="o", markersize=3.5,
        linewidth=1.35, label="Raw TWR distance")
ax.axhline(1.20, color="#b74722", linestyle="--", linewidth=2,
           label="Expected (tape measure): 1.20 m")
ax.set(xlabel="Elapsed time (s)", ylabel="Distance (m)", xlim=(-1, 61),
       ylim=(0.91, 1.72), xticks=range(0, 61, 10),
       yticks=np.arange(1.0, 1.71, 0.1))
ax.set_axisbelow(True)
ax.grid(axis="y", color="#dbe4ee", linewidth=0.8)
ax.spines[["top", "right"]].set_visible(False)
ax.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="#dbe4ee")
output = DIRECTORY / "figures" / "URLIVE_1p20m_Raw_vs_Expected.png"
fig.savefig(output, dpi=200)
from PIL import Image
with Image.open(output) as image:
    image.verify()
print(output)
