"""Estimate URLive timing offsets from a stationary tag recording."""

import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median

from tdoa_solver import C, Layout


def calibrate(session, tag_id, x, y, z=None):
    layout = Layout.parse(json.loads((session / "layout.json").read_text(encoding="utf-8-sig")))
    tag = x, y, layout.height if z is None else z
    if not all(map(math.isfinite, tag)):
        raise ValueError("Tag coordinates must be finite.")
    samples = {anchor: [] for anchor in sorted(layout.anchors) if anchor != layout.main}
    if not samples:
        raise ValueError("The layout needs at least one side anchor.")
    with (session / "timing.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = csv.DictReader(handle)
        required = {"tag_id", "anchor_id", "reference_anchor_id", "delta_ns"}
        if not required.issubset(rows.fieldnames or ()):
            raise ValueError("timing.csv is missing required URLive columns.")
        for row in rows:
            if int(row["tag_id"]) == tag_id and int(row["reference_anchor_id"]) == layout.main:
                anchor = int(row["anchor_id"])
                if anchor in samples:
                    delta = float(row["delta_ns"])
                    if math.isfinite(delta):
                        samples[anchor].append(delta)

    main_distance = math.dist(tag, layout.anchors[layout.main])
    results = []
    for anchor, deltas in samples.items():
        expected = (math.dist(tag, layout.anchors[anchor]) - main_distance) / (C * 1e-9)
        measured = median(deltas) if deltas else None
        results.append((anchor, len(deltas), expected, measured))
    return layout, results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path, help="Recording folder containing layout.json and timing.csv.")
    parser.add_argument("--tag-id", type=int, required=True)
    parser.add_argument("--x", type=float, required=True, help="Surveyed tag X in meters.")
    parser.add_argument("--y", type=float, required=True, help="Surveyed tag Y in meters.")
    parser.add_argument("--z", type=float, help="Surveyed tag Z in meters; defaults to the recorded tag height.")
    parser.add_argument("--write-layout", type=Path, help="Save a new calibrated layout JSON.")
    args = parser.parse_args()
    if not 1 <= args.tag_id <= 65534:
        parser.error("--tag-id must be between 1 and 65534.")

    try:
        layout, results = calibrate(args.session, args.tag_id, args.x, args.y, args.z)
        offsets = {}
        for anchor, count, expected, measured in results:
            if measured is None:
                print(f"Anchor {anchor}: no samples for tag {args.tag_id} with main anchor {layout.main} as reference.")
                continue
            offsets[anchor] = measured - expected
            print(f"Anchor {anchor}: n={count}, measured={measured:+.3f} ns, "
                  f"expected={expected:+.3f} ns, offset to subtract={offsets[anchor]:+.3f} ns")
        if len(offsets) != len(results):
            parser.exit(2, "Calibration incomplete. Capture timing samples for the missing anchors.\n")
        if args.write_layout:
            calibrated = layout.as_json()
            calibrated["timing_offsets_ns"] = offsets
            with args.write_layout.open("x", encoding="utf-8") as handle:
                handle.write(json.dumps(calibrated, indent=2) + "\n")
            print(f"Saved calibrated layout to {args.write_layout}")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Cannot calibrate: {error}\n")


if __name__ == "__main__":
    main()
