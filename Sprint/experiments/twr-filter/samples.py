import csv
from pathlib import Path

import numpy as np

DIRECTORY = Path(__file__).resolve().parent


def load_link(filename, boot_id):
    """Read raw samples from one boot of Tag 1008 to Anchor 8888."""
    with (DIRECTORY / "data" / filename).open(newline="", encoding="ascii") as source:
        samples = [
            (int(row["uptime_ms"]) / 1000, float(row["distance_m"]))
            for row in csv.DictReader(source)
            if row["role"] == "tag"
            and row["boot_id"] == str(boot_id)
            and row["tag_id"] == "1008"
            and row["anchor_id"] == "8888"
            and row["distance_m"]
        ]
    return np.asarray(samples, dtype=float).T
